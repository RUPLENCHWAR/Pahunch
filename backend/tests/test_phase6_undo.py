"""Phase 6 – spoken confirmation and the 60-second undo.

Hero facts: Sharma Traders ORD-1042, 40 × ₹500. 38 accepted, 2 damaged (claim ₹1,000), ₹12,000 cash,
balance ₹7,000 by a sandbox UPI link. The window is enforced by the server (`now` injected here).
"""

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.errors import ConflictError
from app.data.db import get_sessionmaker
from app.data.models import AuditLog, DamageClaim, Delivery, LedgerEntry, Payment, UndoTransaction
from app.events.audit import verify_chain
from app.services import deliveries, payments
from app.services.schemas import ProposeDeliveryIn, VerifyUpiIn

pytestmark = pytest.mark.asyncio

HERO = dict(delivered_qty=38, damaged_qty=2, cash_paise=12_000_00, upi_for_balance=True)


async def _hero(session, ravi, orders, **kw):
    return await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, **(HERO | kw)),
                                    idempotency_key=f"p6-{uuid.uuid4()}")


async def _count(session, model, *where) -> int:
    return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


# ================================================================ read-back before saving
async def test_read_back_always_states_all_six_facts(session, ravi, orders):
    d = await _hero(session, ravi, orders)
    c = d.confirmation
    assert (c.delivered_qty, c.damaged_qty, c.cash_paise, c.upi_requested_paise) == (38, 2, 12_000_00, 7_000_00)
    assert c.upi_kind == "sandbox_link" and c.pending_approvals == [] and c.approval_status == "none needed"
    assert c.claim_status == "₹1,000 – filed when you confirm"
    assert c.spoken == ("38 cartons delivered, 2 damaged, cash ₹12,000, UPI request ₹7,000 (sandbox link – not a payment), "
                        "approval: none needed, claim: ₹1,000 – filed when you confirm.")
    assert "sandbox UPI link for ₹7,000 will be sent (a payment request, not a payment)" in d.read_back
    assert d.read_back.endswith("Approval: none needed. Claim: ₹1,000 – filed when you confirm.")
    assert await _count(session, LedgerEntry) == 0                     # nothing saved before the yes


async def test_read_back_names_pending_approvals(session, ravi, orders):
    d = await _hero(session, ravi, orders, damaged_qty=0, delivered_qty=40, cash_paise=15_000_00, upi_for_balance=False)
    assert d.status == "pending_approval"
    assert d.confirmation.pending_approvals == ["short payment"]
    assert d.confirmation.approval_status == "waiting for the dispatcher (short payment)"
    assert d.confirmation.upi_kind == "none" and d.confirmation.claim_status == "none"


# ================================================================ after saving
async def test_saved_result_shows_summary_and_a_server_side_timer(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    assert d.status == "committed" and d.final_summary.startswith("ORD-1042 Sharma Traders: delivery completed")
    assert "UPI link for ₹7,000 sent – payment pending, NOT yet received" in d.final_summary
    assert 58 <= d.undo_seconds_left <= 60 and d.server_time is not None
    assert d.confirmation.claim_status == "₹1,000 – submitted"


# ================================================================ successful undo
async def test_successful_undo_uses_compensating_entries_and_keeps_the_originals(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    originals = (await session.execute(select(LedgerEntry.id, LedgerEntry.kind, LedgerEntry.amount_paise)
                                       .where(LedgerEntry.delivery_id == d.id))).all()
    pays_before = await _count(session, Payment, Payment.delivery_id == d.id)

    u = await deliveries.undo(session, d.id, now=d.committed_at + timedelta(seconds=30))
    assert u.status == "undone" and u.undo_seconds_left is None
    rows = (await session.execute(select(LedgerEntry).where(LedgerEntry.delivery_id == d.id))).scalars().all()
    kept = [r for r in rows if r.kind != "reversal"]
    reversals = [r for r in rows if r.kind == "reversal"]
    assert sorted((r.id, r.kind, r.amount_paise) for r in kept) == sorted(originals)        # nothing deleted
    assert sorted(r.reverses_id for r in reversals) == sorted(o.id for o in originals)        # one reversal per original
    assert await _count(session, Payment, Payment.delivery_id == d.id) == pays_before          # rows kept, status changed
    assert u.upi_link.status == "cancelled" and u.claim.status == "withdrawn"
    assert u.undo_summary.startswith("ORD-1042 undone with 30 s left")
    assert "cash entry ₹12,000 reversed" in u.undo_summary and "UPI ₹7,000 request cancelled" in u.undo_summary
    assert "damage claim ₹1,000 withdrawn" in u.undo_summary and "originals kept" in u.undo_summary
    actions = [a for (a,) in (await session.execute(select(AuditLog.action).order_by(AuditLog.id))).all()]
    assert "delivery.committed" in actions and "delivery.undone" in actions                  # both in the history
    assert actions.index("delivery.committed") < actions.index("delivery.undone")
    assert (await verify_chain(session))[0] is True


# ================================================================ expired undo
async def test_undo_after_the_window_is_refused_and_changes_nothing(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    ok_at_59 = d.committed_at + timedelta(seconds=59)
    late = d.committed_at + timedelta(seconds=61)
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id, now=late)
    assert e.value.code == "UNDO_WINDOW_EXPIRED"
    after = await deliveries.get(session, d.id)
    assert after.status == "committed" and after.upi_link.status != "cancelled" and after.claim.status != "withdrawn"
    assert await _count(session, LedgerEntry, LedgerEntry.kind == "reversal") == 0
    refused = (await session.execute(select(UndoTransaction).where(UndoTransaction.delivery_id == d.id))).scalar_one()
    assert refused.status == "refused"
    assert (await deliveries.undo(session, d.id, now=ok_at_59)).status == "undone"           # 59 s is still inside


async def test_window_comes_from_the_server_clock_not_the_caller(session, ravi, orders):
    """No `now` from the client: the server's clock decides. Push the commit 2 minutes into the past."""
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    await session.execute(update(Delivery).where(Delivery.id == d.id).values(undo_until=d.undo_until - timedelta(minutes=2)))
    await session.commit()
    assert (await deliveries.get(session, d.id)).undo_seconds_left == 0
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id)
    assert e.value.code == "UNDO_WINDOW_EXPIRED"


# ================================================================ repeated and simultaneous undo
async def test_repeated_undo_is_idempotent(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    first = await deliveries.undo(session, d.id)
    reversals = await _count(session, LedgerEntry, LedgerEntry.kind == "reversal")
    second = await deliveries.undo(session, d.id)
    third = await deliveries.undo(session, d.id, now=d.committed_at + timedelta(minutes=5))  # even after the window
    assert first.status == second.status == third.status == "undone"
    assert await _count(session, LedgerEntry, LedgerEntry.kind == "reversal") == reversals
    assert await _count(session, UndoTransaction, UndoTransaction.status == "completed") == 1
    assert await _count(session, AuditLog, AuditLog.action == "delivery.undone") == 1


async def test_simultaneous_undo_requests_reverse_once(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    originals = await _count(session, LedgerEntry, LedgerEntry.delivery_id == d.id)

    async def press():
        async with get_sessionmaker()() as s:
            return await deliveries.undo(s, d.id)

    results = await asyncio.gather(press(), press(), press(), press(), return_exceptions=True)
    assert all(not isinstance(r, Exception) and r.status == "undone" for r in results), results
    session.expire_all()
    assert await _count(session, LedgerEntry, LedgerEntry.kind == "reversal") == originals
    assert await _count(session, UndoTransaction, UndoTransaction.status == "completed") == 1
    assert await _count(session, DamageClaim, DamageClaim.status == "withdrawn") == 1


# ================================================================ settled payments are never reversed
async def test_settled_upi_payment_is_never_reversed(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders)).id)
    await payments.simulate_upi_payment(session, d.upi_link.provider_ref)       # customer paid the link
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id)
    assert e.value.code == "UNDO_BLOCKED_UPI_PAID" and "never reverses a completed payment" in e.value.message
    after = await deliveries.get(session, d.id)
    assert after.status == "committed" and after.settlement.payment.upi_received_paise == 7_000_00


async def test_verified_shop_upi_is_never_reversed(session, ravi, orders):
    d = await deliveries.confirm(session, (await _hero(session, ravi, orders, upi_paid_at_shop=True, upi_reference="T123")).id)
    pay = next(p for p in d.payments if p.method == "upi")
    await payments.verify_reported_upi(session, pay.id, VerifyUpiIn(decision="received"))
    with pytest.raises(ConflictError) as e:
        await deliveries.undo(session, d.id)
    assert e.value.code == "UNDO_BLOCKED_UPI_PAID"
