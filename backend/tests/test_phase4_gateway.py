"""Phase 4 over the realtime gateway: microphone/WebSocket → (scripted) Gemini → tools → database, then a
dispatcher approves over REST while the voice session is open and the gateway resumes the agent."""

import asyncio
import json
import struct
import uuid

import pytest
from sqlalchemy import func, select

from app.agent.live import FakeLiveConnector, LiveEvent, ToolCall
from app.data.db import dispose_engine, get_sessionmaker
from app.data.models import Delivery, Driver, LedgerEntry, Payment
from app.data.seed import reset_demo_data

UTTERANCE = "Sharma Traders ka order deliver ho gaya, 40 cartons… nahi nahi, 38, do damage the. ₹12,000 cash liya, baaki UPI pe bhejo."
ARGS = {"order": "Sharma Traders", "delivered_qty": 38, "damaged_qty": 2, "returned_qty": 0, "cash_rupees": 12000,
        "upi_for_balance": True, "confidence": 0.92}


def _run(coro):
    async def wrapper():
        await dispose_engine()
        try:
            return await coro()
        finally:
            await dispose_engine()
    return asyncio.run(wrapper())


@pytest.fixture
def ravi_id():
    async def load():
        async with get_sessionmaker()() as s:
            await reset_demo_data(s)
            return str((await s.execute(select(Driver).where(Driver.code == "D-101"))).scalar_one().id)
    return _run(load)


def brain(short: bool):
    args = {**ARGS, "upi_for_balance": not short}

    def think(link, said: str):
        if said.startswith("[SYSTEM UPDATE"):
            link.system_updates = getattr(link, "system_updates", []) + [said]
            return [LiveEvent("output_text", text="Dispatcher ne approve kar diya, delivery save ho gayi."),
                    LiveEvent("audio", audio=b"\x00\x00" * 240), LiveEvent("turn_complete")]
        if "Sharma" in said:
            return [LiveEvent("input_text", text=said), LiveEvent("tool_calls", calls=[
                ToolCall("c1", "get_order_details", {"order": "Sharma Traders"}),
                ToolCall("c2", "close_delivery", {**args, "driver_confirmed": False})])]
        if said.startswith("haan"):
            return [LiveEvent("input_text", text=said), LiveEvent("tool_calls", calls=[
                ToolCall("c3", "close_delivery", {**args, "order": "ORD-1042", "driver_confirmed": True})])]
        return [LiveEvent("turn_complete")]
    return think


def _until(ws, pred, limit=80):
    seen = []
    for _ in range(limit):
        m = ws.receive()
        if m.get("bytes") is not None:
            continue
        seen.append(json.loads(m["text"]))
        if pred(seen[-1]):
            return seen
    raise AssertionError([x["type"] for x in seen])


def _db(fn):
    async def go():
        async with get_sessionmaker()() as s:
            return await fn(s)
    return _run(go)


def test_mic_to_database_happy_path(client, ravi_id):
    client.app.state.live_connector = FakeLiveConnector(brain(short=False))
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id, "language": "hinglish"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(struct.pack("<320h", *([2500, -2500] * 160)))          # real-shaped mic audio is forwarded
        ws.send_json({"type": "text", "text": UTTERANCE})
        msgs = _until(ws, lambda m: m["type"] == "delivery" and m["delivery"].get("status") == "pending_confirmation")
        draft = msgs[-1]["delivery"]
        assert draft["upi"] == "₹7,000" and draft["settlement"]["payment"] == "not_started"
        ws.send_json({"type": "text", "text": "haan, sahi hai"})
        msgs = _until(ws, lambda m: m["type"] == "delivery" and m["delivery"].get("status") == "committed")
        assert "payment pending" in msgs[-1]["delivery"]["final_summary"]
        ws.send_json({"type": "stop"})

    async def check(s):
        d = (await s.execute(select(Delivery))).unique().scalar_one()
        upi = (await s.execute(select(Payment).where(Payment.method == "upi"))).scalar_one()
        n = (await s.execute(select(func.count()).select_from(LedgerEntry))).scalar_one()
        return d.status, d.delivered_qty, d.damaged_qty, upi.status, n
    assert _db(check) == ("committed", 38, 2, "link_sent", 2)


def test_dispatcher_approval_resumes_the_live_session(client, ravi_id):
    fake = FakeLiveConnector(brain(short=True))
    client.app.state.live_connector = fake
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ws.receive_json()
        ws.send_json({"type": "text", "text": UTTERANCE.replace("baaki UPI pe bhejo", "baaki baad mein")})
        msgs = _until(ws, lambda m: m["type"] == "delivery" and m["delivery"].get("status") == "pending_approval")
        did = msgs[-1]["delivery"]["delivery_id"]
        ws.send_json({"type": "text", "text": "haan"})
        msgs = _until(ws, lambda m: m["type"] == "tool_result" and m["name"] == "close_delivery")
        assert msgs[-1]["result"]["waiting_for_dispatcher"] is True

        # dispatcher approves from the console (REST) while the driver's voice session is still open
        approval = client.get(f"/api/v1/deliveries/{did}").json()["approvals"][0]
        r = client.post(f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "approve", "note": "ok"},
                        headers={"Idempotency-Key": str(uuid.uuid4())})
        assert r.status_code == 200
        msgs = _until(ws, lambda m: m["type"] == "workflow_update")
        assert msgs[-1]["status"] == "committed"
        _until(ws, lambda m: m["type"] == "turn_complete")                   # the agent spoke the summary
        ws.send_json({"type": "stop"})

    updates = getattr(fake.links[0], "system_updates", [])
    assert len(updates) == 1 and "executed" in updates[0] and "short" in updates[0]
    assert client.get(f"/api/v1/deliveries/{did}").json()["status"] == "committed"
