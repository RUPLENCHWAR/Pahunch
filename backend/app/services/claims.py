"""Claims Service: damage claims, photo upload and approval status.

Photos are stored through a `PhotoStore` interface: a local folder now, a private Cloud Storage bucket
with signed URLs when deployed. Files are checked by type, size and their actual leading bytes.
"""

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.data.models import Approval, DamageClaim, Delivery
from app.events.audit import Actor, commit, record
from app.services.deliveries import claim_out
from app.services.schemas import ApprovalOut, ClaimOut

ALLOWED = {
    "image/jpeg": (".jpg", [b"\xff\xd8\xff"]),
    "image/png": (".png", [b"\x89PNG\r\n\x1a\n"]),
    "image/webp": (".webp", [b"RIFF"]),
}


class PhotoStore(Protocol):
    def save(self, name: str, data: bytes) -> str: ...
    def open(self, uri: str) -> Path: ...


class LocalPhotoStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def save(self, name: str, data: bytes) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / name
        path.write_bytes(data)
        return f"local://{name}"

    def open(self, uri: str) -> Path:
        name = uri.removeprefix("local://")
        if "/" in name or ".." in name:
            raise NotFoundError("Photo not found", code="PHOTO_NOT_FOUND")
        path = self.root / name
        if not path.is_file():
            raise NotFoundError("Photo not found", code="PHOTO_NOT_FOUND")
        return path


class GcsPhotoStore:
    """Private Cloud Storage bucket (Cloud Run). Credentials come from the service account – no keys in the app."""

    def __init__(self, bucket: str, cache: Path) -> None:
        from google.cloud import storage  # imported lazily: only needed when deployed

        self.bucket = storage.Client().bucket(bucket)
        self.name = bucket
        self.cache = cache

    def save(self, name: str, data: bytes) -> str:
        self.bucket.blob(f"claim_photos/{name}").upload_from_string(data)
        return f"gs://{self.name}/claim_photos/{name}"

    def open(self, uri: str) -> Path:
        prefix = f"gs://{self.name}/claim_photos/"
        if uri.startswith("local://"):
            return LocalPhotoStore(self.cache).open(uri)
        name = uri.removeprefix(prefix)
        if not uri.startswith(prefix) or "/" in name or ".." in name:
            raise NotFoundError("Photo not found", code="PHOTO_NOT_FOUND")
        path = self.cache / name
        if not path.is_file():
            blob = self.bucket.blob(f"claim_photos/{name}")
            if not blob.exists():
                raise NotFoundError("Photo not found", code="PHOTO_NOT_FOUND")
            self.cache.mkdir(parents=True, exist_ok=True)
            blob.download_to_filename(str(path))
        return path


_store: PhotoStore | None = None


def photo_store() -> PhotoStore:
    global _store
    s = get_settings()
    if s.photo_bucket:
        if _store is None:
            _store = GcsPhotoStore(s.photo_bucket, Path(s.photo_dir))
        return _store
    return LocalPhotoStore(Path(s.photo_dir))


class ClaimDetail(ClaimOut):
    order_code: str
    approval: ApprovalOut | None = None


async def _claim(session: AsyncSession, claim_id: uuid.UUID, *, lock: bool = False) -> DamageClaim:
    stmt = select(DamageClaim).where(DamageClaim.id == claim_id)
    if lock:
        stmt = stmt.with_for_update()
    c = (await session.execute(stmt)).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Claim not found", code="CLAIM_NOT_FOUND")
    return c


async def get(session: AsyncSession, claim_id: uuid.UUID) -> ClaimDetail:
    c = await _claim(session, claim_id)
    d = (await session.execute(select(Delivery).where(Delivery.id == c.delivery_id))).unique().scalar_one()
    ap = (await session.execute(select(Approval).where(Approval.delivery_id == d.id, Approval.kind == "high_value_damage")
                                .order_by(Approval.requested_at.desc()).limit(1))).scalar_one_or_none()
    return ClaimDetail(**claim_out(c).model_dump(), order_code=d.order.code, approval=ApprovalOut.model_validate(ap) if ap else None)


async def list_claims(session: AsyncSession, status: str | None = None) -> list[ClaimOut]:
    stmt = select(DamageClaim).order_by(DamageClaim.created_at.desc())
    if status:
        stmt = stmt.where(DamageClaim.status == status)
    return [claim_out(c) for c in (await session.execute(stmt)).scalars()]


async def upload_photo(session: AsyncSession, claim_id: uuid.UUID, *, data: bytes, content_type: str, actor: Actor) -> ClaimOut:
    s = get_settings()
    if content_type not in ALLOWED:
        raise AppError("Photo must be a JPEG, PNG or WebP image", code="PHOTO_TYPE_NOT_ALLOWED", status_code=415,
                       details={"allowed": sorted(ALLOWED)})
    if not data:
        raise AppError("The photo is empty", code="PHOTO_EMPTY", status_code=422)
    if len(data) > s.max_photo_bytes:
        raise AppError(f"Photo is larger than {s.max_photo_bytes // (1024 * 1024)} MB", code="PHOTO_TOO_LARGE", status_code=413)
    ext, magics = ALLOWED[content_type]
    if not any(data.startswith(m) for m in magics) or (content_type == "image/webp" and data[8:12] != b"WEBP"):
        raise AppError("The file content doesn't match its image type", code="PHOTO_CONTENT_MISMATCH", status_code=422)

    c = await _claim(session, claim_id, lock=True)
    if c.status == "withdrawn":
        raise ConflictError("This claim was withdrawn", code="CLAIM_WITHDRAWN")
    digest = hashlib.sha256(data).hexdigest()
    if c.photo_sha256 == digest:
        return claim_out(c)  # same photo uploaded again – nothing to do
    c.photo_uri = photo_store().save(f"{c.id}-{digest[:12]}{ext}", data)
    c.photo_sha256, c.photo_content_type, c.photo_uploaded_at = digest, content_type, datetime.now(UTC)
    record(session, actor=actor, action="claim.photo_uploaded", entity=("claim", c.id),
           payload={"delivery_id": str(c.delivery_id), "sha256": digest, "bytes": len(data), "content_type": content_type})
    # Camera damage check (advice for the dispatcher – never decides the claim). A failure never blocks the upload.
    try:
        from app.agent import vision

        result = await vision.checker(s).check(data, content_type)
        code, words = vision.recommendation(result.verdict, c.damaged_qty)
        c.ai_assessment = {**result.as_dict(), "recommendation": code, "advice": words, "claimed_units": c.damaged_qty}
        c.ai_confidence = result.verdict.confidence
        record(session, actor=Actor.system(), action="claim.photo_checked", entity=("claim", c.id),
               payload={"delivery_id": str(c.delivery_id), "is_damaged": result.verdict.is_damaged,
                        "confidence": result.verdict.confidence, "image_quality": result.verdict.image_quality,
                        "recommendation": code, "latency_ms": result.latency_ms, "simulated": result.simulated})
    except Exception as e:  # noqa: BLE001
        c.ai_assessment = {"error": type(e).__name__, "advice": "Automatic photo check unavailable – check manually."}
    await commit(session)
    return claim_out(c)


async def photo_path(session: AsyncSession, claim_id: uuid.UUID) -> tuple[Path, str]:
    c = await _claim(session, claim_id)
    if not c.photo_uri or not c.photo_content_type:
        raise NotFoundError("No photo uploaded for this claim yet", code="PHOTO_NOT_FOUND")
    return photo_store().open(c.photo_uri), c.photo_content_type
