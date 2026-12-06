"""Phase 3 – the realtime gateway, driven by a scripted fake Live connection (no Google needed).

Proves: start handshake, audio forwarding, transcripts, the tool loop (Gemini asks → server runs the tool →
response goes back with the right id), correction handling, interruption relay, reconnect with the resumption
handle, latency reporting and agent-session logging. Real-microphone behaviour is tested separately against
the real Gemini Live API (see docs/TEST_PLAN.md)."""

import asyncio
import json
import struct
import uuid

import pytest
from sqlalchemy import select

from app.agent.gateway import build_config, rms
from app.agent.live import FakeLiveConnector, LiveEvent, ToolCall
from app.config import get_settings
from app.data.db import dispose_engine, get_sessionmaker
from app.data.models import AgentAction, AgentSession, Delivery, Driver
from app.data.seed import reset_demo_data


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


HERO = {"order": "Sharma ji", "delivered_qty": 38, "damaged_qty": 2, "returned_qty": 0, "cash_rupees": 15000,
        "upi_for_balance": True, "confidence": 0.92}


def hero_brain(link, said: str):
    """Pretends to be Gemini for the Sharma hero script, including a self-correction."""
    t = said.lower()
    if "40" in t and "38" in t:            # "40 cartons… nahi nahi, 38" → the model must use 38
        return [LiveEvent("input_text", text=said),
                LiveEvent("tool_calls", calls=[ToolCall("c1", "close_delivery", {**HERO, "driver_confirmed": False})])]
    if t.startswith("haan"):
        return [LiveEvent("input_text", text=said),
                LiveEvent("tool_calls", calls=[ToolCall("c2", "close_delivery", {**HERO, "driver_confirmed": True})])]
    if "interrupt" in t:
        return [LiveEvent("audio", audio=b"\x01\x00" * 100), LiveEvent("interrupted")]
    if "guess" in t:                       # a sloppy model call with low confidence must be refused
        return [LiveEvent("tool_calls", calls=[ToolCall("c3", "close_delivery", {**HERO, "confidence": 0.4, "driver_confirmed": True})])]
    return [LiveEvent("input_text", text=said), LiveEvent("output_text", text="Kaunsa order?"),
            LiveEvent("audio", audio=b"\x00\x00" * 240), LiveEvent("turn_complete")]


def _collect(ws, until, limit=60):
    seen = []
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("bytes") is not None:
            seen.append({"type": "audio", "n": len(msg["bytes"])})
        else:
            seen.append(json.loads(msg["text"]))
        if until(seen[-1]):
            return seen
    raise AssertionError(f"did not see expected message; got {[m['type'] for m in seen]}")


def _session_actions(session_id):
    async def load():
        async with get_sessionmaker()() as s:
            acts = (await s.execute(select(AgentAction).where(AgentAction.session_id == uuid.UUID(session_id))
                                    .order_by(AgentAction.created_at))).scalars().all()
            sess = await s.get(AgentSession, uuid.UUID(session_id))
            ds = (await s.execute(select(Delivery))).unique().scalars().all()
            return [a.action for a in acts], sess.status, [(d.status, d.delivered_qty, d.damaged_qty) for d in ds]
    return _run(load)


def test_config_follows_the_docs():
    cfg = build_config(get_settings(), instruction="x", language="mr-IN", vocab=["Sharma ji"], handle="h1")
    assert cfg.response_modalities == ["AUDIO"] or str(cfg.response_modalities[0]).endswith("AUDIO")
    assert cfg.speech_config.language_code == "mr-IN"
    assert cfg.session_resumption.handle == "h1"
    assert cfg.context_window_compression.sliding_window is not None
    assert cfg.input_audio_transcription.custom_vocabulary == ["Sharma ji"]
    assert len(cfg.tools[0].function_declarations) == 11
    hinglish = build_config(get_settings(), instruction="x", language="hinglish", vocab=[], handle=None)
    assert hinglish.speech_config.language_code == "hi-IN"


def test_rms():
    loud = struct.pack("<4h", 3000, -3000, 3000, -3000)
    assert rms(loud) == pytest.approx(3000)
    assert rms(b"\x00\x00" * 10) == 0


def test_bad_start_is_rejected(client):
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "hello"})
        msg = ws.receive_json()
        assert msg["type"] == "error" and msg["code"] == "BAD_START"


def test_hero_flow_with_correction_over_the_gateway(client, ravi_id):
    fake = FakeLiveConnector(hero_brain)
    client.app.state.live_connector = fake
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id, "language": "hinglish"})
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["input_rate"] == 16000 and ready["output_rate"] == 24000

        # mic audio is forwarded untouched
        ws.send_bytes(struct.pack("<320h", *([2000, -2000] * 160)))

        ws.send_json({"type": "text", "text": "Sharma ji, 40 cartons… nahi nahi, 38 cartons, 2 damaged, 15000 cash, baaki UPI"})
        msgs = _collect(ws, lambda m: m["type"] == "turn_complete")
        types_ = [m["type"] for m in msgs]
        assert "tool_call" in types_ and "tool_result" in types_ and "delivery" in types_ and "latency" in types_
        draft = next(m for m in msgs if m["type"] == "delivery")["delivery"]
        assert draft["delivered"] == 38 and draft["damaged"] == 2 and draft["status"] == "pending_confirmation"
        assert draft["upi"] == "₹4,000"
        # the tool response went back to "Gemini" with the same call id
        assert fake.links[0].tool_responses[0].id == "c1" and fake.links[0].tool_responses[0].response["ok"]

        ws.send_json({"type": "text", "text": "haan sahi hai"})
        msgs = _collect(ws, lambda m: m["type"] == "turn_complete")
        saved = next(m for m in msgs if m["type"] == "delivery")["delivery"]
        assert saved["status"] == "committed" and saved["undo_until"]

        ws.send_json({"type": "stop"})
        closed = _collect(ws, lambda m: m["type"] == "closed")[-1]
        assert closed["turns"] >= 2

    assert fake.links[0].audio_bytes == 640
    actions, status, deliveries = _session_actions(ready["session_id"])
    assert "live.connected" in actions and "tool:close_delivery" in actions and "live.latency" in actions
    assert status == "ended"
    assert deliveries == [("committed", 38, 2)]


def test_low_confidence_call_from_model_is_refused(client, ravi_id):
    client.app.state.live_connector = FakeLiveConnector(hero_brain)
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ws.receive_json()
        ws.send_json({"type": "text", "text": "just guess it"})
        res = next(m for m in _collect(ws, lambda m: m["type"] == "tool_result") if m["type"] == "tool_result")
        assert res["ok"] is False and res["result"]["code"] in ("LOW_CONFIDENCE", "NO_DRAFT")
        ws.send_json({"type": "stop"})


def test_interruption_is_relayed(client, ravi_id):
    client.app.state.live_connector = FakeLiveConnector(hero_brain)
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ws.receive_json()
        ws.send_json({"type": "text", "text": "interrupt me"})
        msgs = _collect(ws, lambda m: m["type"] == "interrupted")
        assert msgs[-1]["type"] == "interrupted"
        ws.send_json({"type": "stop"})


def test_reconnects_with_resumption_handle(client, ravi_id):
    # first connection drops after 3 events (setup, resumption handle, one reply event)
    fake = FakeLiveConnector(hero_brain, drop_first_connection_after=3)
    client.app.state.live_connector = fake
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hello"})
        msgs = _collect(ws, lambda m: m["type"] == "resumed")
        assert any(m["type"] == "reconnecting" for m in msgs)
        ws.send_json({"type": "stop"})
    assert len(fake.links) == 2
    assert fake.configs[1].session_resumption.handle == "handle-1"


def test_driver_must_exist(client):
    client.app.state.live_connector = FakeLiveConnector(hero_brain)
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": str(uuid.uuid4())})
        assert ws.receive_json()["code"] == "DRIVER_NOT_FOUND"


def test_permanent_errors_are_not_retried(client, ravi_id):
    import contextlib

    class Refusing:
        attempts = 0

        @contextlib.asynccontextmanager
        async def connect(self, config):
            Refusing.attempts += 1
            raise RuntimeError("1007 None. Current project is not allowlisted to customize the thinking level for this model.")
            yield  # pragma: no cover

    client.app.state.live_connector = Refusing()
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        msgs = _collect(ws, lambda m: m["type"] == "closed")
        err = next(m for m in msgs if m["type"] == "error")
        assert err["code"] == "LIVE_CONFIG" and "thinking level" in err["message"]
        assert msgs[-1]["reason"] == "config_error"
    assert Refusing.attempts == 1


def test_turn_transcripts_are_saved(client, ravi_id):
    client.app.state.live_connector = FakeLiveConnector(hero_brain)
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ready = ws.receive_json()
        ws.send_json({"type": "text", "text": "namaskar"})
        _collect(ws, lambda m: m["type"] == "turn_complete")
        ws.send_json({"type": "stop"})
        _collect(ws, lambda m: m["type"] == "closed")
    actions, _, _ = _session_actions(ready["session_id"])
    assert "live.turn" in actions


def test_loud_frames_during_reply_do_not_restart_latency_clock(client, ravi_id):
    def slow_brain(link, said):
        return [LiveEvent("audio", audio=b"\\x00\\x00" * 240)]   # reply starts, no turn_complete yet

    client.app.state.live_connector = FakeLiveConnector(slow_brain)
    loud = struct.pack("<320h", *([3000, -3000] * 160))
    with client.websocket_connect("/ws/driver") as ws:
        ws.send_json({"type": "start", "driver_id": ravi_id})
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hello"})
        msgs = _collect(ws, lambda m: m["type"] == "audio")
        assert sum(m["type"] == "latency" for m in msgs) <= 1
        ws.send_bytes(loud)            # echo of the agent's own voice while it is still speaking
        ws.send_json({"type": "text", "text": "more"})   # typed turns always arm the clock
        msgs = _collect(ws, lambda m: m["type"] == "audio")
        ws.send_json({"type": "stop"})
