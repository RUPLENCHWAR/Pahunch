"""HTTP-level idempotency (engineering rule 11).

Clients send `Idempotency-Key` on every mutating request. The first response is stored;
a retry with the same key and body gets the same response back without doing the work again.
Reusing a key with a different body is refused.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.data.models import IdempotencyKey


def request_hash(scope: str, body: Any) -> str:
    return hashlib.sha256((scope + json.dumps(jsonable_encoder(body), sort_keys=True)).encode()).hexdigest()


async def run_once(session: AsyncSession, *, key: str, scope: str, body: Any,
                   work: Callable[[], Awaitable[Any]]) -> Any:
    if not key or len(key) > 120:
        raise AppError("Idempotency-Key header is required (max 120 characters)", code="IDEMPOTENCY_KEY_REQUIRED")
    h = request_hash(scope, body)
    stored = await session.get(IdempotencyKey, key)
    if stored is not None:
        if stored.request_hash != h:
            raise AppError("This Idempotency-Key was already used for a different request",
                           code="IDEMPOTENCY_KEY_REUSED", status_code=422)
        return stored.response
    result = jsonable_encoder(await work())
    await session.execute(insert(IdempotencyKey).values(
        key=key, scope=scope, request_hash=h, status_code=200, response=result,
    ).on_conflict_do_nothing(index_elements=["key"]))
    await session.commit()
    return result
