"""Phase 4 – end-to-end delivery workflow automation.

Driver input (exactly as in the brief):
  "Sharma Traders ka order deliver ho gaya, 40 cartons… nahi nahi, 38, do damage the.
   ₹12,000 cash liya, baaki UPI pe bhejo."

Interpretation used (and read back to the driver before anything is saved): 38 cartons accepted in good
condition, 2 damaged (not delivered, not billed → damage claim), 38 + 2 = 40 = the invoice quantity.
Sharma Traders, ORD-1042: 40 cartons atta × ₹500 = ₹20,000 invoice.
  due   = 38 × ₹500 = ₹19,000      cash = ₹12,000      UPI balance = ₹7,000      claim = 2 × ₹500 = ₹1,000

The tool calls below are the ones Gemini made for this sentence in the real run (5 Dec 2026, Cloud Shell);
here they run without Gemini so every database record can be checked exactly.
"""

import pytest
from sqlalchemy import func, select

from app.agent.tools import ToolContext, execute
from app.data.models import (
    AgentSession,
    AuditLog,
    Customer,
    DamageClaim,
    Delivery,
    LedgerEntry,
    Order,
    Payment,
    SandboxClaim,
    WorkflowStep,
)
from app.data.seed import today_ist
from app.events.audit import verify_chain
from app.services import agent_sessions, approvals, deliveries, payments, routes
from app.services.schemas import DecisionIn, SessionIn

pytestmark = pytest.mark.asyncio

UTTERANCE = "Sharma Traders ka order deliver ho gaya, 40 cartons… nahi nahi, 38, do damage the. ₹12,000 cash liya, baaki UPI pe bhejo."
DRAFT = dict(order="Sharma Traders", delivered_qty=38, damaged_qty=2, returned_qty=0, cash_rupees=12000,
             upi_for_balance=True, confidence=0.92)


async def _ctx(session, ravi) -> ToolContext:
    s = await agent_sessions.start(session, SessionIn(driver_id=ravi.id, language="hinglish", channel="app"))
    return ToolContext(driver_id=ravi.id, session_id=s.id, language="hinglish")


async def _count(session, model, *where) -> int:
    return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def _steps(session, delivery_id) -> dict[str, str]:
    rows = (await session.execute(select(WorkflowStep).where(WorkflowStep.delivery_id == delivery_id))).scalars().all()
    return {r.step: r.status for r in rows}


async def _ledger(session, delivery_id) -> list[tuple[str, int]]:
    rows = (await session.execute(select(LedgerEntry).where(LedgerEntry.delivery_id == delivery_id)
                                  .order_by(LedgerEntry.created_at))).scalars().all()
    return sorted((r.kind, r.amount_paise) for r in rows)


# =================================================================== the brief's scenario, start to finish
async def test_full_scenario_from_utterance_to_database_records(session, ravi):
    ctx = await _ctx(session, ravi)

    # 1–2. identify driver + active order, retrieve order and invoice
    order = await execute(ctx, "get_order_details", {"order": "Sharma Traders"})
    assert order["ok"] and order["order"] == "ORD-1042" and order["ordered_qty"] == 40 and order["invoice_amount"] == "₹20,000"
    inv = await execute(ctx, "get_invoice_details", {"order": "ORD-1042"})
    assert inv["ok"] and inv["invoice"] == "INV-1042" and inv["amount"] == "₹20,000"

    # 3–12. the corrected numbers go into ONE draft; nothing moves money yet
    draft = await execute(ctx, "close_delivery", {**DRAFT, "driver_confirmed": False})
    assert draft["ok"] and draft["saved"] is False and draft["status"] == "pending_confirmation"
    assert draft["delivered"] == 38 and draft["damaged"] == 2           # 3, 4, 5
    assert draft["amount_due"] == "₹19,000" and draft["upi"] == "₹7,000"  # 8: from invoice values, not guessed
    assert "38 of 40 cartons accepted in good condition" in draft["read_back"]
    assert "2 damaged – not billed" in draft["read_back"]
    st = draft["settlement"]
    assert st["delivery"] == "not_completed" and st["claim"] == "to_be_created" and st["payment"] == "not_started"
    assert "38 accepted cartons × ₹500 = ₹19,000" in st["basis"] and "balance ₹7,000" in st["basis"]
    assert await _count(session, LedgerEntry) == 0 and await _count(session, Payment) == 0 and await _count(session, DamageClaim) == 0
    did = draft["delivery_id"]
    steps = await _steps(session, did)
    for s in ("identify_driver", "retrieve_order", "retrieve_invoice", "capture_quantities", "validate_quantities",
              "compute_balance", "policy_check"):
        assert steps[s] == "done", s
    assert steps["approval"] == "skipped"                              # 12: no short payment, damage below ₹5,000

    # 13. driver says "haan" → execute eligible operations, all in one transaction
    saved = await execute(ctx, "close_delivery", {**DRAFT, "order": "ORD-1042", "driver_confirmed": True})
    assert saved["ok"] and saved["saved"] is True and saved["status"] == "committed"
    assert "UPI link for ₹7,000 sent – payment pending, NOT yet received" in saved["final_summary"]   # 16
    assert "not yet reconciled" in saved["final_summary"]

    # ---- database records
    d = (await session.execute(select(Delivery).where(Delivery.id == did))).unique().scalar_one()
    await session.refresh(d)
    assert (d.status, d.delivered_qty, d.damaged_qty, d.due_paise, d.cash_paise, d.upi_paise, d.short_paise) == (
        "committed", 38, 2, 19_000_00, 12_000_00, 7_000_00, 0)
    assert d.driver_confirmed_at is not None and d.pod_ref
    o = (await session.execute(select(Order).where(Order.code == "ORD-1042"))).unique().scalar_one()
    await session.refresh(o)
    assert o.status == "partially_delivered"            # damaged goods are never "delivered"
    assert o.invoice.status == "partially_settled"      # UPI still pending
    assert await _ledger(session, did) == [("cash_collected", 12_000_00), ("upi_requested", 7_000_00)]   # 7: cash recorded
    pays = {p.method: p for p in (await session.execute(select(Payment).where(Payment.delivery_id == d.id))).scalars()}
    assert pays["cash"].status == "received" and pays["cash"].amount_paise == 12_000_00
    assert pays["upi"].status == "link_sent" and pays["upi"].amount_paise == 7_000_00 and pays["upi"].paid_at is None   # 9
    claim = (await session.execute(select(DamageClaim).where(DamageClaim.delivery_id == d.id))).scalar_one()
    assert (claim.damaged_qty, claim.amount_paise, claim.status) == (2, 1_000_00, "submitted")                         # 10
    assert (await session.execute(select(SandboxClaim))).scalar_one().status == "open"

    out = await deliveries.get(session, d.id)
    assert out.settlement.delivery == "completed" and out.settlement.claim == "submitted"
    assert out.settlement.payment.status == "pending_upi" and out.settlement.payment.upi_pending_paise == 7_000_00
    assert out.settlement.reconciled is False                                                    # rule: not while pending
    steps = await _steps(session, did)
    assert all(steps[s] == "done" for s in ("driver_confirmation", "record_cash", "upi_link", "damage_claim", "execute", "final_summary"))
    assert steps["payment_settlement"] == "waiting"
    rec = next(r for r in await routes.reconciliation(session, today_ist()) if r.driver_id == ravi.id)
    assert rec.upi_pending_paise == 7_000_00 and rec.cash_paise == 12_000_00

    # audit: every state change recorded, chain intact
    actions = [a for (a,) in (await session.execute(select(AuditLog.action).where(AuditLog.entity_id == str(d.id))))]
    for a in ("delivery.proposed", "delivery.committed", "ledger.cash_collected", "ledger.upi_requested", "upi.link_created",
              "workflow.compute_balance", "workflow.record_cash", "workflow.upi_link", "workflow.execute"):
        assert a in actions, a
    assert (await verify_chain(session))[0]

    # never close twice: repeating the yes, or a fresh attempt, changes nothing
    again = await execute(ctx, "close_delivery", {**DRAFT, "order": "ORD-1042", "driver_confirmed": True})
    assert again["ok"] and again.get("already_saved") is True
    fresh = await execute(ctx, "close_delivery", {**DRAFT, "driver_confirmed": False})
    assert not fresh["ok"] and fresh["code"] == "ORDER_ALREADY_CLOSED"
    assert await _ledger(session, did) == [("cash_collected", 12_000_00), ("upi_requested", 7_000_00)]
    assert await _count(session, Delivery) == 1

    # the customer pays the link → only now is the money settled and the delivery reconciled
    await payments.simulate_upi_payment(session, pays["upi"].provider_ref)
    out = await deliveries.get(session, d.id)
    assert out.settlement.payment.status == "settled" and out.settlement.reconciled is True
    assert (await _steps(session, did))["payment_settlement"] == "done"
    assert "fully reconciled" in out.final_summary


# =================================================================== suspend → approve → resume (no repeats)
async def test_short_payment_suspends_then_resumes_after_approval_without_repeating(session, ravi):
    """Same sentence but 'baaki baad mein dega' (balance later) → short payment needs a dispatcher."""
    ctx = await _ctx(session, ravi)
    short = {**DRAFT, "upi_for_balance": False}
    draft = await execute(ctx, "close_delivery", {**short, "driver_confirmed": False})
    assert draft["status"] == "pending_approval" and draft["short"] == "₹7,000"
    assert "read the summary back" in draft["next"].lower()
    did = draft["delivery_id"]
    s = await session.get(AgentSession, ctx.session_id)
    await session.refresh(s)
    assert s.status == "suspended"                                           # 14
    assert (await _steps(session, did))["approval"] == "waiting"

    # driver confirms while we wait → remembered, nothing executed yet
    waiting = await execute(ctx, "close_delivery", {**short, "order": "ORD-1042", "driver_confirmed": True})
    assert waiting["ok"] and waiting["saved"] is False and waiting["waiting_for_dispatcher"] is True
    assert await _count(session, LedgerEntry) == 0 and await _count(session, DamageClaim) == 0
    assert (await _steps(session, did))["driver_confirmation"] == "done"

    # dispatcher approves → the closure executes automatically, exactly once (15)
    ap = (await deliveries.get(session, uuid_of(did))).approvals[0]
    assert ap.kind == "short_payment"
    await approvals.decide(session, ap.id, DecisionIn(decision="approve", note="Regular customer"))
    out = await deliveries.get(session, uuid_of(did))
    assert out.status == "committed" and out.settlement.payment.status == "short" and out.settlement.reconciled is False
    assert await _ledger(session, uuid_of(did)) == [("cash_collected", 12_000_00), ("short_payment", 7_000_00)]
    sharma = (await session.execute(select(Customer).where(Customer.name == "Sharma Traders"))).scalar_one()
    await session.refresh(sharma)
    assert sharma.outstanding_paise == 4_500_00 + 7_000_00                    # approved credit, from real balances
    await session.refresh(s)
    assert s.status == "active"                                               # agent session resumed
    steps = await _steps(session, uuid_of(did))
    assert steps["approval"] == "done" and steps["execute"] == "done" and steps["payment_settlement"] == "done"

    # replaying the yes / the approval does not repeat anything
    again = await execute(ctx, "close_delivery", {**short, "order": "ORD-1042", "driver_confirmed": True})
    assert again.get("already_saved") is True
    await approvals.decide(session, ap.id, DecisionIn(decision="approve"))
    assert await _ledger(session, uuid_of(did)) == [("cash_collected", 12_000_00), ("short_payment", 7_000_00)]
    assert await _count(session, DamageClaim) == 1
    assert await _count(session, AuditLog, AuditLog.action == "delivery.driver_confirmed") == 1
    assert await _count(session, AuditLog, AuditLog.action == "delivery.committed") == 1
    status = await execute(ctx, "get_approval_status", {"order": "ORD-1042"})
    assert status["status"] == "committed" and status["final_summary"]


async def test_rejected_closure_executes_nothing(session, ravi):
    ctx = await _ctx(session, ravi)
    short = {**DRAFT, "upi_for_balance": False}
    draft = await execute(ctx, "close_delivery", {**short, "driver_confirmed": False})
    await execute(ctx, "close_delivery", {**short, "order": "ORD-1042", "driver_confirmed": True})
    ap = (await deliveries.get(session, uuid_of(draft["delivery_id"]))).approvals[0]
    await approvals.decide(session, ap.id, DecisionIn(decision="reject", note="Collect full amount"))
    out = await deliveries.get(session, uuid_of(draft["delivery_id"]))
    assert out.status == "rejected" and out.settlement.delivery == "not_completed"
    assert await _count(session, LedgerEntry) == 0 and await _count(session, Payment) == 0 and await _count(session, DamageClaim) == 0
    steps = await _steps(session, uuid_of(draft["delivery_id"]))
    assert steps["approval"] == "failed" and steps["execute"] == "skipped"


async def test_approval_before_the_drivers_yes_waits_for_the_yes(session, ravi):
    ctx = await _ctx(session, ravi)
    short = {**DRAFT, "upi_for_balance": False}
    draft = await execute(ctx, "close_delivery", {**short, "driver_confirmed": False})
    ap = (await deliveries.get(session, uuid_of(draft["delivery_id"]))).approvals[0]
    await approvals.decide(session, ap.id, DecisionIn(decision="approve"))
    assert (await deliveries.get(session, uuid_of(draft["delivery_id"]))).status == "pending_confirmation"   # not saved without the yes
    assert await _count(session, LedgerEntry) == 0
    saved = await execute(ctx, "close_delivery", {**short, "order": "ORD-1042", "driver_confirmed": True})
    assert saved["saved"] is True and saved["status"] == "committed"


async def test_a_correction_after_the_yes_needs_a_new_yes(session, ravi):
    ctx = await _ctx(session, ravi)
    short = {**DRAFT, "upi_for_balance": False}
    draft = await execute(ctx, "close_delivery", {**short, "driver_confirmed": False})
    await execute(ctx, "close_delivery", {**short, "order": "ORD-1042", "driver_confirmed": True})
    # "sorry, 11,000 cash" – the old yes no longer applies
    revised = await execute(ctx, "close_delivery", {**short, "cash_rupees": 11000, "driver_confirmed": False})
    assert revised["driver_confirmed"] is False and revised["status"] == "pending_approval"
    ap = next(a for a in (await deliveries.get(session, uuid_of(draft["delivery_id"]))).approvals if a.status == "pending")
    await approvals.decide(session, ap.id, DecisionIn(decision="approve"))
    assert (await deliveries.get(session, uuid_of(draft["delivery_id"]))).status == "pending_confirmation"
    assert await _count(session, LedgerEntry) == 0


async def test_undo_reverses_the_executed_steps(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**DRAFT, "driver_confirmed": False})
    saved = await execute(ctx, "close_delivery", {**DRAFT, "order": "ORD-1042", "driver_confirmed": True})
    undone = await execute(ctx, "undo_delivery_transaction", {"order": "ORD-1042", "confidence": 0.9})
    assert undone["status"] == "undone" and undone["settlement"]["delivery"] == "reversed"
    steps = await _steps(session, uuid_of(saved["delivery_id"]))
    assert steps["execute"] == "reversed" and steps["upi_link"] == "reversed" and steps["record_cash"] == "reversed"
    # after an undo the order may be closed again (the one-closure rule counts saved closures only)
    again = await execute(ctx, "close_delivery", {**DRAFT, "driver_confirmed": False})
    assert again["ok"] and again["status"] == "pending_confirmation"


def uuid_of(s: str):
    import uuid

    return uuid.UUID(s)


# =================================================================== UPI already paid at the shop (from the team's real-mic test)
AT_SHOP = {**DRAFT, "upi_paid_at_shop": True, "upi_reference": "4521"}


async def test_upi_paid_at_shop_is_reported_not_received_until_verified(session, ravi):
    """'12,000 cash liya, baaki UPI se mil chuka hai' – recorded as reported by the driver; counted only after verification."""
    ctx = await _ctx(session, ravi)
    draft = await execute(ctx, "close_delivery", {**AT_SHOP, "driver_confirmed": False})
    assert "₹7,000 collected by UPI at the shop (as you reported – matched with the bank later)" in draft["read_back"]
    saved = await execute(ctx, "close_delivery", {**AT_SHOP, "order": "ORD-1042", "driver_confirmed": True})
    assert saved["saved"] and "collected at the shop (reported by the driver" in saved["final_summary"] and "not a pending link" in saved["final_summary"]
    did = uuid_of(saved["delivery_id"])
    upi = (await session.execute(select(Payment).where(Payment.delivery_id == did, Payment.method == "upi"))).scalar_one()
    assert (upi.status, upi.provider, upi.provider_ref, upi.short_url) == ("reported", "driver_reported", "shop:4521", None)
    assert await _ledger(session, did) == [("cash_collected", 12_000_00), ("upi_reported", 7_000_00)]
    out = await deliveries.get(session, did)
    p = out.settlement.payment
    assert (p.status, p.upi_reported_paise, p.upi_received_paise, p.upi_pending_paise) == ("pending_verification", 7_000_00, 0, 7_000_00)
    assert out.settlement.reconciled is False
    steps = await _steps(session, did)
    assert steps["upi_link"] == "skipped" and steps["payment_settlement"] == "waiting"

    # dispatcher checks the bank statement → received
    from app.services.schemas import VerifyUpiIn
    await payments.verify_reported_upi(session, upi.id, VerifyUpiIn(decision="received", note="UTR 4521 in statement"))
    await payments.verify_reported_upi(session, upi.id, VerifyUpiIn(decision="received"))      # idempotent
    out = await deliveries.get(session, did)
    assert out.settlement.payment.status == "settled" and out.settlement.payment.upi_pending_paise == 0
    assert out.settlement.reconciled is True and "fully reconciled" in out.final_summary
    assert await _ledger(session, did) == [("cash_collected", 12_000_00), ("upi_received", 7_000_00), ("upi_reported", 7_000_00)]
    assert (await _steps(session, did))["payment_settlement"] == "done"


async def test_reported_upi_not_found_becomes_money_owed(session, ravi):
    from app.services.schemas import VerifyUpiIn
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**AT_SHOP, "driver_confirmed": False})
    saved = await execute(ctx, "close_delivery", {**AT_SHOP, "order": "ORD-1042", "driver_confirmed": True})
    did = uuid_of(saved["delivery_id"])
    upi = (await session.execute(select(Payment).where(Payment.delivery_id == did, Payment.method == "upi"))).scalar_one()
    await payments.verify_reported_upi(session, upi.id, VerifyUpiIn(decision="not_received", note="not in statement"))
    out = await deliveries.get(session, did)
    assert out.settlement.reconciled is False
    sharma = (await session.execute(select(Customer).where(Customer.name == "Sharma Traders"))).scalar_one()
    await session.refresh(sharma)
    assert sharma.outstanding_paise == 4_500_00 + 7_000_00
    assert (await _steps(session, did))["payment_settlement"] == "failed"


async def test_undo_of_reported_upi_and_switching_mode_needs_a_new_yes(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**AT_SHOP, "driver_confirmed": False})
    saved = await execute(ctx, "close_delivery", {**AT_SHOP, "order": "ORD-1042", "driver_confirmed": True})
    undone = await execute(ctx, "undo_delivery_transaction", {"order": "ORD-1042", "confidence": 0.9})
    assert undone["status"] == "undone"
    upi = (await session.execute(select(Payment).where(Payment.delivery_id == uuid_of(saved["delivery_id"]),
                                                       Payment.method == "upi"))).scalar_one()
    await session.refresh(upi)
    assert upi.status == "reversed"
    # a link draft, then "nahi, UPI se mil gaya" → confirming with the old mode is refused
    await execute(ctx, "close_delivery", {**DRAFT, "driver_confirmed": False})
    wrong = await execute(ctx, "close_delivery", {**AT_SHOP, "order": "ORD-1042", "driver_confirmed": True})
    assert not wrong["ok"] and wrong["code"] == "NUMBERS_CHANGED"
