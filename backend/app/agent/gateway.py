"""Realtime voice gateway: driver app  <->  backend  <->  Gemini Live.

Why the backend sits in the middle (and the browser never talks to Gemini directly):
* the Gemini credentials never reach the phone (engineering rule: no key in the frontend);
* every tool call runs server-side through the same services, rules and audit log as the REST API;
* we can log, time and gate each step.

Wire protocol on  /ws/driver
  client -> server
    {"type":"start","driver_id":"…","language":"hinglish"}      first message
    <binary>                                                     PCM16 mono 16 kHz little-endian mic audio
    {"type":"text","text":"…"}                                   typed fallback / tests
    {"type":"audio_end"}                                         mic paused (flushes the recogniser)
    {"type":"stop"}
  server -> client
    <binary>                                                     PCM16 mono 24 kHz reply audio
    {"type":"ready", session_id, model, language, input_rate, output_rate}
    {"type":"transcript","role":"driver"|"agent","text":"…"}
    {"type":"tool_call", id, name, args} / {"type":"tool_result", id, name, ok, result, duration_ms}
    {"type":"delivery", delivery:{…}}                            latest draft / saved delivery
    {"type":"interrupted"}  {"type":"turn_complete"}
    {"type":"latency", first_audio_ms, basis}
    {"type":"reconnecting", attempt} {"type":"error", code, message} {"type":"closed", reason}
"""

from __future__ import annotations

import array
import asyncio
import contextlib
import json
import logging
import time
import uuid
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.agent import tools
from app.events import ops
from app.events.audit import bus
from app.services import deliveries
from app.agent.live import INPUT_RATE, OUTPUT_RATE, LiveConnector, LiveEvent, LiveLink, ToolCall
from app.agent.prompts import RouteStop, SavedDraft, speech_language, system_instruction, vocabulary
from app.config import Settings
from app.data.db import get_sessionmaker
from sqlalchemy import select

from app.data.models import Customer, Delivery, Driver, Order
from app.data.seed import today_ist
from app.services import agent_sessions, routes
from app.services.agent_sessions import log_action
from app.services.schemas import SessionIn

log = logging.getLogger("pahunch.voice")

VOICED_RMS = 500          # PCM16 RMS above this counts as speech for the latency clock
MAX_FRAME_BYTES = 64_000  # 2 s of 16 kHz PCM16 – larger frames are rejected


class StartMsg(BaseModel):
    type: str
    driver_id: uuid.UUID
    language: str | None = None


def is_permanent(e: Exception) -> bool:
    """WebSocket close 1007 (invalid argument) / 1008 (policy) from the Live API won't succeed on retry."""
    code = getattr(e, "code", None)
    return code in (1007, 1008) or str(e).startswith(("1007", "1008"))


def rms(pcm16: bytes) -> float:
    if len(pcm16) < 2:
        return 0.0
    a = array.array("h")
    a.frombytes(pcm16[: len(pcm16) - len(pcm16) % 2])
    return (sum(x * x for x in a) / len(a)) ** 0.5


def build_config(settings: Settings, *, instruction: str, language: str, vocab: list[str],
                 handle: str | None) -> types.LiveConnectConfig:
    speech = types.SpeechConfig(language_code=speech_language(language))
    if settings.live_voice:
        speech.voice_config = types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=settings.live_voice))
    thinking = (types.ThinkingConfig(thinking_level=types.ThinkingLevel(settings.live_thinking_level))
                if settings.live_thinking_level else None)
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=instruction,
        speech_config=speech,
        tools=tools.gemini_tools(),
        # lowest latency per the docs: MINIMAL thinking (BLOCKING tools are supported in this mode)
        thinking_config=thinking,
        input_audio_transcription=types.AudioTranscriptionConfig(custom_vocabulary=vocab),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                silence_duration_ms=settings.live_silence_ms, prefix_padding_ms=settings.live_prefix_padding_ms)),
        session_resumption=types.SessionResumptionConfig(handle=handle),
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
    )


class VoiceSession:
    def __init__(self, ws: WebSocket, connector: LiveConnector, settings: Settings) -> None:
        self.ws = ws
        self.connector = connector
        self.settings = settings
        self.ctx: tools.ToolContext | None = None
        self.link: LiveLink | None = None
        self.handle: str | None = None
        self.stopping = False
        self.reconnects = 0
        self.pending: dict[str, asyncio.Task[None]] = {}
        self.send_lock = asyncio.Lock()
        # latency clock
        self.last_voice_at: float | None = None
        self.awaiting_reply = False
        self.agent_speaking = False      # reply audio is streaming; loud mic frames now are echo/barge-in
        self._bg: set[asyncio.Task[None]] = set()
        self.stale_audio = False         # reply audio from before the driver's latest input (never timed)
        self.heard: list[str] = []       # driver transcript of the current turn (saved at turn end)
        self.said: list[str] = []        # agent transcript of the current turn
        self.turn_tools_ms = 0
        self.turns = 0
        self.notified: dict[str, str] = {}   # delivery id -> last status we told the model about

    # ------------------------------------------------------------ helpers
    async def send(self, payload: dict[str, Any]) -> None:
        async with self.send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_text(json.dumps(payload, default=str))

    async def send_audio(self, pcm: bytes) -> None:
        async with self.send_lock:
            with contextlib.suppress(Exception):
                await self.ws.send_bytes(pcm)

    async def log(self, action: str, *, input: dict[str, Any] | None = None, output: dict[str, Any] | None = None,
                  status: str = "ok", duration_ms: int | None = None) -> None:
        if self.ctx is None:
            return
        async with get_sessionmaker()() as s:
            log_action(s, session_id=self.ctx.session_id, action=action, delivery_id=self.ctx.current_delivery_id,
                       input=input, output=output, status=status, duration_ms=duration_ms)
            await s.commit()

    # ------------------------------------------------------------ main
    async def run(self) -> None:
        await self.ws.accept()
        try:
            first = await asyncio.wait_for(self.ws.receive_json(), timeout=15)
            start = StartMsg.model_validate(first)
            if start.type != "start":
                raise ValueError("first message must be start")
        except (TimeoutError, ValueError, ValidationError, json.JSONDecodeError) as e:
            await self.send({"type": "error", "code": "BAD_START", "message": f"Send a start message first ({e.__class__.__name__})."})
            await self.ws.close(code=4400)
            return
        except WebSocketDisconnect:
            return

        async with get_sessionmaker()() as s:
            driver = await s.get(Driver, start.driver_id)
            if driver is None:
                await self.send({"type": "error", "code": "DRIVER_NOT_FOUND", "message": "Unknown driver."})
                await self.ws.close(code=4404)
                return
            language = start.language or driver.preferred_language
            route = await routes.route(s, driver.id, today_ist())
            sess = await agent_sessions.start(s, SessionIn(driver_id=driver.id, language=language, channel="app"))  # type: ignore[arg-type]
            drafts = await saved_drafts(s, driver.id)
        stops = [RouteStop(st.order_code, st.customer_name, st.status) for st in route.stops]
        self.ctx = tools.ToolContext(driver_id=driver.id, session_id=sess.id, language=language)
        instruction = system_instruction(driver_name=driver.name, language=language, stops=stops, drafts=drafts)
        vocab = vocabulary(stops)

        client_task = asyncio.create_task(self.pump_client())
        watch_task = asyncio.create_task(self.watch_backend())
        reason = "stopped"
        try:
            while not self.stopping:
                config = build_config(self.settings, instruction=instruction, language=language, vocab=vocab, handle=self.handle)
                try:
                    t0 = time.perf_counter()
                    async with self.connector.connect(config) as link:
                        self.link = link
                        ms = int((time.perf_counter() - t0) * 1000)
                        await self.log("live.connected", input={"model": self.settings.live_model, "resumed": self.handle is not None},
                                       duration_ms=ms)
                        if self.reconnects == 0:
                            await self.send({"type": "ready", "session_id": str(sess.id), "model": self.settings.live_model if self.settings.gemini_backend != "fake" else "offline fake (not Gemini)",
                                             "language": language, "input_rate": INPUT_RATE, "output_rate": OUTPUT_RATE,
                                             "connect_ms": ms})
                        else:
                            await self.send({"type": "resumed", "attempt": self.reconnects, "connect_ms": ms})
                        await self.pump_model(link)
                except Exception as e:  # network drop, Google error, …
                    log.warning("live connection error: %s", e)
                    await self.log("live.error", output={"error": str(e)[:300]}, status="error")
                    if is_permanent(e):   # bad config / not permitted: retrying cannot help
                        reason = "config_error"
                        await self.send({"type": "error", "code": "LIVE_CONFIG", "message": str(e)[:300]})
                        break
                finally:
                    self.link = None
                if self.stopping or client_task.done():
                    break
                if self.reconnects >= self.settings.live_max_reconnects:
                    reason = "reconnect_limit"
                    await self.send({"type": "error", "code": "LIVE_UNAVAILABLE",
                                     "message": "Voice connection lost. Use the buttons or try again."})
                    break
                self.reconnects += 1
                await self.send({"type": "reconnecting", "attempt": self.reconnects})
                await self.log("live.reconnect", input={"attempt": self.reconnects, "has_handle": self.handle is not None})
                await asyncio.sleep(min(0.5 * self.reconnects, 2))
        finally:
            self.stopping = True
            client_task.cancel()
            watch_task.cancel()
            for t in self.pending.values():
                t.cancel()
            async with get_sessionmaker()() as s:
                with contextlib.suppress(Exception):
                    await agent_sessions.end(s, sess.id)
            await self.send({"type": "closed", "reason": reason, "turns": self.turns, "reconnects": self.reconnects})
            with contextlib.suppress(Exception):
                await self.ws.close()

    # ------------------------------------------------------------ driver app -> Gemini
    async def pump_client(self) -> None:
        try:
            while True:
                msg = await self.ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    pcm = msg["bytes"]
                    if len(pcm) > MAX_FRAME_BYTES or len(pcm) % 2:
                        await self.send({"type": "error", "code": "BAD_AUDIO", "message": "Audio frames must be PCM16, ≤ 2 s."})
                        continue
                    if rms(pcm) >= VOICED_RMS and not self.agent_speaking:
                        if not self.awaiting_reply:   # first voiced frame of a new driver turn
                            self.event("audio_received", metadata={"turn_started": True, "frame_bytes": len(pcm)})
                        self.last_voice_at = time.perf_counter()
                        self.awaiting_reply = True
                    if self.link is not None:
                        await self.link.send_audio(pcm)
                    continue
                data = json.loads(msg.get("text") or "{}")
                kind = data.get("type")
                if kind == "stop":
                    break
                if kind == "audio_end" and self.link is not None:
                    await self.link.end_audio()
                elif kind == "text" and self.link is not None and str(data.get("text", "")).strip():
                    text = str(data["text"])[:500]
                    # Typed over the agent's reply: audio still arriving belongs to the OLD reply, so don't time it.
                    self.stale_audio = self.agent_speaking
                    self.last_voice_at, self.awaiting_reply = time.perf_counter(), True
                    await self.send({"type": "transcript", "role": "driver", "text": text, "typed": True})
                    await self.link.send_text(text)
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception as e:  # malformed JSON etc. – keep the session, tell the client
            await self.send({"type": "error", "code": "BAD_MESSAGE", "message": str(e)[:200]})
        finally:
            self.stopping = True
            # unblock pump_model so the main loop can exit
            if self.link is not None and hasattr(self.link, "close"):
                self.link.close()  # type: ignore[attr-defined]
            if self._model_task is not None:
                self._model_task.cancel()

    _model_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------ Gemini -> driver app
    async def pump_model(self, link: LiveLink) -> None:
        self._model_task = asyncio.current_task()  # type: ignore[assignment]
        try:
            async for ev in link.events():
                await self.on_event(link, ev)
                if ev.kind == "go_away":
                    return   # reconnect with the resumption handle before the server closes us
        except asyncio.CancelledError:
            if not self.stopping:
                raise
        finally:
            self._model_task = None

    async def on_event(self, link: LiveLink, ev: LiveEvent) -> None:
        if ev.kind == "audio":
            if self.awaiting_reply and self.last_voice_at is not None and not self.stale_audio:
                ms = int((time.perf_counter() - self.last_voice_at) * 1000)
                self.awaiting_reply = False
                payload = {"type": "latency", "first_audio_ms": ms, "tools_ms": self.turn_tools_ms,
                           "basis": "server: last voiced mic frame → first reply audio byte (includes end-of-speech wait and tool time)"}
                await self.send(payload)
                await self.log("live.latency", output=payload, duration_ms=ms)
                # Phase 7: measured only when it is real Gemini; the offline fake is labelled simulated, never measured.
                self.event("first_reply", duration_ms=ms, metadata={
                    "measured": self.settings.gemini_backend != "fake", "backend": self.settings.gemini_backend,
                    "model": self.settings.live_model if self.settings.gemini_backend != "fake" else "offline-fake",
                    "tools_ms": self.turn_tools_ms, "basis": "last voiced mic frame → first reply audio byte (server)"})
            self.agent_speaking = True
            await self.send_audio(ev.audio)
        elif ev.kind == "input_text":
            self.heard.append(ev.text)
            await self.send({"type": "transcript", "role": "driver", "text": ev.text})
        elif ev.kind == "output_text":
            self.said.append(ev.text)
            await self.send({"type": "transcript", "role": "agent", "text": ev.text})
        elif ev.kind == "interrupted":
            self.agent_speaking = False
            self.stale_audio = False      # the old reply stopped; the next audio answers the driver
            await self.send({"type": "interrupted"})
            await self.log("live.interrupted", output={"agent_so_far": "".join(self.said)[-300:]})
        elif ev.kind == "turn_complete":
            self.stale_audio = False
            self.turns += 1
            self.turn_tools_ms = 0
            self.agent_speaking = False
            if self.heard or self.said:   # keep what was said so failures can be diagnosed later
                await self.log("live.turn", input={"driver": "".join(self.heard)[-1000:]},
                               output={"agent": "".join(self.said)[-1000:]})
                self.heard, self.said = [], []
            await self.send({"type": "turn_complete"})
        elif ev.kind == "tool_calls":
            for call in ev.calls:
                self.pending[call.id] = asyncio.create_task(self.run_tool(link, call))
        elif ev.kind == "tool_cancel":
            for cid in ev.ids:
                task = self.pending.get(cid)
                spec = None
                if task is not None:
                    name = task.get_name()
                    spec = tools.TOOL_BY_NAME.get(name)
                    if spec is None or not spec.consequential:
                        task.cancel()   # lookups can be dropped; consequential ones run inside a DB transaction and finish
                await self.log("live.tool_cancelled", input={"id": cid, "kept_running": bool(spec and spec.consequential)})
        elif ev.kind == "resumption":
            self.handle = ev.handle
        elif ev.kind == "go_away":
            await self.log("live.go_away", input=ev.data)

    # ------------------------------------------------------------ backend -> Gemini (Phase 4 resume)
    async def watch_backend(self) -> None:
        """Listen to committed audit events. When a dispatcher decides on one of THIS session's deliveries
        (or the closure executes after approval), tell the client and the model so the suspended workflow
        resumes without the driver having to ask."""
        try:
            async for ev in bus.subscribe():
                if ev.get("action") not in ("approval.decided", "delivery.committed", "delivery.undone"):
                    continue
                payload = ev.get("payload") or {}
                did = ev.get("entity_id") if ev.get("entity_type") == "delivery" else payload.get("delivery_id")
                ours = self.ctx is not None and (
                    payload.get("session_id") == str(self.ctx.session_id) or
                    (did and self.ctx.current_delivery_id and did == str(self.ctx.current_delivery_id)))
                if ours and did:
                    await asyncio.sleep(0.2)   # let an approval's automatic execution commit first
                    await self.announce(uuid.UUID(did), decided_by=ev.get("actor_type"))
        except asyncio.CancelledError:
            pass

    async def announce(self, delivery_id: uuid.UUID, *, decided_by: str | None) -> None:
        async with get_sessionmaker()() as s:
            d = await deliveries.get(s, delivery_id)
        if d.status == "pending_confirmation" and d.driver_confirmed_at is not None:
            return   # approved and already confirmed: it is executing now – announce the 'committed' event instead
        if self.notified.get(str(d.id)) == d.status:
            return
        self.notified[str(d.id)] = d.status
        if decided_by == "agent":
            return   # this session did it itself and already told the driver
        if self.ctx is not None:
            self.ctx.last_delivery = d
        summary = tools._delivery_summary(d)
        await self.send({"type": "delivery", "delivery": {"ok": True, **summary}, "source": "backend"})
        if d.status == "committed":
            note = (f"Dispatcher approved and the closure has now been executed. Final summary: {d.final_summary} "
                    "Tell the driver briefly in their language. Keep delivery, damage claim and payment separate; "
                    "a UPI link is not a received payment.")
        elif d.status == "rejected":
            last = max(d.approvals, key=lambda a: a.decided_at or a.requested_at) if d.approvals else None
            if last is not None and last.status == "expired":
                note = ("The dispatcher did not decide in time, so the request TIMED OUT. Nothing was saved – no payment, "
                        "claim or ledger entry. Tell the driver to keep the goods and cash safe and call the dispatcher.")
            else:
                why = f" Dispatcher's note: {last.decision_note}" if last is not None and last.decision_note else ""
                note = ("The dispatcher REJECTED this closure. Nothing was saved – no payment, claim or ledger entry. "
                        f"Tell the driver to call the dispatcher.{why}")
        elif d.status == "pending_confirmation":
            note = (f"The dispatcher approved. Read this back and ask for a clear yes before saving: {d.read_back}")
        elif d.status == "undone":
            note = (f"The driver pressed UNDO in the app. It is done: {d.undo_summary} "
                    "Tell the driver briefly in their language that everything was reversed and the order is open again.")
        else:
            return
        await self.send({"type": "workflow_update", "status": d.status, "order": d.order_code, "by": decided_by})
        await self.log("live.backend_update", input={"delivery_id": str(d.id)}, output={"status": d.status})
        if self.link is not None:
            with contextlib.suppress(Exception):
                await self.link.send_text(f"[SYSTEM UPDATE – not spoken by the driver] {note}")

    def event(self, type_: str, **kw: Any) -> None:
        """Record an ops event in the background so the voice path never waits for the database."""
        if self.ctx is None:
            return
        task = asyncio.create_task(ops.emit_now(type_, session_id=self.ctx.session_id, driver_id=self.ctx.driver_id,
                                                order_id=self.ctx.current_order_id, delivery_id=self.ctx.current_delivery_id,
                                                source="live", **kw))
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def run_tool(self, link: LiveLink, call: ToolCall) -> None:
        assert self.ctx is not None
        task = asyncio.current_task()
        if task is not None:
            task.set_name(call.name)
        await self.send({"type": "tool_call", "id": call.id, "name": call.name, "args": call.args})
        t0 = time.perf_counter()
        try:
            result = await tools.execute(self.ctx, call.name, call.args)
        except asyncio.CancelledError:
            await self.send({"type": "tool_result", "id": call.id, "name": call.name, "ok": False, "cancelled": True})
            raise
        finally:
            self.pending.pop(call.id, None)
        ms = int((time.perf_counter() - t0) * 1000)
        self.turn_tools_ms += ms
        await self.send({"type": "tool_result", "id": call.id, "name": call.name, "ok": bool(result.get("ok")),
                         "result": result, "duration_ms": ms})
        if result.get("delivery_id"):
            await self.send({"type": "delivery", "delivery": result})
        spec = tools.TOOL_BY_NAME.get(call.name)
        response = types.FunctionResponse(id=call.id, name=call.name, response=result)
        if spec is not None and not spec.consequential:
            response.scheduling = types.FunctionResponseScheduling.WHEN_IDLE
        if self.link is link:
            with contextlib.suppress(Exception):
                await link.send_tool_responses([response])


async def saved_drafts(s: Any, driver_id: uuid.UUID) -> list[SavedDraft]:
    """Closures waiting for the driver's yes (e.g. the last call dropped) – resumed by the next call."""
    rows = (await s.execute(select(Delivery, Order.code, Customer.name).join(Order, Order.id == Delivery.order_id)
                            .join(Customer, Customer.id == Order.customer_id).where(
        Delivery.driver_id == driver_id, Delivery.status == "pending_confirmation"))).unique().all()
    return [SavedDraft(code, name, d.delivered_qty, d.damaged_qty, d.cash_paise // 100, d.upi_paise // 100,
                       d.short_paise // 100) for d, code, name in rows]


async def driver_voice(ws: WebSocket, connector: LiveConnector, settings: Settings) -> None:
    await VoiceSession(ws, connector, settings).run()


__all__ = ["VoiceSession", "build_config", "driver_voice", "rms"]
