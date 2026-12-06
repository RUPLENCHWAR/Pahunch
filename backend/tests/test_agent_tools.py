"""Phase 3 – the agent tool layer. These run without Gemini: they prove the safety rules hold
no matter what the model sends."""

import pytest
from sqlalchemy import select

from app.agent import tools
from app.agent.tools import ToolContext, execute, gemini_tools
from app.data.models import AgentAction, AgentSession, Delivery, Driver
from app.services import agent_sessions
from app.services.schemas import SessionIn

pytestmark = pytest.mark.asyncio


async def _ctx(session, ravi) -> ToolContext:
    s = await agent_sessions.start(session, SessionIn(driver_id=ravi.id, language="hinglish", channel="app"))
    return ToolContext(driver_id=ravi.id, session_id=s.id, language="hinglish")


SHARMA_HERO = dict(order="Sharma ji", delivered_qty=38, damaged_qty=2, returned_qty=0, cash_rupees=15000,
                   upi_for_balance=True, confidence=0.93)
CLEAN = dict(order="ORD-1041", delivered_qty=20, damaged_qty=0, cash_rupees=10000, confidence=0.95)


async def test_declarations_cover_all_eleven_tools():
    decls = gemini_tools()[0].function_declarations
    names = {d.name for d in decls}
    assert names == {"get_order_details", "get_invoice_details", "validate_delivery", "close_delivery", "log_cash_collection",
                     "generate_upi_link", "create_damage_claim", "request_dispatcher_approval", "get_approval_status",
                     "get_company_policy", "undo_delivery_transaction"}
    by = {d.name: d for d in decls}
    # numbers are required – the model cannot leave them out and let a default stand in
    required = set(by["close_delivery"].parameters_json_schema["required"])
    assert {"delivered_qty", "damaged_qty", "cash_rupees", "confidence", "driver_confirmed", "order"} <= required
    assert str(by["close_delivery"].behavior).endswith("BLOCKING") and "NON" not in str(by["close_delivery"].behavior)
    assert "NON_BLOCKING" in str(by["get_order_details"].behavior)


async def test_order_lookup_by_spoken_name(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "get_order_details", {"order": "Sharma ji"})
    assert r["ok"] and r["order"] == "ORD-1042" and r["ordered_qty"] == 40 and r["invoice_amount"] == "₹20,000"


async def test_order_outside_route_is_refused(session, ravi):
    other = (await session.execute(select(Driver).where(Driver.code == "D-102"))).scalar_one()
    s = await agent_sessions.start(session, SessionIn(driver_id=other.id, language="hi-IN", channel="app"))
    ctx = ToolContext(driver_id=other.id, session_id=s.id, language="hi-IN")
    r = await execute(ctx, "get_order_details", {"order": "ORD-1042"})
    assert not r["ok"] and r["code"] == "ORDER_NOT_FOUND"


async def test_missing_numbers_are_not_guessed(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "close_delivery", {"order": "Sharma ji", "delivered_qty": 38, "driver_confirmed": False})
    assert not r["ok"] and r["code"] == "INVALID_ARGUMENTS"
    missing = {e["field"] for e in r["errors"]}
    assert {"damaged_qty", "cash_rupees", "confidence"} <= missing
    assert (await session.execute(select(Delivery))).first() is None   # nothing was written


async def test_correction_last_value_wins_and_read_back(session, ravi):
    """'40 cartons… nahi nahi, 38' – the model first drafts 40, then corrects to 38: one draft, 38 wins."""
    ctx = await _ctx(session, ravi)
    first = await execute(ctx, "close_delivery", {**SHARMA_HERO, "delivered_qty": 40, "damaged_qty": 0, "driver_confirmed": False})
    assert first["ok"] and first["saved"] is False
    second = await execute(ctx, "close_delivery", {**SHARMA_HERO, "driver_confirmed": False})
    assert second["ok"] and second["delivered"] == 38 and second["damaged"] == 2
    assert second["delivery_id"] == first["delivery_id"]          # revised, not duplicated
    assert second["upi"] == "₹4,000" and second["status"] == "pending_confirmation"
    assert "38" in second["read_back"]
    rows = (await session.execute(select(Delivery))).unique().scalars().all()
    assert len(rows) == 1


async def test_low_confidence_blocks_saving(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": False})
    r = await execute(ctx, "close_delivery", {**CLEAN, "confidence": 0.55, "driver_confirmed": True})
    assert not r["ok"] and r["code"] == "LOW_CONFIDENCE"
    d = (await session.execute(select(Delivery))).unique().scalar_one()
    await session.refresh(d)
    assert d.status != "committed"


async def test_confirm_with_different_numbers_is_refused(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": False})
    r = await execute(ctx, "close_delivery", {**CLEAN, "cash_rupees": 9000, "driver_confirmed": True})
    assert not r["ok"] and r["code"] == "NUMBERS_CHANGED"


async def test_confirm_without_draft_is_refused(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": True})
    assert not r["ok"] and r["code"] == "NO_DRAFT"


async def test_full_clean_close_then_undo(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": False})
    saved = await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": True})
    assert saved["ok"] and saved["saved"] and saved["status"] == "committed" and saved["undo_until"]
    undone = await execute(ctx, "undo_delivery_transaction", {"order": "ORD-1041", "confidence": 0.9})
    assert undone["ok"] and undone["status"] == "undone"


async def test_hero_flow_goes_to_dispatcher_and_status_is_checkable(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "close_delivery", {**SHARMA_HERO, "damaged_qty": 12, "delivered_qty": 28, "cash_rupees": 10000,
                                                "driver_confirmed": False})
    assert r["ok"] and r["status"] == "pending_approval", r["needs"]     # damage above ₹5,000 → dispatcher
    st = await execute(ctx, "get_approval_status", {"order": "ORD-1042"})
    assert st["ok"] and st["status"] == "pending_approval" and "dispatcher" in st["next"].lower()


async def test_damage_tool_changes_only_damage(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**SHARMA_HERO, "driver_confirmed": False})
    r = await execute(ctx, "create_damage_claim", {"order": "ORD-1042", "damaged_qty": 3, "confidence": 0.9})
    assert r["ok"] and r["damaged"] == 3 and r["delivered"] == 38      # delivered untouched
    assert r["status"] == "needs_clarification"                       # 38 + 3 ≠ 40 → ask the driver


async def test_upi_tool_needs_an_amount_or_balance(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**SHARMA_HERO, "driver_confirmed": False})
    r = await execute(ctx, "generate_upi_link", {"order": "ORD-1042", "confidence": 0.9})
    assert not r["ok"] and r["code"] == "UPI_AMOUNT_MISSING"


async def test_manual_dispatcher_request(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "close_delivery", {**CLEAN, "driver_confirmed": False})
    r = await execute(ctx, "request_dispatcher_approval",
                      {"order": "ORD-1041", "reason": "Audio unclear after asking twice", "kind": "low_confidence", "confidence": 0.5})
    assert r["ok"] and r["status"] == "pending_approval"
    s = await session.get(AgentSession, ctx.session_id)
    await session.refresh(s)
    assert s.status == "suspended"


async def test_policy_answer_has_source(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "get_company_policy", {"question": "cheque le sakte hain?"})
    assert r["ok"] and r["found"] and "4.1" in r["answers"][0]["source"]


async def test_every_call_is_logged(session, ravi):
    ctx = await _ctx(session, ravi)
    await execute(ctx, "get_order_details", {"order": "Sharma ji"})
    await execute(ctx, "close_delivery", {"order": "Sharma ji"})
    acts = (await session.execute(select(AgentAction).where(AgentAction.session_id == ctx.session_id,
                                                            AgentAction.action.like("tool:%")))).scalars().all()
    assert [a.action for a in acts] == ["tool:get_order_details", "tool:close_delivery"]
    assert {a.status for a in acts} == {"ok", "error"}
    assert len(ctx.calls) == 2


async def test_unknown_tool(session, ravi):
    ctx = await _ctx(session, ravi)
    r = await execute(ctx, "transfer_money", {})
    assert not r["ok"] and r["code"] == "UNKNOWN_TOOL"


async def test_min_confidence_constant():
    assert tools.MIN_CONFIDENCE == 0.7


async def test_adk_agent_reuses_the_same_tools(session, ravi):
    from app.agent.adk_agent import PahunchTool, build_agent
    from app.agent.prompts import RouteStop

    agent = build_agent(driver_id=ravi.id, driver_name=ravi.name, language="gu-IN",
                        stops=[RouteStop("ORD-1042", "Sharma Traders", "planned")])
    assert len(agent.tools) == 11 and all(isinstance(t, PahunchTool) for t in agent.tools)
    close = next(t for t in agent.tools if t.name == "close_delivery")
    assert close._get_declaration().parameters_json_schema["required"]
    assert "Gujarati" in agent.instruction
    r = await close.run_async(args={"order": "Sharma ji"}, tool_context=None)
    assert r["code"] == "INVALID_ARGUMENTS"          # same validation as the live path


async def test_prompt_lists_only_the_five_languages():
    from app.agent.prompts import LANGUAGES, system_instruction

    assert set(LANGUAGES) == {"hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN"}
    text = system_instruction(driver_name="Ravi", language="hinglish", stops=[])
    assert "Hinglish, Hindi, English, Marathi, Gujarati" in text and "Tamil" not in text and "Kannada" not in text
