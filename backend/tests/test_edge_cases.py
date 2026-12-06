"""Edge cases a real driver can produce. Sharma Traders ORD-1042: 40 × ₹500 = ₹20,000."""

import uuid

import pytest
from pydantic import ValidationError

from app.agent.tools import ToolContext, execute
from app.core.errors import AppError
from app.services import agent_sessions, deliveries
from app.services.schemas import ProposeDeliveryIn, SessionIn

pytestmark = pytest.mark.asyncio


async def _p(session, ravi, orders, **kw):
    return await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, **kw),
                                    idempotency_key=f"e-{uuid.uuid4()}")


async def _ctx(session, ravi) -> ToolContext:
    s = await agent_sessions.start(session, SessionIn(driver_id=ravi.id, language="hinglish", channel="app"))
    return ToolContext(driver_id=ravi.id, session_id=s.id, language="hinglish")


async def test_everything_damaged_nothing_is_billed(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=0, damaged_qty=40, cash_paise=0)
    assert d.due_paise == 0 and d.short_paise == 0 and d.damage_value_paise == 20_000_00
    assert d.status == "pending_approval"                                  # ₹20,000 damage > ₹5,000
    assert d.confirmation.upi_kind == "none"


async def test_everything_returned_no_money_no_claim(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=0, returned_qty=40, cash_paise=0)
    assert d.status == "pending_confirmation" and d.due_paise == 0
    c = await deliveries.confirm(session, d.id)
    assert c.status == "committed" and c.claim is None and c.upi_link is None


async def test_full_amount_by_upi_link_only(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=40, cash_paise=0, upi_for_balance=True)
    assert d.upi_paise == 20_000_00 and d.status == "pending_confirmation"
    c = await deliveries.confirm(session, d.id)
    assert c.settlement.payment.status == "pending_upi" and c.settlement.reconciled is False


async def test_overpayment_is_questioned_not_saved(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=40, cash_paise=25_000_00)
    assert d.status == "needs_clarification" and any(i.kind == "overpayment" for i in d.issues)


async def test_more_than_ordered_is_questioned(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=42, cash_paise=20_000_00)
    assert d.status == "needs_clarification" and any(i.kind == "qty_mismatch" for i in d.issues)


async def test_negative_numbers_are_rejected_at_the_door(ravi, orders):
    with pytest.raises(ValidationError):
        ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, delivered_qty=-1, cash_paise=0)
    with pytest.raises(ValidationError):
        ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, delivered_qty=40, cash_paise=-100)


async def test_cash_exactly_due_is_settled_without_upi(session, ravi, orders):
    c = await deliveries.confirm(session, (await _p(session, ravi, orders, delivered_qty=40, cash_paise=20_000_00)).id)
    assert c.settlement.payment.status == "settled" and c.settlement.reconciled is True


async def test_unknown_shop_is_refused_politely(session, ravi):
    out = await execute(await _ctx(session, ravi), "get_order_details", {"order": "Raju Bakery"})
    assert out["ok"] is False and out["code"] in ("ORDER_NOT_FOUND", "ORDER_NOT_ON_ROUTE")


async def test_shop_name_in_devanagari_resolves(session, ravi):
    out = await execute(await _ctx(session, ravi), "get_order_details", {"order": "शर्मा ट्रेडर्स"})
    assert out["ok"] and out["order"] == "ORD-1042"


async def test_missing_arguments_make_the_agent_ask_not_guess(session, ravi):
    out = await execute(await _ctx(session, ravi), "close_delivery", {"order": "Sharma Traders", "driver_confirmed": False})
    assert out["ok"] is False and out["code"] == "INVALID_ARGUMENTS" and "ask the driver" in out["message"]


async def test_saying_yes_with_different_numbers_is_refused(session, ravi):
    ctx = await _ctx(session, ravi)
    draft = dict(order="Sharma Traders", delivered_qty=38, damaged_qty=2, cash_rupees=12000, upi_for_balance=True, confidence=0.9)
    await execute(ctx, "close_delivery", {**draft, "driver_confirmed": False})
    out = await execute(ctx, "close_delivery", {**draft, "cash_rupees": 13000, "driver_confirmed": True})
    assert out["ok"] is False and out["code"] == "NUMBERS_CHANGED"


async def test_low_confidence_yes_is_refused(session, ravi):
    ctx = await _ctx(session, ravi)
    draft = dict(order="Sharma Traders", delivered_qty=40, damaged_qty=0, cash_rupees=20000, confidence=0.9)
    await execute(ctx, "close_delivery", {**draft, "driver_confirmed": False})
    out = await execute(ctx, "close_delivery", {**draft, "confidence": 0.4, "driver_confirmed": True})
    assert out["ok"] is False and out["code"] == "LOW_CONFIDENCE"


async def test_cancelled_closure_can_be_redone(session, ravi, orders):
    d = await _p(session, ravi, orders, delivered_qty=40, cash_paise=20_000_00)
    await deliveries.cancel(session, d.id)
    again = await _p(session, ravi, orders, delivered_qty=38, damaged_qty=2, cash_paise=19_000_00)
    assert again.status == "pending_confirmation"


async def test_someone_elses_order_is_refused(session, ravi, orders):
    other = next(o for code, o in orders.items() if o.driver_id != ravi.id)
    with pytest.raises(AppError) as e:
        await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=other.id, delivered_qty=1, cash_paise=0),
                                 idempotency_key="x-1")
    assert e.value.code == "ORDER_NOT_ASSIGNED_TO_DRIVER"
