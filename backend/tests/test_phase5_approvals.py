"""Phase 5 – human-in-the-loop approvals.

Triggers (idea submission, slide 5): short payment, damage above ₹5,000, duplicate order, unclear audio
(confidence below 0.7 – asked to repeat once, then a dispatcher decides). For each: the approval is created
automatically with the full context, the agent is suspended, approve resumes the exact pending workflow and
executes once, reject and timeout execute nothing, repeated and concurrent clicks decide only once.

Seed facts used: ORD-1041 Gupta Stores 20 × ₹500 = ₹10,000 · ORD-1042 Sharma Traders 40 × ₹500 = ₹20,000 ·
ORD-1043 Patel Kirana 10 × ₹2,000 = ₹20,000. Dispatcher on duty: Meera Joshi.
"""

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.errors import ConflictError
from app.data.db import get_sessionmaker
from app.data.models import (
    AgentSession,
    Approval,
    AuditLog,
    DamageClaim,
    Delivery,
    Invoice,
    LedgerEntry,
    Order,
    OrderLine,
    Payment,
    SandboxClaim,
    SandboxTmsPod,
    WorkflowStep,
)
from app.services import agent_sessions, approvals, deliveries
from app.services.schemas import DecisionIn, ProposeDeliveryIn, ReviseDeliveryIn, SessionIn

pytestmark = pytest.mark.asyncio

APPROVE = DecisionIn(decision="approve")
REJECT = DecisionIn(decision="reject", note="Call the shop first")


def key() -> str:
    return f"p5-{uuid.uuid4()}"


async def _session(session, ravi) -> uuid.UUID:
    s = await agent_sessions.start(session, SessionIn(driver_id=ravi.id, language="hinglish", channel="app"))
    return s.id


async def _propose(session, ravi, order, sid=None, **kw):
    return await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=order.id, session_id=sid, **kw),
                                    idempotency_key=key())


async def _count(session, model, *where) -> int:
    return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def _executed(session, delivery_id) -> dict[str, int]:
    """Everything an executed closure writes. All zero = nothing was executed."""
    return {
        "ledger": await _count(session, LedgerEntry, LedgerEntry.delivery_id == delivery_id),
        "payments": await _count(session, Payment, Payment.delivery_id == delivery_id),
        "claims": await _count(session, DamageClaim, DamageClaim.delivery_id == delivery_id),
        "sandbox_claims": await _count(session, SandboxClaim),
        "pods": await _count(session, SandboxTmsPod),
    }


async def _steps(session, delivery_id) -> dict[str, str]:
    rows = (await session.execute(select(WorkflowStep).where(WorkflowStep.delivery_id == delivery_id))).scalars().all()
    return {r.step: r.status for r in rows}


async def _agent_status(session, sid) -> str:
    session.expire_all()
    return (await session.get(AgentSession, sid)).status


# ============================================================== trigger 1 – short payment
async def test_short_payment_creates_an_approval_with_everything_the_dispatcher_needs(session, ravi, orders):
    sid = await _session(session, ravi)
    d = await _propose(session, ravi, orders["ORD-1042"], sid, delivered_qty=40, cash_paise=15_000_00)
    assert d.status == "pending_approval" and d.short_paise == 5_000_00
    assert await _agent_status(session, sid) == "suspended"                      # agent paused while waiting

    [ap] = await approvals.list_approvals(session)
    assert ap.kind == "short_payment" and ap.status == "pending"
    c = ap.context
    assert (c.driver_name, c.driver_code, c.customer_name, c.order_code, c.invoice_number) == (
        "Ravi Kumar", "D-101", "Sharma Traders", "ORD-1042", "INV-1042")
    assert (c.invoice_paise, c.due_paise, c.cash_paise, c.upi_paise, c.short_paise) == (20_000_00, 20_000_00, 15_000_00, 0, 5_000_00)
    assert (c.ordered_qty, c.delivered_qty, c.damaged_qty) == (40, 40, 0)
    assert "₹5,000 unpaid" in c.requested_action and "Sharma Traders' outstanding" in c.requested_action
    assert "Nothing is executed" in c.on_reject
    assert ap.expires_at == ap.requested_at + timedelta(seconds=600)
    assert "Short by ₹5,000" in ap.reason
    one = await approvals.get(session, ap.id)                                     # same details by id
    assert one.context.requested_action == c.requested_action


# ============================================================== trigger 2 – damage above ₹5,000
async def test_high_value_damage_rejected_executes_nothing_and_records_the_approver(session, ravi, orders):
    sid = await _session(session, ravi)
    d = await _propose(session, ravi, orders["ORD-1043"], sid, delivered_qty=7, damaged_qty=3, cash_paise=14_000_00)
    assert d.status == "pending_approval" and d.damage_value_paise == 6_000_00
    await deliveries.driver_confirm(session, d.id)                                # the driver already said "haan"
    [ap] = await approvals.list_approvals(session)
    assert ap.kind == "high_value_damage" and "₹6,000" in ap.context.requested_action and ap.context.driver_confirmed

    out = await approvals.decide(session, ap.id, REJECT)
    assert out.status == "rejected" and out.decided_by_name == "Meera Joshi" and out.decided_at is not None
    assert out.decision_note == "Call the shop first"
    d = await deliveries.get(session, d.id)
    assert d.status == "rejected"
    assert await _executed(session, d.id) == {"ledger": 0, "payments": 0, "claims": 0, "sandbox_claims": 0, "pods": 0}
    steps = await _steps(session, d.id)
    assert steps["approval"] == "failed"
    assert all(steps[s] == "skipped" for s in approvals.EXECUTION_STEPS)
    assert await _agent_status(session, sid) == "active"                          # resumed to tell the driver
    audit = (await session.execute(select(AuditLog).where(AuditLog.action == "approval.rejected"))).scalar_one()
    assert audit.actor_type == "dispatcher" and audit.payload["decided_by_name"] == "Meera Joshi"


async def test_high_value_damage_approved_resumes_and_executes_exactly_once(session, ravi, orders):
    sid = await _session(session, ravi)
    d = await _propose(session, ravi, orders["ORD-1043"], sid, delivered_qty=7, damaged_qty=3, cash_paise=14_000_00)
    await deliveries.driver_confirm(session, d.id)
    [ap] = await approvals.list_approvals(session)
    await approvals.decide(session, ap.id, APPROVE)
    d = await deliveries.get(session, d.id)
    assert d.status == "committed"                                                # resumed the pending closure, no re-entry
    ex = await _executed(session, d.id)
    assert ex["claims"] == 1 and ex["pods"] == 1 and ex["payments"] == 1
    assert d.claim.amount_paise == 6_000_00
    assert await _agent_status(session, sid) == "active"


# ============================================================== trigger 3 – duplicate order
async def _second_gupta_order(session, orders) -> Order:
    """A second order for Gupta Stores today with the same ₹10,000 value (the duplicate risk the rules look for)."""
    src = orders["ORD-1041"]
    o = Order(code="ORD-1046", distributor_id=src.distributor_id, customer_id=src.customer_id, driver_id=src.driver_id,
              route_date=src.route_date, stop_seq=6, status="assigned")
    session.add(o)
    await session.flush()
    session.add(OrderLine(order_id=o.id, sku="ATTA10", qty=20, unit_price_paise=500_00))
    session.add(Invoice(order_id=o.id, number="INV-1046", amount_paise=10_000_00))
    await session.commit()
    return (await session.execute(select(Order).where(Order.id == o.id))).unique().scalar_one()


async def test_duplicate_order_needs_approval_and_continues_after_it(session, ravi, orders):
    first = await _propose(session, ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00)
    await deliveries.confirm(session, first.id)
    dup = await _second_gupta_order(session, orders)

    d = await _propose(session, ravi, dup, delivered_qty=20, cash_paise=10_000_00)
    assert d.status == "pending_approval"
    [ap] = await approvals.list_approvals(session)
    assert ap.kind == "duplicate_order" and "ORD-1041" in ap.context.requested_action
    assert ap.context.customer_name == "Gupta Stores" and ap.context.order_code == "ORD-1046"

    await approvals.decide(session, ap.id, APPROVE)
    d = await deliveries.get(session, d.id)
    assert d.status == "pending_confirmation"                                     # waits for the driver's yes
    d = await deliveries.confirm(session, d.id)
    assert d.status == "committed"


async def test_closing_the_same_order_twice_stays_blocked_even_with_approvals(session, ravi, orders):
    """'Never close an order twice' is not something a dispatcher can override."""
    first = await _propose(session, ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00)
    await deliveries.confirm(session, first.id)
    with pytest.raises(ConflictError) as e:
        await _propose(session, ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00)
    assert e.value.code == "ORDER_ALREADY_CLOSED"


# ============================================================== trigger 4 – unclear audio
async def test_unclear_audio_asks_once_then_escalates_to_the_dispatcher(session, ravi, orders):
    sid = await _session(session, ravi)
    d = await _propose(session, ravi, orders["ORD-1041"], sid, delivered_qty=20, cash_paise=10_000_00, confidence=0.5)
    assert d.status == "needs_clarification"                                      # first time: ask the driver to repeat
    assert await _count(session, Approval) == 0

    d = await deliveries.revise(session, d.id, ReviseDeliveryIn(confidence=0.55))
    assert d.status == "pending_approval"                                         # still unclear after the repeat
    [ap] = await approvals.list_approvals(session)
    assert ap.kind == "low_confidence" and "0.55" in ap.reason
    assert ap.context.confidence == 0.55 and "Gupta Stores" in ap.context.requested_action
    assert await _agent_status(session, sid) == "suspended"

    await approvals.decide(session, ap.id, APPROVE)
    d = await deliveries.get(session, d.id)
    assert d.status == "pending_confirmation"
    assert await _agent_status(session, sid) == "active"


async def test_clear_repeat_needs_no_dispatcher(session, ravi, orders):
    d = await _propose(session, ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00, confidence=0.5)
    d = await deliveries.revise(session, d.id, ReviseDeliveryIn(confidence=0.9))
    assert d.status == "pending_confirmation" and await _count(session, Approval) == 0


# ============================================================== timeout
async def test_timeout_expires_the_request_and_executes_nothing(session, ravi, orders):
    sid = await _session(session, ravi)
    d = await _propose(session, ravi, orders["ORD-1042"], sid, delivered_qty=40, cash_paise=15_000_00)
    await deliveries.driver_confirm(session, d.id)
    [ap] = await approvals.list_approvals(session)

    assert await approvals.expire_overdue(session, now=ap.requested_at + timedelta(seconds=599)) == 0   # not yet
    assert await approvals.expire_overdue(session, now=ap.requested_at + timedelta(seconds=601)) == 1
    out = await approvals.get(session, ap.id)
    assert out.status == "expired" and "timed out" in out.decision_note and out.decided_by is None
    d = await deliveries.get(session, d.id)
    assert d.status == "rejected"
    assert await _executed(session, d.id) == {"ledger": 0, "payments": 0, "claims": 0, "sandbox_claims": 0, "pods": 0}
    assert (await _steps(session, d.id))["approval"] == "failed"
    assert await _agent_status(session, sid) == "active"
    ev = (await session.execute(select(AuditLog).where(AuditLog.action == "approval.decided"))).scalar_one()
    assert ev.payload["decision"] == "expired"

    with pytest.raises(ConflictError) as e:                                       # a late click changes nothing
        await approvals.decide(session, ap.id, APPROVE)
    assert e.value.code == "APPROVAL_EXPIRED"


async def test_click_after_the_deadline_is_refused_even_before_the_sweeper_runs(session, ravi, orders):
    d = await _propose(session, ravi, orders["ORD-1042"], delivered_qty=40, cash_paise=15_000_00)
    [ap] = await approvals.list_approvals(session)
    await session.execute(update(Approval).where(Approval.id == ap.id).values(requested_at=ap.requested_at - timedelta(minutes=11)))
    await session.commit()
    with pytest.raises(ConflictError) as e:
        await approvals.decide(session, ap.id, APPROVE)
    assert e.value.code == "APPROVAL_EXPIRED"
    assert (await deliveries.get(session, d.id)).status == "rejected"
    assert await _executed(session, d.id) == {"ledger": 0, "payments": 0, "claims": 0, "sandbox_claims": 0, "pods": 0}


# ============================================================== repeated and concurrent clicks
async def test_repeated_clicks_decide_only_once(session, ravi, orders):
    d = await _propose(session, ravi, orders["ORD-1043"], delivered_qty=7, damaged_qty=3, cash_paise=14_000_00)
    await deliveries.driver_confirm(session, d.id)
    [ap] = await approvals.list_approvals(session)

    first = await approvals.decide(session, ap.id, APPROVE)
    again = await approvals.decide(session, ap.id, APPROVE)                       # double click
    assert first.decided_at == again.decided_at and again.status == "approved"
    assert await _count(session, AuditLog, AuditLog.action == "approval.approved") == 1
    assert (await _executed(session, d.id))["claims"] == 1

    with pytest.raises(ConflictError) as e:                                       # reject after approve
        await approvals.decide(session, ap.id, REJECT)
    assert e.value.code == "APPROVAL_ALREADY_DECIDED" and e.value.details["decided_by"] == "Meera Joshi"
    assert (await deliveries.get(session, d.id)).status == "committed"


async def test_two_dispatchers_clicking_at_once_execute_once(session, ravi, orders):
    order_id = orders["ORD-1043"].id
    d = await _propose(session, ravi, orders["ORD-1043"], delivered_qty=7, damaged_qty=3, cash_paise=14_000_00)
    await deliveries.driver_confirm(session, d.id)
    [ap] = await approvals.list_approvals(session)

    async def click(decision: DecisionIn):
        async with get_sessionmaker()() as s:
            return await approvals.decide(s, ap.id, decision)

    results = await asyncio.gather(click(APPROVE), click(APPROVE), click(APPROVE), return_exceptions=True)
    assert all(not isinstance(r, Exception) and r.status == "approved" for r in results)
    session.expire_all()
    assert await _count(session, Delivery, Delivery.order_id == order_id, Delivery.status == "committed") == 1
    assert (await _executed(session, d.id))["claims"] == 1
    assert await _count(session, AuditLog, AuditLog.action == "approval.approved") == 1


async def test_approve_and_reject_at_once_one_wins_the_other_is_refused(session, ravi, orders):
    d = await _propose(session, ravi, orders["ORD-1042"], delivered_qty=40, cash_paise=15_000_00)
    [ap] = await approvals.list_approvals(session)

    async def click(decision: DecisionIn):
        async with get_sessionmaker()() as s:
            return await approvals.decide(s, ap.id, decision)

    results = await asyncio.gather(click(APPROVE), click(REJECT), return_exceptions=True)
    wins = [r for r in results if not isinstance(r, Exception)]
    losses = [r for r in results if isinstance(r, Exception)]
    assert len(wins) == 1 and len(losses) == 1
    assert isinstance(losses[0], ConflictError) and losses[0].code == "APPROVAL_ALREADY_DECIDED"
    session.expire_all()
    status = (await deliveries.get(session, d.id)).status
    assert status == ("pending_confirmation" if wins[0].status == "approved" else "rejected")
