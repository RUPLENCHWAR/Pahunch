"""Connection to the Gemini Live API, behind a tiny interface so the gateway can be tested without Google.

Official references used (read 5 Dec 2026):
* Live API overview / get started  – client.aio.live.connect(model, config); send_realtime_input(audio=Blob(...,
  "audio/pcm;rate=16000")); output audio is PCM16 24 kHz in server_content.model_turn.parts[].inline_data.
* Tool use      – tool_call.function_calls → session.send_tool_response(function_responses=[FunctionResponse(id,name,response)]);
                   no automatic tool handling in Live; NON_BLOCKING responses take a `scheduling` value.
* Session management – session_resumption (new_handle, valid 2 h), context_window_compression (sliding window), go_away.
* Capabilities  – input/output audio transcription, automatic VAD, interruptions (server_content.interrupted),
                   speech_config.language_code (hi-IN, mr-IN, gu-IN, en-IN).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from google.genai import types

from app.config import Settings

INPUT_MIME = "audio/pcm;rate=16000"
INPUT_RATE = 16_000
OUTPUT_RATE = 24_000


# ================================================================ normalised events
@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class LiveEvent:
    """kind: audio | input_text | output_text | tool_calls | tool_cancel | interrupted | turn_complete |
    resumption | go_away | usage | setup"""
    kind: str
    audio: bytes = b""
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    handle: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


def normalise(msg: types.LiveServerMessage) -> list[LiveEvent]:
    """Turn one SDK server message into zero or more events (one message can carry several parts)."""
    out: list[LiveEvent] = []
    if msg.setup_complete is not None:
        out.append(LiveEvent("setup"))
    sc = msg.server_content
    if sc is not None:
        if sc.interrupted:
            out.append(LiveEvent("interrupted"))
        if sc.input_transcription and sc.input_transcription.text:
            out.append(LiveEvent("input_text", text=sc.input_transcription.text,
                                 data={"finished": bool(getattr(sc.input_transcription, "finished", False))}))
        if sc.model_turn and sc.model_turn.parts:
            for p in sc.model_turn.parts:
                if p.inline_data and p.inline_data.data:
                    out.append(LiveEvent("audio", audio=p.inline_data.data))
        if sc.output_transcription and sc.output_transcription.text:
            out.append(LiveEvent("output_text", text=sc.output_transcription.text))
        if sc.turn_complete:
            out.append(LiveEvent("turn_complete"))
    if msg.tool_call and msg.tool_call.function_calls:
        out.append(LiveEvent("tool_calls", calls=[ToolCall(fc.id or "", fc.name or "", dict(fc.args or {}))
                                                  for fc in msg.tool_call.function_calls]))
    if msg.tool_call_cancellation and msg.tool_call_cancellation.ids:
        out.append(LiveEvent("tool_cancel", ids=list(msg.tool_call_cancellation.ids)))
    if msg.session_resumption_update and msg.session_resumption_update.resumable and msg.session_resumption_update.new_handle:
        out.append(LiveEvent("resumption", handle=msg.session_resumption_update.new_handle))
    if msg.go_away is not None:
        out.append(LiveEvent("go_away", data={"time_left": str(msg.go_away.time_left)}))
    if msg.usage_metadata is not None:
        out.append(LiveEvent("usage", data={"total_tokens": msg.usage_metadata.total_token_count}))
    return out


# ================================================================ interface
class LiveLink(Protocol):
    async def send_audio(self, pcm16: bytes) -> None: ...
    async def send_text(self, text: str) -> None: ...
    async def end_audio(self) -> None: ...
    async def send_tool_responses(self, responses: list[types.FunctionResponse]) -> None: ...
    def events(self) -> AsyncIterator[LiveEvent]: ...


class LiveConnector(Protocol):
    def connect(self, config: types.LiveConnectConfig) -> contextlib.AbstractAsyncContextManager[LiveLink]: ...


# ================================================================ real Gemini
class _GeminiLink:
    def __init__(self, session: Any) -> None:
        self._s = session

    async def send_audio(self, pcm16: bytes) -> None:
        await self._s.send_realtime_input(audio=types.Blob(data=pcm16, mime_type=INPUT_MIME))

    async def send_text(self, text: str) -> None:
        await self._s.send_realtime_input(text=text)

    async def end_audio(self) -> None:
        await self._s.send_realtime_input(audio_stream_end=True)

    async def send_tool_responses(self, responses: list[types.FunctionResponse]) -> None:
        await self._s.send_tool_response(function_responses=responses)

    async def events(self) -> AsyncIterator[LiveEvent]:
        # session.receive() yields messages until the current turn completes; loop for the next turn.
        while True:
            got_any = False
            async for msg in self._s.receive():
                got_any = True
                for ev in normalise(msg):
                    yield ev
            if not got_any:   # the connection closed
                return


class GeminiLiveConnector:
    def __init__(self, settings: Settings) -> None:
        from google import genai

        if settings.gemini_backend == "vertex":
            if not settings.gcp_project:
                raise RuntimeError("PAHUNCH_GCP_PROJECT is required for the Vertex AI backend")
            self._client = genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location)
        elif settings.gemini_backend == "api_key":
            if not settings.gemini_api_key:
                raise RuntimeError("PAHUNCH_GEMINI_API_KEY is required for the api_key backend")
            self._client = genai.Client(api_key=settings.gemini_api_key)
        else:
            raise RuntimeError("GeminiLiveConnector needs gemini_backend=vertex or api_key")
        self.model = settings.live_model

    @contextlib.asynccontextmanager
    async def connect(self, config: types.LiveConnectConfig) -> AsyncIterator[LiveLink]:
        async with self._client.aio.live.connect(model=self.model, config=config) as session:
            yield _GeminiLink(session)


# ================================================================ scripted fake (tests, offline demo)
Brain = Callable[["FakeLink", str], list[LiveEvent]]


class FakeLink:
    """Answers text/audio with scripted events. `brain(link, utterance)` decides what the 'model' does.
    Tool responses are recorded and turned into a spoken acknowledgement."""

    def __init__(self, brain: Brain, close_after: int | None = None) -> None:
        self.brain = brain
        self.queue: asyncio.Queue[LiveEvent | None] = asyncio.Queue()
        self.audio_bytes = 0
        self.tool_responses: list[types.FunctionResponse] = []
        self.config: types.LiveConnectConfig | None = None
        self._close_after = close_after
        self._events_sent = 0

    async def _emit(self, events: list[LiveEvent]) -> None:
        for e in events:
            await self.queue.put(e)

    async def send_audio(self, pcm16: bytes) -> None:
        self.audio_bytes += len(pcm16)

    async def send_text(self, text: str) -> None:
        await self._emit(self.brain(self, text))

    async def end_audio(self) -> None:
        await self._emit(self.brain(self, "<audio>"))

    async def send_tool_responses(self, responses: list[types.FunctionResponse]) -> None:
        self.tool_responses += responses
        for r in responses:
            ok = (r.response or {}).get("ok")
            await self._emit([LiveEvent("output_text", text=f"[{r.name}: {'ok' if ok else (r.response or {}).get('code')}]"),
                              LiveEvent("audio", audio=b"\x00\x00" * 240), LiveEvent("turn_complete")])

    def close(self) -> None:
        self.queue.put_nowait(None)

    async def events(self) -> AsyncIterator[LiveEvent]:
        while True:
            ev = await self.queue.get()
            if ev is None:
                return
            yield ev
            self._events_sent += 1
            if self._close_after is not None and self._events_sent >= self._close_after:
                return


class FakeLiveConnector:
    def __init__(self, brain: Brain, *, drop_first_connection_after: int | None = None) -> None:
        self.brain = brain
        self.links: list[FakeLink] = []
        self.configs: list[types.LiveConnectConfig] = []
        self._drop = drop_first_connection_after

    @contextlib.asynccontextmanager
    async def connect(self, config: types.LiveConnectConfig) -> AsyncIterator[LiveLink]:
        close_after = self._drop if not self.links else None
        link = FakeLink(self.brain, close_after=close_after)
        link.config = config
        self.links.append(link)
        self.configs.append(config)
        await link.queue.put(LiveEvent("setup"))
        await link.queue.put(LiveEvent("resumption", handle=f"handle-{len(self.links)}"))
        try:
            yield link
        finally:
            link.close()


def echo_brain(link: FakeLink, utterance: str) -> list[LiveEvent]:
    """Default offline brain: repeats what it heard. Real understanding needs Gemini."""
    return [LiveEvent("input_text", text=utterance), LiveEvent("output_text", text=f"(offline) heard: {utterance}"),
            LiveEvent("audio", audio=b"\x00\x00" * 240), LiveEvent("turn_complete")]


def build_connector(settings: Settings) -> LiveConnector:
    if settings.gemini_backend == "fake":
        return FakeLiveConnector(echo_brain)
    return GeminiLiveConnector(settings)
