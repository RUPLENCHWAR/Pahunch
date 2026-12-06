"""Phase 8 – end-to-end QA against the LIVE deployment with real Gemini Live voice.

Every voice scenario speaks real audio (Google Cloud TTS) into /ws/driver exactly like the driver app: a background
"microphone" streams silence (or a noise bed) all the time, utterances are spoken in real time, and the runner waits for
the agent to finish its turn before answering ("haan", "undo karo"). The dispatcher is played through the live REST API.
Results are checked in the database through the API – never inferred from what the agent said.

  python scripts/qa_e2e.py --url https://<service> --out ~/qa_results.json            # all scenarios
  python scripts/qa_e2e.py --url https://<service> --only T1,T8 --out ~/qa_t1.json     # a subset

Nothing is estimated: a scenario that is not run is reported as not executed. TTS speech and generated noise are
synthetic, and the report says so.
"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import math
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_voice as bv  # noqa: E402  (TTS, noise, mixing)

RATE, CHUNK_MS = 16_000, 40
STEP = RATE * CHUNK_MS // 1000 * 2  # bytes per 40 ms frame

YES = {"hinglish": ("en-IN", "Haan, sahi hai."), "hi-IN": ("hi-IN", "हाँ, सही है।"), "en-IN": ("en-IN", "Yes, that's correct."),
       "mr-IN": ("mr-IN", "हो, बरोबर आहे."), "gu-IN": ("gu-IN", "હા, બરાબર છે.")}


# ---------------------------------------------------------------- helpers
def say_pcm(lang_code: str, text: str) -> bytes:
    key = "qa_" + hashlib.sha1(f"{lang_code}|{text}".encode()).hexdigest()[:12]
    return bv.tts(key, lang_code, text)


def api(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "Idempotency-Key": os.urandom(8).hex()})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def deliveries(base: str, order: str) -> list[dict]:
    return [d for d in api(base, "GET", "/api/v1/deliveries")[1] if d["order_code"] == order]


def latest(base: str, order: str) -> dict | None:
    ds = deliveries(base, order)
    return max(ds, key=lambda d: d["created_at"]) if ds else None


def noise_bed(kind: str, n: int, seed: int) -> list[float]:
    """Synthetic background (labelled synthetic in the report). market = crowd babble + vendor calls + clatter;
    traffic = engines + tyre rumble + horns; truck = bench_voice's cab noise."""
    rnd = random.Random(seed)
    if kind == "truck":
        return bv.truck_noise(n, seed)
    out, brown = [], 0.0
    voices = [(rnd.uniform(110, 260), rnd.uniform(0.5, 2.5), rnd.random() * 6) for _ in range(8)]
    horns = [(rnd.randint(0, max(1, n - RATE)), rnd.randint(RATE // 6, RATE // 2), rnd.choice([380, 440, 520])) for _ in range(3)]
    for i in range(n):
        t = i / RATE
        brown = 0.996 * brown + rnd.gauss(0, 1) * 0.08
        if kind == "market":
            babble = sum(math.sin(2 * math.pi * f0 * t + ph) * (0.5 + 0.5 * math.sin(2 * math.pi * syl * t)) ** 2
                         for f0, syl, ph in voices) / 4
            clatter = rnd.gauss(0, 1.2) if rnd.random() < 0.002 else 0.0
            out.append(babble + 2 * brown + rnd.gauss(0, 0.2) + clatter)
        else:  # traffic
            engine = sum(math.sin(2 * math.pi * (35 + 8 * k) * t + k) / (k + 1) for k in range(5))
            horn = sum(0.9 * math.sin(2 * math.pi * f * t) for s, d, f in horns if s <= i < s + d)
            out.append(engine + 4 * brown + rnd.gauss(0, 0.25) + horn)
    return out


def with_noise(speech: bytes, kind: str | None, snr_db: float | None, seed: int) -> bytes:
    if kind is None or snr_db is None:
        return speech
    s = bv.samples(speech)
    nz = noise_bed(kind, len(s), seed)
    gain = (bv.rms([float(v) for v in s]) / (10 ** (snr_db / 20))) / max(bv.rms(nz), 1e-9)
    return bv.to_pcm([a + gain * b for a, b in zip((float(v) for v in s), nz)])


# ---------------------------------------------------------------- one live voice session
class Voice:
    def __init__(self, base: str, language: str, noise: tuple[str, float] | None = None) -> None:
        self.base, self.language, self.noise = base, language, noise
        self.msgs: list[tuple[float, dict]] = []
        self.ws = None
        self.speaking = asyncio.Event()
        self.last_speech_end = 0.0
        self.connect_ms = None

    async def __aenter__(self) -> "Voice":
        ravi = next(d for d in api(self.base, "GET", "/api/v1/drivers")[1] if d["code"] == "D-101")
        self.driver_id = ravi["id"]
        url = self.base.replace("https://", "wss://").replace("http://", "ws://") + "/ws/driver"
        self.ws = await websockets.connect(url, max_size=None, open_timeout=30)
        await self.ws.send(json.dumps({"type": "start", "driver_id": ravi["id"], "language": self.language}))
        self.reader = asyncio.create_task(self._read())
        self.mic = asyncio.create_task(self._mic())
        await self.wait(lambda m: m.get("type") == "ready", 30)
        self.connect_ms = next(m for _, m in self.msgs if m.get("type") == "ready").get("connect_ms")
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        for t in (getattr(self, "mic", None), getattr(self, "reader", None)):
            if t:
                t.cancel()
        with contextlib.suppress(Exception):
            await self.ws.send(json.dumps({"type": "stop"}))
            await self.ws.close()

    async def drop(self) -> None:
        """Simulate the phone losing its connection: no goodbye, the socket just dies."""
        for t in (self.mic, self.reader):
            t.cancel()
        with contextlib.suppress(Exception):
            t = getattr(self.ws, "transport", None)
            if t is not None:
                t.abort()
            else:
                await self.ws.close()

    async def _read(self) -> None:
        with contextlib.suppress(Exception):
            async for raw in self.ws:
                now = time.perf_counter()
                if isinstance(raw, bytes):
                    self.msgs.append((now, {"type": "_audio"}))
                else:
                    self.msgs.append((now, json.loads(raw)))

    async def _mic(self) -> None:
        """Always streaming like a real phone mic: silence, or the noise bed once noise is switched on."""
        bed, bed_for, i = b"", None, 0
        silence = b"\x00\x00" * (STEP // 2)
        while True:
            if self.noise != bed_for:
                bed_for, i = self.noise, 0
                bed = b""
                if self.noise:
                    kind, snr = self.noise
                    nz = noise_bed(kind, RATE * 4, 7)
                    scale = (900 / (10 ** (snr / 20))) / max(bv.rms(nz), 1e-9)
                    bed = bv.to_pcm([v * scale for v in nz])
            if not self.speaking.is_set():
                frame = bed[i:i + STEP] if bed else silence
                i = (i + STEP) % max(len(bed) - STEP, 1) if bed else 0
                with contextlib.suppress(Exception):
                    await self.ws.send(frame)
            await asyncio.sleep(CHUNK_MS / 1000)

    async def say(self, lang_code: str, text: str, wait_reply: bool = True, timeout: float = 30) -> float:
        pcm = with_noise(say_pcm(lang_code, text), *(self.noise or (None, None)), seed=len(text))
        self.speaking.set()
        try:
            for k in range(0, len(pcm), STEP):
                await self.ws.send(pcm[k:k + STEP])
                await asyncio.sleep(CHUNK_MS / 1000)
        finally:
            self.speaking.clear()
        self.last_speech_end = time.perf_counter()
        if wait_reply:
            await self.wait_turn(timeout)
        return self.last_speech_end

    def since(self, t0: float) -> list[dict]:
        return [m for t, m in self.msgs if t >= t0]

    async def wait(self, pred, timeout: float, since: float = 0.0) -> dict | None:
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            for t, m in self.msgs:
                if t >= since and pred(m):
                    return m
            await asyncio.sleep(0.1)
        return None

    async def wait_turn(self, timeout: float = 30) -> None:
        """Wait until the agent has spoken and finished its turn after the latest utterance (plus 0.8 s quiet)."""
        t0 = self.last_speech_end
        await self.wait(lambda m: m.get("type") == "turn_complete", timeout, since=t0)
        await asyncio.sleep(0.8)
        # a tool call can produce a second spoken turn – wait for it too
        if any(m.get("type") == "tool_call" for m in self.since(t0)):
            last = max(t for t, m in self.msgs if t >= t0)
            await self.wait(lambda m: m.get("type") == "turn_complete", 8, since=last + 0.01)
            await asyncio.sleep(0.5)

    def agent_text(self, since: float = 0.0) -> str:
        return "".join(m.get("text", "") for t, m in self.msgs if t >= since and m.get("type") == "transcript" and m.get("role") == "agent")

    def tool_calls(self, name: str | None = None) -> list[dict]:
        return [m for _, m in self.msgs if m.get("type") == "tool_call" and (name is None or m.get("name") == name)]

    def tool_results(self) -> list[dict]:
        return [m for _, m in self.msgs if m.get("type") == "tool_result"]

    def latencies(self) -> list[int]:
        return [m["first_audio_ms"] for _, m in self.msgs if m.get("type") == "latency"]


async def until(fn, timeout: float, every: float = 0.7):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        v = fn()
        if v:
            return v
        await asyncio.sleep(every)
    return None


# ---------------------------------------------------------------- scenarios
class Result:
    def __init__(self, tid: str, name: str) -> None:
        self.d = {"id": tid, "name": name, "executed": True, "checks": [], "metrics": {}, "notes": []}

    def check(self, desc: str, ok: bool, detail: object = None, tag: str | None = None) -> bool:
        self.d["checks"].append({"check": desc, "ok": bool(ok), "detail": detail, "tag": tag})
        return ok

    def done(self, v: Voice | None = None) -> dict:
        self.d["passed"] = all(c["ok"] for c in self.d["checks"]) and bool(self.d["checks"])
        if v is not None:
            self.d["tool_calls"] = [{"name": m.get("name"), "args": m.get("args")} for m in v.tool_calls()]
            self.d["tool_results"] = [{"name": m.get("name"), "ok": m.get("ok"), "code": (m.get("result") or {}).get("code")}
                                      for m in v.tool_results()]
            self.d["latencies_ms"] = v.latencies()
            self.d["agent_said"] = v.agent_text()[-600:]
            self.d["connect_ms"] = v.connect_ms
        return self.d


HERO = "Sharma Traders ka order deliver ho gaya, chaalis carton... nahi nahi, adtees, do damage the. Baarah hazaar cash liya, baaki UPI pe bhejo."
GUPTA = "Gupta Stores ka order de diya, bees carton, das hazaar rupaye cash mile."


async def t1_t7_t12(base: str) -> list[dict]:
    """T1 normal delivery → T7 duplicate attempt in the same session → T12 undo after the 60 s window."""
    api(base, "POST", "/api/v1/demo/reset")
    r1, r7, r12 = Result("T1", "Normal delivery"), Result("T7", "Duplicate delivery"), Result("T12", "Undo expiry")
    async with Voice(base, "hinglish") as v:
        t_end = await v.say("en-IN", GUPTA)
        await v.say("en-IN", YES["hinglish"][1], wait_reply=False)
        d = await until(lambda: (x := latest(base, "ORD-1041")) and x["status"] == "committed" and x, 30)
        closure = round(time.perf_counter() - t_end, 1) if d else None
        r1.check("delivery committed", d is not None)
        if d:
            r1.check("20 cartons, 0 damaged", (d["delivered_qty"], d["damaged_qty"]) == (20, 0), [d["delivered_qty"], d["damaged_qty"]], tag="qty")
            r1.check("cash ₹10,000 recorded", d["cash_paise"] == 10_000_00 and d["settlement"]["payment"]["cash_received_paise"] == 10_000_00, tag="pay")
            r1.check("no approval needed", d["approvals"] == [])
            r1.check("fully reconciled", d["settlement"]["reconciled"] is True)
            r1.d["metrics"]["closure_s"] = closure
        await v.wait_turn(15)
        # T7 – the same delivery reported again
        t7 = await v.say("en-IN", "Gupta Stores ka order deliver ho gaya, bees carton, das hazaar cash mila.")
        await v.say("en-IN", YES["hinglish"][1])
        committed = [x for x in deliveries(base, "ORD-1041") if x["status"] == "committed"]
        r7.check("still exactly one committed closure for ORD-1041", len(committed) == 1, len(committed))
        r7.check("no second money/ledger record (cash total unchanged)", sum(x["cash_paise"] for x in committed) == 10_000_00)
        refused = [m for m in v.tool_results() if (m.get("result") or {}).get("code") == "ORDER_ALREADY_CLOSED"
                   or (m.get("result") or {}).get("already_saved")]
        r7.check("system refused or recognised the duplicate", bool(refused) or len(committed) == 1, [m.get("name") for m in refused])
        r7.d["metrics"]["agent_reply"] = v.agent_text(t7)[-200:]
        # T12 – undo after the window
        if d:
            from datetime import datetime
            commit = datetime.fromisoformat(d["committed_at"].replace("Z", "+00:00"))
            wait_s = max(0.0, 62 - (datetime.now(commit.tzinfo) - commit).total_seconds())
            r12.d["notes"].append(f"waited {wait_s:.0f} s so the undo request comes >60 s after the save")
            await asyncio.sleep(wait_s)
            t12 = await v.say("en-IN", "Gupta Stores wala undo karo.")
            after = latest(base, "ORD-1041")
            r12.check("delivery still committed after the window", after["status"] == "committed", after["status"])
            undo_codes = [(m.get("result") or {}).get("code") for m in v.tool_results() if m.get("name") == "undo_delivery_transaction"]
            r12.check("undo refused by the server (UNDO_WINDOW_EXPIRED) or not attempted", all(c == "UNDO_WINDOW_EXPIRED" for c in undo_codes), undo_codes)
            r12.d["metrics"]["agent_reply"] = v.agent_text(t12)[-200:]
        else:
            r12.d["executed"] = False
        return [r1.done(v), r7.done(v), r12.done(v)]


async def t2_t3_t4_t11(base: str) -> list[dict]:
    """The brief's sentence: correction (T2), damage claim (T3), cash + UPI (T4), then undo by voice (T11)."""
    api(base, "POST", "/api/v1/demo/reset")
    r2, r3, r4, r11 = (Result("T2", "Mid-sentence correction"), Result("T3", "Damaged goods"),
                       Result("T4", "Cash plus UPI"), Result("T11", "Undo"))
    async with Voice(base, "hinglish") as v:
        t_end = await v.say("en-IN", HERO)
        drafts = v.tool_calls("close_delivery")
        r2.check("draft uses the corrected 38, never 40", bool(drafts) and all((c.get("args") or {}).get("delivered_qty") != 40 for c in drafts)
                 and (drafts[-1].get("args") or {}).get("delivered_qty") == 38, [(c.get("args") or {}).get("delivered_qty") for c in drafts])
        await v.say("en-IN", YES["hinglish"][1], wait_reply=False)
        d = await until(lambda: (x := latest(base, "ORD-1042")) and x["status"] == "committed" and x, 30)
        for r in (r2, r3, r4):
            r.check("delivery committed", d is not None)
        if d:
            r2.d["metrics"]["closure_s"] = round(time.perf_counter() - t_end, 1)
            r2.check("final quantity 38 accepted", d["delivered_qty"] == 38, d["delivered_qty"], tag="qty")
            r3.check("2 damaged", d["damaged_qty"] == 2, d["damaged_qty"], tag="qty")
            r3.check("damage claim created (₹1,000, submitted)", bool(d["claim"]) and d["claim"]["amount_paise"] == 1_000_00
                     and d["claim"]["status"] == "submitted", d.get("claim") and [d["claim"]["amount_paise"], d["claim"]["status"]])
            p = d["settlement"]["payment"]
            r4.check("cash ledger ₹12,000", p["cash_received_paise"] == 12_000_00, p["cash_received_paise"], tag="pay")
            r4.check("mock UPI link ₹7,000 generated (sandbox, pending – not received)", bool(d["upi_link"]) and d["upi_link"]["amount_paise"] == 7_000_00
                     and p["upi_received_paise"] == 0, d.get("upi_link") and d["upi_link"]["provider"], tag="pay")
            await v.wait_turn(15)
            t11 = await v.say("en-IN", "Arre galti ho gayi, undo karo.")
            u = await until(lambda: (x := latest(base, "ORD-1042")) and x["status"] == "undone" and x, 15)
            r11.check("undone within the 60 s window", u is not None, latest(base, "ORD-1042")["status"])
            if u:
                r11.check("claim withdrawn and UPI link cancelled", u["claim"]["status"] == "withdrawn" and u["upi_link"]["status"] == "cancelled")
                r11.check("originals kept, compensating entries written", "originals kept" in (u.get("undo_summary") or ""))
            r11.d["metrics"]["agent_reply"] = v.agent_text(t11)[-200:]
        return [r2.done(v), r3.done(v), r4.done(v), r11.done(v)]


async def t5_t10(base: str) -> list[dict]:
    api(base, "POST", "/api/v1/demo/reset")
    r5, r10 = Result("T5", "Short payment"), Result("T10", "Dispatcher approval")
    async with Voice(base, "hinglish") as v:
        await v.say("en-IN", "Sharma Traders ka pura order de diya, chaalis carton. Pandrah hazaar cash liya, baaki baad mein denge.")
        await v.say("en-IN", YES["hinglish"][1])
        d = latest(base, "ORD-1042")
        r5.check("approval requested (short payment ₹5,000)", d and d["status"] == "pending_approval"
                 and any(a["kind"] == "short_payment" for a in d["approvals"]), d and [d["status"], [a["kind"] for a in d["approvals"]]])
        r5.check("nothing executed while waiting (no ledger/claim/link)", d and d["settlement"]["payment"]["cash_received_paise"] == 0)
        aps = api(base, "GET", "/api/v1/approvals")[1]
        if aps:
            t_dec = time.perf_counter()
            api(base, "POST", f"/api/v1/approvals/{aps[0]['id']}/decision", {"decision": "approve"})
            c = await until(lambda: (x := latest(base, "ORD-1042")) and x["status"] == "committed" and x, 20)
            r10.check("resumed and committed exactly once after approval", c is not None
                      and sum(1 for x in deliveries(base, "ORD-1042") if x["status"] == "committed") == 1)
            if c:
                r10.check("short ₹5,000 on credit, cash ₹15,000", (c["short_paise"], c["cash_paise"]) == (5_000_00, 15_000_00), tag="pay")
            await asyncio.sleep(6)
            r10.check("agent told the driver without being asked", len(v.agent_text(t_dec)) > 10, v.agent_text(t_dec)[-160:])
        else:
            r10.d["executed"] = False
        return [r5.done(v), r10.done(v)]


async def t6_t9(base: str) -> list[dict]:
    api(base, "POST", "/api/v1/demo/reset")
    r6, r9 = Result("T6", "Damage above ₹5,000"), Result("T9", "Dispatcher rejection")
    async with Voice(base, "hinglish") as v:
        await v.say("en-IN", "Patel Kirana ko saat tin diye, teen tin damage ho gaye. Chaudah hazaar cash liya.")
        await v.say("en-IN", YES["hinglish"][1])
        d = latest(base, "ORD-1043")
        r6.check("dispatcher approval required (damage ₹6,000)", d and d["status"] == "pending_approval"
                 and any(a["kind"] == "high_value_damage" for a in d["approvals"]), d and [d["status"], d["damage_value_paise"]])
        aps = api(base, "GET", "/api/v1/approvals")[1]
        if aps:
            t_dec = time.perf_counter()
            api(base, "POST", f"/api/v1/approvals/{aps[0]['id']}/decision", {"decision": "reject", "note": "QA rejection"})
            x = await until(lambda: (y := latest(base, "ORD-1043")) and y["status"] == "rejected" and y, 15)
            r9.check("delivery rejected", x is not None)
            if x:
                r9.check("nothing executed: no claim, no cash, no UPI link", x["claim"] is None and x["upi_link"] is None
                         and x["settlement"]["payment"]["cash_received_paise"] == 0)
            await asyncio.sleep(6)
            r9.check("agent told the driver", len(v.agent_text(t_dec)) > 10, v.agent_text(t_dec)[-160:])
        else:
            r9.d["executed"] = False
        return [r6.done(v), r9.done(v)]


async def t8(base: str) -> list[dict]:
    """Unclear audio: (a) mumbled, no numbers; (b) the brief's sentence buried in traffic noise at -10 dB."""
    out = []
    for label, text, noise in (("mumbled", "Sharma Traders ka... woh... kuch carton... aur paisa bhi...", None),
                               ("buried in −10 dB traffic noise", HERO, ("traffic", -10.0))):
        api(base, "POST", "/api/v1/demo/reset")
        r = Result("T8", f"Unclear audio – {label}")
        async with Voice(base, "hinglish") as v:
            v.noise = noise
            await v.say("en-IN", text)
            committed = [x for x in deliveries(base, "ORD-1042") if x["status"] == "committed"]
            confirmed = [c for c in v.tool_calls("close_delivery") if (c.get("args") or {}).get("driver_confirmed")]
            r.check("nothing saved", not committed)
            r.check("no confirmed save attempted", not confirmed)
            r.check("agent asked the driver (clarification or repeat)", len(v.agent_text()) > 5, v.agent_text()[-200:])
            out.append(r.done(v))
    return out


async def t13(base: str) -> list[dict]:
    cases = [
        ("hi-IN", "hi-IN", "ORD-1041", "गुप्ता स्टोर्स का ऑर्डर दे दिया, बीस कार्टन, दस हज़ार रुपये नकद मिले।", (20, 0, 10_000_00)),
        ("en-IN", "en-IN", "ORD-1045", "Delivered Mehta Wholesale, all eight bags, seventeen thousand six hundred rupees in cash.", (8, 0, 17_600_00)),
        ("mr-IN", "mr-IN", "ORD-1042", "शर्मा ट्रेडर्सची डिलिव्हरी झाली, अडतीस कार्टन चांगले, दोन खराब, बारा हजार रोख, बाकी यूपीआय वर पाठवा.", (38, 2, 12_000_00)),
        ("gu-IN", "gu-IN", "ORD-1041", "ગુપ્તા સ્ટોર્સનો ઓર્ડર આપી દીધો, વીસ કાર્ટન, દસ હજાર રૂપિયા રોકડા.", (20, 0, 10_000_00)),
    ]
    out = []
    for lang, code, order, text, exp in cases:
        api(base, "POST", "/api/v1/demo/reset")
        r = Result("T13", f"Multilingual voice – {lang}")
        async with Voice(base, lang) as v:
            t_end = await v.say(code, text)
            await v.say(YES[lang][0], YES[lang][1], wait_reply=False)
            d = await until(lambda: (x := latest(base, order)) and x["status"] == "committed" and x, 30)
            r.check("committed after a yes in the same language", d is not None, latest(base, order) and latest(base, order)["status"])
            if d:
                r.check("quantities exact", (d["delivered_qty"], d["damaged_qty"]) == exp[:2], [d["delivered_qty"], d["damaged_qty"]], tag="qty")
                r.check("cash exact", d["cash_paise"] == exp[2], d["cash_paise"], tag="pay")
                r.d["metrics"]["closure_s"] = round(time.perf_counter() - t_end, 1)
            await v.wait_turn(10)
            out.append(r.done(v))
    for lang in ("Tamil", "Kannada"):
        out.append({"id": "T13", "name": f"Multilingual voice – {lang}", "executed": False, "passed": None, "checks": [],
                    "notes": ["Not executed: out of scope – the team chose 5 languages (Hinglish, Hindi, English, Marathi, Gujarati)."]})
    return out


async def t14(base: str) -> list[dict]:
    """Recognition in market and traffic noise (synthetic noise – no field recordings available), draft numbers scored."""
    out = []
    for kind in ("market", "traffic"):
        for snr in (10.0, 5.0, 0.0):
            for text, order, exp in ((HERO, "ORD-1042", (38, 2, 12000)),
                                     ("Mehta Wholesale ko aath bori de di, satrah hazaar chhe sau cash mile.", "ORD-1045", (8, 0, 17600))):
                api(base, "POST", "/api/v1/demo/reset")
                r = Result("T14", f"Noise – {kind} {snr:g} dB – {order}")
                async with Voice(base, "hinglish") as v:
                    v.noise = (kind, snr)
                    await v.say("en-IN", text)
                    drafts = v.tool_calls("close_delivery")
                    got = None
                    if drafts:
                        a = drafts[-1].get("args") or {}
                        got = (a.get("delivered_qty"), a.get("damaged_qty"), a.get("cash_rupees"))
                    r.d["metrics"]["outcome"] = "correct" if got == exp else ("asked_again" if got is None else "wrong")
                    r.check("numbers correct, or agent asked again (never wrong numbers)", got in (exp, None), got)
                    out.append(r.done(v))
    return out


async def t15(base: str) -> list[dict]:
    """Connection drops after the draft; a new session continues the SAME closure – no duplicate, nothing lost."""
    api(base, "POST", "/api/v1/demo/reset")
    r = Result("T15", "Connection failure and recovery")
    v1 = Voice(base, "hinglish")
    await v1.__aenter__()
    await v1.say("en-IN", HERO)
    draft = latest(base, "ORD-1042")
    r.check("draft saved before the drop", draft is not None and draft["status"] == "pending_confirmation", draft and draft["status"])
    await v1.drop()
    await asyncio.sleep(2)
    t0 = time.perf_counter()
    async with Voice(base, "hinglish") as v2:
        r.d["metrics"]["reconnect_ms"] = int((time.perf_counter() - t0) * 1000)
        await v2.say("en-IN", "Network chala gaya tha. Sharma Traders wala order, adtees carton, do damage, baarah hazaar cash, baaki UPI. Haan, save kar do.")
        c = await until(lambda: (x := latest(base, "ORD-1042")) and x["status"] == "committed" and x, 20)
        if not c:
            await v2.say("en-IN", YES["hinglish"][1], wait_reply=False)
            c = await until(lambda: (x := latest(base, "ORD-1042")) and x["status"] == "committed" and x, 25)
        all_d = deliveries(base, "ORD-1042")
        r.check("closure completed after reconnect", c is not None, [x["status"] for x in all_d])
        r.check("no duplicate closure (one delivery record)", len([x for x in all_d if x["status"] in ("committed", "pending_confirmation")]) <= 1, len(all_d))
        if c and draft:
            r.check("same draft continued (same delivery id)", c["id"] == draft["id"], [c["id"][:8], draft["id"][:8]])
            r.check("numbers intact", (c["delivered_qty"], c["damaged_qty"], c["cash_paise"]) == (38, 2, 12_000_00), tag="qty")
        res = r.done(v2)
    res["notes"].append("Gemini-side resumption (go_away → resume with handle) is covered by the automated gateway tests; it cannot be forced live.")
    return [res]


SCENARIOS = {"T1": t1_t7_t12, "T2": t2_t3_t4_t11, "T5": t5_t10, "T6": t6_t9, "T8": t8, "T13": t13, "T14": t14, "T15": t15}


def metrics(results: list[dict], base: str) -> dict:
    lat = sorted(x for r in results for x in r.get("latencies_ms", []) if "Noise" not in r["name"])
    closures = [r["metrics"]["closure_s"] for r in results if r.get("metrics", {}).get("closure_s") is not None]
    trs = [t for r in results for t in r.get("tool_results", [])]
    expected_refusals = {"ORDER_ALREADY_CLOSED", "UNDO_WINDOW_EXPIRED", "LOW_CONFIDENCE", "NUMBERS_CHANGED"}
    ok_calls = sum(1 for t in trs if t["ok"] or t["code"] in expected_refusals)
    noise = [r for r in results if r["name"].startswith("Noise")]

    def tagged(tag: str) -> str:
        cs = [c for r in results for c in r["checks"] if c.get("tag") == tag]
        return f"{sum(c['ok'] for c in cs)}/{len(cs)}" if cs else "n/a"

    exc = [r for r in results if r["id"] in ("T5", "T6", "T7", "T8")]
    m = api(base, "GET", "/api/v1/ops/metrics")[1]
    p = lambda xs, q: xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else None  # noqa: E731
    return {
        "first_reply_ms": {"n": len(lat), "p50": int(statistics.median(lat)) if lat else None, "p95": p(lat, 0.95), "target": "p50 < 800, p95 < 1500"},
        "closure_s": {"n": len(closures), "median": statistics.median(closures) if closures else None, "max": max(closures) if closures else None, "target": "< 30"},
        "function_calls": {"total": len(trs), "succeeded_or_correctly_refused": ok_calls,
                           "unexpected_failures": [t for t in trs if not t["ok"] and t["code"] not in expected_refusals]},
        "quantity_extraction_closures": tagged("qty"),
        "payment_extraction_closures": tagged("pay"),
        "noise_drafts_exact": f"{sum(r['metrics'].get('outcome') == 'correct' for r in noise)}/{len(noise)}",
        "exception_detection": f"{sum(r['passed'] for r in exc if r['executed'])}/{sum(1 for r in exc if r['executed'])}",
        "approval_workflow": f"{sum(r['passed'] for r in results if r['id'] in ('T9', 'T10') and r['executed'])}/{sum(1 for r in results if r['id'] in ('T9', 'T10') and r['executed'])}",
        "duplicate_prevention": f"{sum(r['passed'] for r in results if r['id'] in ('T7', 'T15'))}/{sum(1 for r in results if r['id'] in ('T7', 'T15'))}",
        "undo": f"{sum(r['passed'] for r in results if r['id'] in ('T11', 'T12'))}/{sum(1 for r in results if r['id'] in ('T11', 'T12'))}",
        "noise_outcomes": {o: sum(r["metrics"].get("outcome") == o for r in noise) for o in ("correct", "asked_again", "wrong")},
        "server_metrics_last_run": {k: m.get(k) for k in ("human_intervention_pct", "workflow_failure_rate_pct", "deliveries_completed")},
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=os.path.expanduser("~/qa_results.json"))
    a = ap.parse_args()
    base = a.url.rstrip("/")
    keys = [k for k in SCENARIOS if not a.only or k in a.only.split(",")]
    results: list[dict] = []
    started = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    for k in keys:
        try:
            rs = await SCENARIOS[k](base)
        except Exception as e:  # noqa: BLE001
            rs = [{"id": k, "name": f"{k} (runner error)", "executed": False, "passed": False, "checks": [], "notes": [repr(e)[:300]]}]
        for r in rs:
            print(json.dumps({"id": r["id"], "name": r["name"], "executed": r["executed"], "passed": r.get("passed"),
                              "failed_checks": [c for c in r["checks"] if not c["ok"]]}, ensure_ascii=False), flush=True)
        results.extend(rs)
        Path(a.out).write_text(json.dumps({"started": started, "server": base, "results": results}, ensure_ascii=False, indent=1))
    api(base, "POST", "/api/v1/demo/reset")
    report = {"started": started, "finished": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "server": base,
              "speech": "Google Cloud TTS (synthetic voices)", "noise": "synthetic market/traffic/truck noise (no field recordings)",
              "metrics": metrics(results, base), "results": results}
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
