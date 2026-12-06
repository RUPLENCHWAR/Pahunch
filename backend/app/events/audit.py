"""Hash-chained audit log (R18) and in-process event bus (feeds the live timeline, R16).

Usage inside a service:
    record(session, actor=Actor.driver(id), action="delivery.proposed", entity=("delivery", id), payload={...})
    await commit(session)   # writes, then publishes to live subscribers

Events are only published after the database commit succeeds, so the timeline never
shows something that was rolled back.
"""

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import Event

GENESIS_HASH = "0" * 64
_CHAIN_LOCK_KEY = 7_202_612  # advisory-lock id that serialises the hash chain


@dataclass(frozen=True)
class Actor:
    type: str
    id: str | None = None

    @staticmethod
    def driver(driver_id: object) -> "Actor":
        return Actor("driver", str(driver_id))

    @staticmethod
    def dispatcher(dispatcher_id: object | None) -> "Actor":
        return Actor("dispatcher", str(dispatcher_id) if dispatcher_id else None)

    @staticmethod
    def agent(session_id: object | None = None) -> "Actor":
        return Actor("agent", str(session_id) if session_id else None)

    @staticmethod
    def system() -> "Actor":
        return Actor("system")

    @staticmethod
    def provider(name: str) -> "Actor":
        return Actor("provider", name)


def _canonical(data: dict[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def compute_hash(prev_hash: str, body: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(body)).encode()).hexdigest()


def event_body(e: Event) -> dict[str, Any]:
    return {
        "ts": e.ts.isoformat(), "actor_type": e.actor_type, "actor_id": e.actor_id, "action": e.action,
        "entity_type": e.entity_type, "entity_id": e.entity_id, "correlation_id": e.correlation_id,
        "payload": e.payload,
    }


def event_to_dict(e: Event) -> dict[str, Any]:
    return {"id": e.id, **event_body(e), "hash": e.hash}


def record(session: AsyncSession, *, actor: Actor, action: str, entity: tuple[str, object],
           payload: dict[str, Any] | None = None, correlation_id: str | None = None, duration_ms: int | None = None) -> None:
    """Queue an audit event; it is chained and inserted by `commit`. `duration_ms` goes to the ops event only."""
    pending: list[dict[str, Any]] = session.info.setdefault("pending_events", [])
    if duration_ms is not None:
        session.info.setdefault("pending_durations", {})[len(pending)] = duration_ms
    pending.append({
        "ts": datetime.now(UTC), "actor_type": actor.type, "actor_id": actor.id, "action": action,
        "entity_type": entity[0], "entity_id": str(entity[1]),
        "correlation_id": correlation_id or session.info.get("correlation_id"),
        "payload": json.loads(_canonical(payload or {})),
    })


async def _flush_events(session: AsyncSession) -> tuple[list[Event], list[Any]]:
    from app.events import ops

    pending: list[dict[str, Any]] = session.info.pop("pending_events", [])
    durations: dict[int, int] = session.info.pop("pending_durations", {})
    if not pending and not session.info.get("pending_ops"):
        return [], []
    # One lock for the audit chain and the ops stream: seq order and hash order both follow commit order.
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CHAIN_LOCK_KEY})
    if not pending:
        return [], await ops.flush(session)
    last = (await session.execute(select(Event.hash).order_by(Event.id.desc()).limit(1))).scalar()
    prev = last or GENESIS_HASH
    rows: list[Event] = []
    for body in pending:
        e = Event(**body, prev_hash=prev)
        e.hash = compute_hash(prev, event_body(e))
        prev = e.hash
        session.add(e)
        rows.append(e)
    await session.flush()
    await ops.derive(session, rows, durations)
    return rows, await ops.flush(session)


async def commit(session: AsyncSession) -> list[Event]:
    """Insert queued events, commit, then publish them to live subscribers."""
    from app.events import ops

    try:
        rows, op_rows = await _flush_events(session)
        await session.commit()
    except Exception:
        for k in ("pending_events", "pending_durations", "pending_ops"):
            session.info.pop(k, None)
        await session.rollback()
        raise
    for e in rows:
        bus.publish(event_to_dict(e))
    if op_rows:
        pub = ops.publisher()
        for o in op_rows:
            pub.publish(ops.to_dict(o))
    return rows


async def verify_chain(session: AsyncSession) -> tuple[bool, int | None]:
    """Recompute every hash. Returns (ok, id_of_first_broken_event)."""
    prev = GENESIS_HASH
    for e in (await session.execute(select(Event).order_by(Event.id))).scalars():
        if e.prev_hash != prev or compute_hash(prev, event_body(e)) != e.hash:
            return False, e.id
        prev = e.hash
    return True, None


class EventBus:
    """Fan-out of committed events to WebSocket subscribers (in-process; Pub/Sub adapter later)."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, event: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            if q.full():  # slow consumer: drop its oldest event rather than block everyone
                q.get_nowait()
            q.put_nowait(event)

    def open(self) -> "asyncio.Queue[dict[str, Any]]":
        """Register a subscriber queue immediately (before reading a backlog, so nothing slips in between)."""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        self._subscribers.add(q)
        return q

    def close(self, q: "asyncio.Queue[dict[str, Any]]") -> None:
        self._subscribers.discard(q)

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        self._subscribers.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


bus = EventBus()
