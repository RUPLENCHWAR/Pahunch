"""Phase 9: final-demo reset and the judges' money mix (UPI for part of the balance + a short payment)."""
import uuid

from app.services import deliveries
from app.services.schemas import ProposeDeliveryIn


def test_final_demo_reset_makes_sharma_the_active_order(client):
    r = client.post("/api/v1/demo/reset", params={"scenario": "final_demo"})
    assert r.status_code == 200, r.text
    drivers = client.get("/api/v1/drivers").json()
    route = client.get(f"/api/v1/drivers/{drivers[0]['id']}/route").json()
    status = {s["order_code"]: s["status"] for s in route["stops"]}
    assert status["ORD-1041"] == "delivered" and status["ORD-1042"] == "assigned", status
    client.post("/api/v1/demo/reset")  # leave the default day for other tests


async def test_upi_link_for_part_and_short_payment_needs_approval(session, ravi, orders):
    d = await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, delivered_qty=38,
                                                            damaged_qty=2, cash_paise=12_000_00, upi_paise=5_000_00),
                                 idempotency_key=f"p9-{uuid.uuid4()}")
    assert d.status == "pending_approval" and d.short_paise == 2_000_00 and d.upi_paise == 5_000_00
    assert [a.kind for a in d.approvals] == ["short_payment"]
    assert "UPI link for ₹5,000" in d.read_back and "short by ₹2,000" in d.read_back and "claim ₹1,000" in d.read_back


def test_gcs_photo_store_roundtrip(tmp_path, monkeypatch):
    """Claim photos go to a private bucket on Cloud Run; fake client here (no network)."""
    import sys
    import types

    blobs: dict[str, bytes] = {}

    class Blob:
        def __init__(self, name): self.name = name
        def upload_from_string(self, data): blobs[self.name] = data
        def exists(self): return self.name in blobs
        def download_to_filename(self, p): open(p, "wb").write(blobs[self.name])

    class Bucket:
        def blob(self, name): return Blob(name)

    class Client:
        def bucket(self, name): return Bucket()

    storage = types.ModuleType("google.cloud.storage")
    storage.Client = Client
    monkeypatch.setitem(sys.modules, "google.cloud.storage", storage)
    monkeypatch.setattr(sys.modules.get("google.cloud") or types.ModuleType("google.cloud"), "storage", storage, raising=False)
    from app.services.claims import GcsPhotoStore
    from app.core.errors import NotFoundError
    import pytest

    s = GcsPhotoStore("demo-bucket", tmp_path)
    uri = s.save("abc.jpg", b"\xff\xd8\xffdata")
    assert uri == "gs://demo-bucket/claim_photos/abc.jpg" and blobs["claim_photos/abc.jpg"] == b"\xff\xd8\xffdata"
    assert s.open(uri).read_bytes() == b"\xff\xd8\xffdata"
    with pytest.raises(NotFoundError):
        s.open("gs://demo-bucket/claim_photos/../secret")
