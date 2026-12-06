"""Phase 7 – operational events and analytics (service level)."""

import asyncio
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.agent.tools import ToolContext, execute
from app.data.models import OpsEvent
from app.events import ops
from app.events.audit import commit
from app.services import agent_sessions, analytics, approvals, deliveries
from app.services.schemas import DecisionIn, SessionIn

pytestmark = pytest.mark.asyncio

DRAFT = dict(order="Sharma Traders", delivered_qty=40, damaged_qty=0, returned_qty=0, cash_rupees=12000,
             upi_for_balance=True, confidence=0.92, driver_confirmed=False)


async def _ctx(session, ravi) -> ToolContext:
    s = await agent_sessions.start(session, SessionIn(driver_id=ravi.id, language="hinglish", channel="app"))
    return ToolContext(driver_id=ravi.id, session_id=s.id, language="hinglish")


async def _events(session) -> list[OpsEvent]:
    session.expire_all()
    return list((await session.execute(select(OpsEvent).order_by(OpsEvent.seq))).scalars())


async def _hero_with_correction_and_undo(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "get_order_details", {"order": "Sharma Traders"})
    await execute(ctx, "close_delivery", DRAFT)                                    # "40 cartons…"
    await execute(ctx, "close_delivery", {**DRAFT, "delivered_qty": 38, "damaged_qty": 2})   # "…nahi nahi, 38, do damage"
    saved = await execute(ctx, "close_delivery", {**DRAFT, "delivered_qty": 38, "damaged_qty": 2, "driver_confirmed": True})
    assert saved["status"] == "committed"
    undone = await execute(ctx, "undo_delivery_transaction", {"order": "ORD-1042", "confidence": 0.95})
    assert undone["status"] == "undone"
    return ctx


# ================================================================ coverage + ordering
async def test_the_hero_flow_emits_every_step_in_order_with_ids(session, ravi, orders):
    ravi_id, order_id = ravi.id, orders["ORD-1042"].id
    ctx = await _hero_with_correction_and_undo(session, ravi)
    evs = await _events(session)
    types = [e.type for e in evs]
    expected_in_order = ["session_started", "order_retrieved", "invoice_validated", "delivery_record_created",
                         "correction_detected", "cash_logged", "upi_link_generated", "damage_claim_created",
                         "delivery_confirmed", "undo_requested", "undo_completed"]
    positions = [types.index(t) for t in expected_in_order]
    assert positions == sorted(positions), types
    assert "intent_understood" in types
    seqs = [e.seq for e in evs]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)                    # strict order, no duplicates
    assert [e.ts for e in evs] == sorted(e.ts for e in evs)                        # sequential flow: time follows seq
    for e in evs:
        assert e.event_id and e.ts and e.status in ("ok", "error")
        assert e.session_id == ctx.session_id and e.driver_id == ravi_id
        if e.type != "session_started":
            assert e.order_id == order_id, e.type
    confirmed = next(e for e in evs if e.type == "delivery_confirmed")
    assert confirmed.delivery_id is not None and confirmed.duration_ms is not None
    assert next(e for e in evs if e.type == "undo_completed").duration_ms is not None
    assert next(e for e in evs if e.type == "correction_detected").meta["changed"]["delivered"] == [40, 38]


async def test_metadata_never_carries_sensitive_values(session, ravi):
    await _hero_with_correction_and_undo(session, ravi)
    banned = {"phone", "transcript", "text", "pin", "ref", "provider_ref", "notes", "note", "upi_reference", "short_url"}
    for e in await _events(session):
        assert not (banned & set(e.meta)), (e.type, e.meta)
    link = next(e for e in await _events(session) if e.type == "upi_link_generated")
    assert link.meta["amount_paise"] == 7_000_00 and "ref" not in link.meta


async def test_approval_events_and_failures(session, ravi, orders):
    ravi_id, order_1044 = ravi.id, orders["ORD-1044"].id
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**DRAFT, "cash_rupees": 15000, "upi_for_balance": False})   # ₹5,000 short
    [ap] = await approvals.list_approvals(session)
    await approvals.decide(session, ap.id, DecisionIn(decision="approve"))
    types = [e.type for e in await _events(session)]
    assert types.index("approval_requested") < types.index("approval_granted") < types.index("workflow_resumed")

    # A timeout is a failure event; a rejection is a decision, not a failure.
    d2 = await deliveries.propose(session, deliveries.ProposeDeliveryIn(driver_id=ravi_id, order_id=order_1044,
                                  delivered_qty=15, cash_paise=20_000_00), idempotency_key=f"t-{uuid.uuid4()}")
    [ap2] = await approvals.list_approvals(session)
    await approvals.expire_overdue(session, now=ap2.requested_at + timedelta(seconds=601))
    expired = [e for e in await _events(session) if e.type == "approval_expired"]
    assert [e.status for e in expired] == ["error"] and expired[0].delivery_id == d2.id


# ================================================================ metrics
async def test_dashboard_numbers_come_from_the_database(session, ravi, orders):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**DRAFT, "delivered_qty": 38, "damaged_qty": 2})
    await execute(ctx, "close_delivery", {**DRAFT, "delivered_qty": 38, "damaged_qty": 2, "driver_confirmed": True})
    m = await analytics.metrics(session)
    assert (m.deliveries_completed, m.cash_collected_paise, m.upi_outstanding_paise, m.damage_claims) == (1, 12_000_00, 7_000_00, 1)
    assert m.approvals_pending == 0 and m.human_intervention_pct == 0.0
    assert m.avg_closure_seconds is not None and m.closure_sample == 1
    assert m.workflow_failure_rate_pct == 0.0 and m.workflow_events > 0

    # Short payment → approved → committed: now 1 of 2 ended deliveries needed a human.
    ctx2 = ToolContext(driver_id=ravi.id, session_id=ctx.session_id, language="hinglish")
    await execute(ctx2, "close_delivery", {**DRAFT, "order": "Gupta Stores", "delivered_qty": 20, "cash_rupees": 8000,
                                           "upi_for_balance": False})
    assert (await analytics.metrics(session)).approvals_pending == 1
    [ap] = await approvals.list_approvals(session)
    await approvals.decide(session, ap.id, DecisionIn(decision="approve"))
    d = (await approvals.get(session, ap.id)).delivery_id
    await deliveries.confirm(session, d)
    m = await analytics.metrics(session)
    assert m.deliveries_completed == 2 and m.human_intervention_pct == 50.0 and m.cash_collected_paise == 20_000_00


async def test_simulated_latency_is_never_reported_as_measured(session, ravi):
    for ms in (900, 1100):
        ops.emit(session, "first_reply", driver_id=ravi.id, duration_ms=ms, source="live", metadata={"measured": False, "backend": "fake"})
    await commit(session)
    lat = (await analytics.metrics(session)).first_reply_latency
    assert lat.measured_count == 0 and lat.p50_ms is None and lat.simulated_count == 2
    assert "nothing is estimated" in lat.note

    for ms in (1200, 1800, 2400):
        ops.emit(session, "first_reply", driver_id=ravi.id, duration_ms=ms, source="live", metadata={"measured": True, "backend": "vertex"})
    await commit(session)
    lat = (await analytics.metrics(session)).first_reply_latency
    assert (lat.measured_count, lat.p50_ms, lat.p90_ms, lat.simulated_count) == (3, 1800, 2400, 2)


# ================================================================ ordering under concurrency + publishing
class Capture:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def publish(self, event: dict) -> None:
        self.events.append(event)


async def test_concurrent_writers_get_unique_increasing_seq(session, ravi):
    cap = Capture()
    ops.set_publisher(ops.FanoutPublisher(ops.local, cap))
    try:
        await asyncio.gather(*(ops.emit_now("audio_received", driver_id=ravi.id, source="live", metadata={"n": i}) for i in range(20)))
    finally:
        ops.set_publisher(None)
    seqs = [e["seq"] for e in cap.events]
    assert len(seqs) == 20 and len(set(seqs)) == 20
    rows = [e for e in await _events(session) if e.type == "audio_received"]
    assert sorted(seqs) == [r.seq for r in rows]                                  # every published event is persisted


class FakePubSub:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, bytes, dict]] = []
        self.fail = fail

    def topic_path(self, project: str, topic: str) -> str:
        return f"projects/{project}/topics/{topic}"

    def publish(self, path: str, data: bytes, **attrs: str):
        if self.fail:
            raise RuntimeError("pubsub down")
        self.sent.append((path, data, attrs))


async def test_pubsub_adapter_publishes_json_with_attributes(session, ravi):
    fake = FakePubSub()
    ops.set_publisher(ops.FanoutPublisher(ops.local, ops.PubSubPublisher("pahunch-ai", "pahunch-ops-events", client=fake)))
    try:
        await ops.emit_now("session_started", driver_id=ravi.id, metadata={"language": "hinglish"})
    finally:
        ops.set_publisher(None)
    [(path, data, attrs)] = fake.sent
    assert path == "projects/pahunch-ai/topics/pahunch-ops-events"
    body = json.loads(data)
    assert body["type"] == "session_started" and attrs == {"type": "session_started", "seq": str(body["seq"]), "status": "ok"}


async def test_broker_failure_never_loses_or_blocks_the_event(session, ravi):
    ops.set_publisher(ops.PubSubPublisher("p", "t", client=FakePubSub(fail=True)))
    try:
        await ops.emit_now("session_started", driver_id=ravi.id)
    finally:
        ops.set_publisher(None)
    assert [e.type for e in await _events(session)] == ["session_started"]          # the database row is the source of truth


# ================================================================ latency is only timed for genuine replies
class _WS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def send_bytes(self, data: bytes) -> None:
        pass


async def test_audio_left_over_from_an_interrupted_reply_is_not_timed():
    import time

    from app.agent.gateway import VoiceSession
    from app.agent.live import LiveEvent
    from app.config import get_settings

    ws = _WS()
    v = VoiceSession(ws, connector=None, settings=get_settings())  # type: ignore[arg-type]
    # Agent is mid-reply when the driver types "haan": the next audio chunk is still the old reply.
    v.agent_speaking, v.stale_audio, v.awaiting_reply, v.last_voice_at = True, True, True, time.perf_counter()
    await v.on_event(None, LiveEvent(kind="audio", audio=b"\x00\x00"))       # type: ignore[arg-type]
    assert not [m for m in ws.sent if m["type"] == "latency"]
    await v.on_event(None, LiveEvent(kind="interrupted"))                     # type: ignore[arg-type]
    await v.on_event(None, LiveEvent(kind="audio", audio=b"\x00\x00"))       # type: ignore[arg-type]
    assert [m["type"] for m in ws.sent].count("latency") == 1                 # the genuine reply is timed once
