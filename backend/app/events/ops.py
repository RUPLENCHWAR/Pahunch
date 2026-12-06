"""Operational events (Phase 7): the live timeline and the analytics source.

Two ways an event is created:
* derived – most steps already write an audit-log event (`record(...)`); `derive()` maps those actions to ops
  event types and fills in session / driver / order / delivery from the database, inside the same transaction;
* emitted – steps that have no audit event (audio received, intent understood, order retrieved, first spoken
  reply) call `emit()` / `emit_now()`.

Either way the rows are inserted by `audit.commit()` under the audit-chain lock (so `seq` order = commit order)
and published only after the commit succeeds, through an `EventPublisher` – the in-process bus for the live
dashboard, plus Google Cloud Pub/Sub when `PAHUNCH_EVENT_BROKER=pubsub`. Nothing here depends on a broker.

Metadata is filtered: no transcripts, phone numbers, PINs, payment references or free-text notes.
"""

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import OPS_EVENT_TYPES, AgentSession, Approval, Delivery, OpsEvent, Order

log = logging.getLogger(__name__)

SENSITIVE_KEYS = {"phone", "transcript", "text", "pin", "pin_hash", "upi_reference", "ref", "provider_ref", "notes",
                  "note", "photo_uri", "email", "short_url", "input", "output"}

# audit action → (ops type, status). Callables receive the audit payload and return (type, status) or None.
_AUDIT_MAP: dict[str, Any] = {
    "agent.session_started": ("session_started", "ok"),
    "delivery.proposed": ("delivery_record_created", "ok"),
    "delivery.duplicate_blocked": ("delivery_record_created", "error"),
    "delivery.revised": lambda p: ("correction_detected", "ok") if p.get("changed") else None,
    "workflow.validate_quantities": lambda p: ("invoice_validated", "error" if p.get("status") == "blocked" else "ok"),
    "ledger.cash_collected": ("cash_logged", "ok"),
    "upi.link_created": ("upi_link_generated", "ok"),
    "claim.opened": ("damage_claim_created", "ok"),
    "approval.requested": ("approval_requested", "ok"),
    "approval.approved": ("approval_granted", "ok"),
    "approval.rejected": ("approval_rejected", "ok"),
    # A timeout is a failure; an approval superseded by the driver's correction is not.
    "approval.expired": lambda p: ("approval_expired", "error" if "timed out" in str(p.get("note", "")) else "ok"),
    "agent.resumed": ("workflow_resumed", "ok"),
    "delivery.committed": ("delivery_confirmed", "ok"),
    "delivery.undo_refused": ("undo_requested", "error"),
    "delivery.undone": [("undo_requested", "ok"), ("undo_completed", "ok")],
}


def safe_meta(data: dict[str, Any] | None) -> dict[str, Any]:
    """Keep small, non-sensitive facts only (amounts, counts, codes, kinds, statuses)."""
    out: dict[str, Any] = {}
    for k, v in (data or {}).items():
        if k in SENSITIVE_KEYS or k.endswith("_id"):
            continue
        if isinstance(v, (int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, str):
            out[k] = v[:120]
        elif isinstance(v, (list, dict)) and len(json.dumps(v, default=str)) <= 400:
            out[k] = v if isinstance(v, list) else safe_meta(v)
    return out


def _uuid(v: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(v)) if v else None
    except ValueError:
        return None


def _queue(session: AsyncSession, row: dict[str, Any]) -> None:
    session.info.setdefault("pending_ops", []).append(row)


def emit(session: AsyncSession, type_: str, *, session_id: object = None, driver_id: object = None, order_id: object = None,
         delivery_id: object = None, duration_ms: int | None = None, status: str = "ok", source: str = "backend",
         metadata: dict[str, Any] | None = None) -> None:
    """Queue an ops event; it is written and published by `audit.commit(session)`."""
    if type_ not in OPS_EVENT_TYPES:
        raise ValueError(f"Unknown ops event type {type_}")
    _queue(session, {"ts": datetime.now(UTC), "type": type_, "session_id": _uuid(session_id), "driver_id": _uuid(driver_id),
                     "order_id": _uuid(order_id), "delivery_id": _uuid(delivery_id), "duration_ms": duration_ms,
                     "status": status, "source": source, "meta": safe_meta(metadata)})


async def emit_now(type_: str, **kw: Any) -> None:
    """Write and publish one event in its own transaction (voice gateway, tools). Never raises."""
    from app.data.db import get_sessionmaker
    from app.events.audit import commit

    try:
        async with get_sessionmaker()() as s:
            emit(s, type_, **kw)
            await commit(s)
    except Exception:  # noqa: BLE001 – analytics must never break a delivery
        log.exception("could not record ops event %s", type_)


async def _context(session: AsyncSession, ev: dict[str, Any]) -> dict[str, uuid.UUID | None]:
    """session / driver / order / delivery for an audit event, looked up in the current transaction."""
    payload = ev.get("payload") or {}
    etype, eid = ev.get("entity_type"), ev.get("entity_id")
    delivery_id = _uuid(eid) if etype == "delivery" else _uuid(payload.get("delivery_id"))
    if delivery_id:
        d = await session.get(Delivery, delivery_id)
        if d is not None:
            return {"session_id": d.session_id, "driver_id": d.driver_id, "order_id": d.order_id, "delivery_id": d.id}
    if etype == "approval":
        ap = await session.get(Approval, _uuid(eid))
        if ap is not None:
            return await _context(session, {"entity_type": "delivery", "entity_id": str(ap.delivery_id)})
    if etype == "session":
        s = await session.get(AgentSession, _uuid(eid))
        if s is not None:
            return {"session_id": s.id, "driver_id": s.driver_id, "order_id": s.order_id, "delivery_id": None}
    if etype == "order":
        o = await session.get(Order, _uuid(eid))
        if o is not None:
            return {"session_id": _uuid(payload.get("session_id")), "driver_id": o.driver_id, "order_id": o.id, "delivery_id": None}
    return {"session_id": None, "driver_id": None, "order_id": None, "delivery_id": None}


async def derive(session: AsyncSession, audit_rows: list[Any], durations: dict[int, int]) -> None:
    """Turn freshly flushed audit rows into ops events (same transaction)."""
    for i, e in enumerate(audit_rows):
        rule = _AUDIT_MAP.get(e.action)
        if rule is None:
            continue
        mapped = rule(e.payload or {}) if callable(rule) else rule
        if mapped is None:
            continue
        ctx = await _context(session, {"entity_type": e.entity_type, "entity_id": e.entity_id, "payload": e.payload})
        for type_, status in (mapped if isinstance(mapped, list) else [mapped]):
            _queue(session, {"ts": e.ts, "type": type_, **ctx, "duration_ms": durations.get(i), "status": status,
                             "source": "backend", "audit_id": e.id, "meta": safe_meta({"action": e.action, **(e.payload or {})})})


async def flush(session: AsyncSession) -> list[OpsEvent]:
    pending: list[dict[str, Any]] = session.info.pop("pending_ops", [])
    rows = [OpsEvent(event_id=uuid.uuid4(), **row) for row in pending]
    for r in rows:
        session.add(r)
        await session.flush()   # one by one: seq follows the order the steps happened
    return rows


def to_dict(e: OpsEvent) -> dict[str, Any]:
    return {"seq": e.seq, "event_id": str(e.event_id), "ts": e.ts.isoformat(), "type": e.type,
            "session_id": str(e.session_id) if e.session_id else None, "driver_id": str(e.driver_id) if e.driver_id else None,
            "order_id": str(e.order_id) if e.order_id else None, "delivery_id": str(e.delivery_id) if e.delivery_id else None,
            "duration_ms": e.duration_ms, "status": e.status, "source": e.source, "metadata": e.meta}


# ---------------------------------------------------------------- publishing (broker-neutral)
class EventPublisher(Protocol):
    def publish(self, event: dict[str, Any]) -> None: ...


class LocalPublisher:
    """In-process fan-out to WebSocket subscribers of this instance (development and the live dashboard)."""

    def __init__(self) -> None:
        from app.events.audit import EventBus

        self.bus = EventBus()

    def publish(self, event: dict[str, Any]) -> None:
        self.bus.publish(event)


class PubSubPublisher:
    """Google Cloud Pub/Sub: one message per event, JSON body, attributes for filtering. Fire-and-forget –
    the database row is the source of truth, so a failed publish never loses the event."""

    def __init__(self, project: str, topic: str, client: Any | None = None) -> None:
        if client is None:
            from google.cloud import pubsub_v1  # imported only when Pub/Sub is selected

            client = pubsub_v1.PublisherClient()
        self.client = client
        self.topic_path = client.topic_path(project, topic)

    def publish(self, event: dict[str, Any]) -> None:
        try:
            future = self.client.publish(self.topic_path, json.dumps(event, default=str).encode(),
                                         type=event["type"], seq=str(event["seq"]), status=event["status"])
            if hasattr(future, "add_done_callback"):
                future.add_done_callback(lambda f: f.exception() and log.warning("pubsub publish failed: %s", f.exception()))
        except Exception:  # noqa: BLE001
            log.exception("pubsub publish failed for seq %s", event.get("seq"))


class FanoutPublisher:
    def __init__(self, *publishers: EventPublisher) -> None:
        self.publishers = publishers

    def publish(self, event: dict[str, Any]) -> None:
        for p in self.publishers:
            p.publish(event)


local = LocalPublisher()
_publisher: EventPublisher | None = None


def publisher() -> EventPublisher:
    global _publisher
    if _publisher is None:
        from app.config import get_settings

        s = get_settings()
        _publisher = (FanoutPublisher(local, PubSubPublisher(s.gcp_project or "", s.pubsub_topic))
                      if s.event_broker == "pubsub" else local)
    return _publisher


def set_publisher(p: EventPublisher | None) -> None:
    """Tests and app start-up can swap the publisher (None = rebuild from settings)."""
    global _publisher
    _publisher = p
