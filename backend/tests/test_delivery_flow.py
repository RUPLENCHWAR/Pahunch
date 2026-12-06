"""End-to-end business scenarios against real PostgreSQL (S1–S6 in docs/TEST_PLAN.md)."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.core.errors import AppError, ConflictError
from app.data.models import AuditLog, Customer, Delivery, Driver, Event, LedgerEntry, SandboxClaim, SandboxTmsPod, SandboxUpiPayment
from app.events.audit import verify_chain
from app.services import approvals, deliveries, payments
from app.services.schemas import DecisionIn, ProposeDeliveryIn, ReviseDeliveryIn


def key() -> str:
    return f"test-{uuid.uuid4()}"


def proposal(ravi, order, **kw) -> ProposeDeliveryIn:
    return ProposeDeliveryIn(driver_id=ravi.id, order_id=order.id, **kw)


async def ledger(session, delivery_id):
    rows = (await session.execute(select(LedgerEntry.kind, LedgerEntry.amount_paise)
                                  .where(LedgerEntry.delivery_id == delivery_id))).all()
    return sorted((k, a) for k, a in rows)


# ---------------------------------------------------------------- S1 clean delivery
async def test_s1_clean_delivery_closes_without_a_human(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    assert d.status == "pending_confirmation" and d.issues == [] and d.approvals == []
    assert "Gupta Stores: 20 of 20 cartons accepted in good condition" in d.read_back

    c = await deliveries.confirm(session, d.id)
    assert c.status == "committed"
    assert (c.undo_until - c.committed_at) == timedelta(seconds=60)
    assert await ledger(session, d.id) == [("cash_collected", 10_000_00)]
    driver = await session.get(Driver, ravi.id, populate_existing=True)
    assert driver.cash_in_hand_paise == 10_000_00
    pods = (await session.execute(select(SandboxTmsPod))).scalars().all()
    assert len(pods) == 1 and pods[0].order_code == "ORD-1041"


# ---------------------------------------------------------------- S2 hero scenario
async def test_s2_correction_damage_cash_and_upi_balance(session, ravi, orders):
    order = orders["ORD-1042"]
    # Driver first says 40 delivered, all cash 12,000 → the rules spot a short payment...
    d = await deliveries.propose(session, proposal(ravi, order, delivered_qty=40, cash_paise=12_000_00), idempotency_key=key())
    assert d.status == "pending_approval"
    # ...then corrects himself: "nahi nahi, 38 – do damage, baaki UPI pe bhejo".
    d = await deliveries.revise(session, d.id, ReviseDeliveryIn(delivered_qty=38, damaged_qty=2, upi_for_balance=True))
    assert d.status == "pending_confirmation", d.issues
    assert (d.due_paise, d.cash_paise, d.upi_paise, d.short_paise) == (19_000_00, 12_000_00, 7_000_00, 0)
    assert all(a.status == "expired" for a in d.approvals)  # stale approval withdrawn automatically

    c = await deliveries.confirm(session, d.id)
    assert c.status == "committed"
    assert c.upi_link is not None and c.upi_link.amount_paise == 7_000_00 and c.upi_link.status == "sent"
    assert c.claim is not None and c.claim.damaged_qty == 2 and c.claim.amount_paise == 1_000_00 and c.claim.status == "submitted"
    assert await ledger(session, d.id) == [("cash_collected", 12_000_00), ("upi_requested", 7_000_00)]

    # The shop pays the UPI link → received entry + invoice settled.
    await payments.simulate_upi_payment(session, c.upi_link.provider_ref)
    assert ("upi_received", 7_000_00) in await ledger(session, d.id)
    refreshed = await deliveries.get(session, d.id)
    assert refreshed.upi_link.status == "paid"


# ---------------------------------------------------------------- S3 short payment + approval
async def test_s3_short_payment_waits_for_dispatcher_then_commits(session, ravi, orders):
    order = orders["ORD-1044"]  # ₹22,500 invoice
    d = await deliveries.propose(session, proposal(ravi, order, delivered_qty=15, cash_paise=20_000_00), idempotency_key=key())
    assert d.status == "pending_approval"
    assert [a.kind for a in d.approvals] == ["short_payment"]
    assert d.short_paise == 2_500_00
    # X5: Joshi already owes ₹23,500 of a ₹25,000 limit, so this short payment breaches it.
    payload = d.approvals[0].payload
    assert payload["exceeds_credit_limit"] is True and payload["outstanding_after_paise"] == 26_000_00
    assert "credit limit" in d.approvals[0].reason

    with pytest.raises(ConflictError):  # money can't move before a human approves
        await deliveries.confirm(session, d.id)

    await approvals.decide(session, d.approvals[0].id, DecisionIn(decision="approve", note="Regular customer, pays Friday"))
    d = await deliveries.get(session, d.id)
    assert d.status == "pending_confirmation"

    c = await deliveries.confirm(session, d.id)
    assert c.status == "committed"
    assert await ledger(session, d.id) == [("cash_collected", 20_000_00), ("short_payment", 2_500_00)]
    customer = await session.get(Customer, order.customer_id, populate_existing=True)
    assert customer.outstanding_paise == 23_500_00 + 2_500_00


async def test_rejected_approval_rejects_the_delivery(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1044"], delivered_qty=15, cash_paise=1_000_00), idempotency_key=key())
    await approvals.decide(session, d.approvals[0].id, DecisionIn(decision="reject", note="Call the shop first"))
    d = await deliveries.get(session, d.id)
    assert d.status == "rejected"
    # Driver can start a fresh closure for the same order afterwards.
    again = await deliveries.propose(session, proposal(ravi, orders["ORD-1044"], delivered_qty=15, cash_paise=22_500_00), idempotency_key=key())
    assert again.status == "pending_confirmation"


# ---------------------------------------------------------------- S4 duplicates
async def test_s4_closing_the_same_order_twice_is_refused_and_audited(session, ravi, orders):
    """Phase 4 rule: never close an order twice – refused outright, nothing written, dispatcher can see it."""
    order = orders["ORD-1045"]
    first = await deliveries.propose(session, proposal(ravi, order, delivered_qty=8, cash_paise=17_600_00), idempotency_key=key())
    await deliveries.confirm(session, first.id)

    with pytest.raises(ConflictError) as e:
        await deliveries.propose(session, proposal(ravi, order, delivered_qty=8, cash_paise=17_600_00), idempotency_key=key())
    assert e.value.code == "ORDER_ALREADY_CLOSED" and e.value.details["delivery_id"] == str(first.id)
    rows = (await session.execute(select(Delivery).where(Delivery.order_id == order.id))).unique().scalars().all()
    assert [r.status for r in rows] == ["committed"]
    blocked = (await session.execute(select(AuditLog).where(AuditLog.action == "delivery.duplicate_blocked"))).scalars().all()
    assert len(blocked) == 1


async def test_second_in_progress_closure_is_refused(session, ravi, orders):
    order = orders["ORD-1041"]
    first = await deliveries.propose(session, proposal(ravi, order, delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    with pytest.raises(ConflictError) as e:
        await deliveries.propose(session, proposal(ravi, order, delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    assert e.value.code == "DELIVERY_IN_PROGRESS" and e.value.details["delivery_id"] == str(first.id)


async def test_same_idempotency_key_returns_the_same_delivery(session, ravi, orders):
    k = key()
    a = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=k)
    b = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=k)
    assert a.id == b.id


async def test_approval_after_a_correction_unblocks_the_delivery(session, ravi, orders):
    """Regression (found by the UI walkthrough): a correction supersedes the first approval;
    approving the new one must move the delivery on, even though the old one is 'expired'."""
    order = orders["ORD-1045"]   # ₹17,600 due
    d = await deliveries.propose(session, proposal(ravi, order, delivered_qty=8, cash_paise=10_000_00), idempotency_key=key())
    d = await deliveries.revise(session, d.id, ReviseDeliveryIn(cash_paise=12_000_00))   # still short
    assert [a.status for a in d.approvals] == ["expired", "pending"]
    await approvals.decide(session, d.approvals[1].id, DecisionIn(decision="approve"))
    assert (await deliveries.get(session, d.id)).status == "pending_confirmation"


# ---------------------------------------------------------------- S5 high-value damage
async def test_s5_high_value_damage_needs_approval_and_claim_is_approved(session, ravi, orders):
    order = orders["ORD-1043"]  # 10 tins × ₹2,000
    d = await deliveries.propose(session, proposal(ravi, order, delivered_qty=7, damaged_qty=3, cash_paise=14_000_00), idempotency_key=key())
    assert [a.kind for a in d.approvals] == ["high_value_damage"]
    await approvals.decide(session, d.approvals[0].id, DecisionIn(decision="approve"))
    c = await deliveries.confirm(session, d.id)
    assert c.claim.status == "approved" and c.claim.amount_paise == 6_000_00
    claim = (await session.execute(select(SandboxClaim))).scalar_one()
    assert claim.status == "open"


# ---------------------------------------------------------------- S6 undo
async def test_s6_undo_within_window_reverses_everything(session, ravi, orders):
    order = orders["ORD-1042"]
    d = await deliveries.propose(session, proposal(ravi, order, delivered_qty=38, damaged_qty=2, cash_paise=12_000_00,
                                                   upi_for_balance=True), idempotency_key=key())
    c = await deliveries.confirm(session, d.id)

    u = await deliveries.undo(session, d.id, now=c.committed_at + timedelta(seconds=45))
    assert u.status == "undone"
    entries = await ledger(session, d.id)
    assert entries.count(("reversal", 12_000_00)) == 1 and entries.count(("reversal", 7_000_00)) == 1
    assert u.upi_link.status == "cancelled" and u.claim.status == "withdrawn"
    driver = await session.get(Driver, ravi.id, populate_existing=True)
    assert driver.cash_in_hand_paise == 0
    upi = (await session.execute(select(SandboxUpiPayment))).scalar_one()
    pod = (await session.execute(select(SandboxTmsPod))).scalar_one()
    assert upi.status == "cancelled" and pod.status == "voided"
    # The order is open again, so the driver can redo the closure.
    again = await deliveries.propose(session, proposal(ravi, order, delivered_qty=40, cash_paise=20_000_00), idempotency_key=key())
    assert again.status == "pending_confirmation"


async def test_s6_undo_after_60_seconds_is_refused(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    c = await deliveries.confirm(session, d.id)
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id, now=c.committed_at + timedelta(seconds=61))
    assert e.value.code == "UNDO_WINDOW_EXPIRED"


async def test_undo_blocked_once_customer_paid_by_upi(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1042"], delivered_qty=40, cash_paise=5_000_00,
                                                   upi_for_balance=True), idempotency_key=key())
    c = await deliveries.confirm(session, d.id)
    await payments.simulate_upi_payment(session, c.upi_link.provider_ref)
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id)
    assert e.value.code == "UNDO_BLOCKED_UPI_PAID"


# ---------------------------------------------------------------- guards and audit
async def test_driver_cannot_close_someone_elses_order(session, ravi, orders):
    with pytest.raises(AppError) as e:
        await deliveries.propose(session, proposal(ravi, orders["ORD-2041"], delivered_qty=30, cash_paise=15_000_00), idempotency_key=key())
    assert e.value.code == "ORDER_NOT_ASSIGNED_TO_DRIVER"


async def test_confirm_twice_is_safe(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    await deliveries.confirm(session, d.id)
    await deliveries.confirm(session, d.id)
    assert await ledger(session, d.id) == [("cash_collected", 10_000_00)]


async def test_every_step_is_audited_and_chain_verifies(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1042"], delivered_qty=38, damaged_qty=2,
                                                   cash_paise=12_000_00, upi_for_balance=True), idempotency_key=key())
    await deliveries.confirm(session, d.id)
    actions = (await session.execute(select(Event.action).order_by(Event.id))).scalars().all()
    for expected in ("delivery.proposed", "tms.pod_recorded", "ledger.cash_collected", "upi.link_created",
                     "ledger.upi_requested", "claim.opened", "delivery.committed"):
        assert expected in actions
    assert await verify_chain(session) == (True, None)


async def test_ledger_and_audit_log_cannot_be_edited(session, ravi, orders):
    d = await deliveries.propose(session, proposal(ravi, orders["ORD-1041"], delivered_qty=20, cash_paise=10_000_00), idempotency_key=key())
    await deliveries.confirm(session, d.id)
    for sql in ("UPDATE ledger_entries SET amount_paise = 1", "DELETE FROM audit_logs"):
        with pytest.raises(DBAPIError, match="append-only"):
            await session.execute(text(sql))
        await session.rollback()
    assert (await session.execute(select(func.count()).select_from(Event))).scalar_one() > 0
