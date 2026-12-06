"""Phase 9 – the judges' 14-step demo, run end to end against the LIVE deployment with real Gemini Live.

    python scripts/demo_check.py --url https://<service> [--out ~/demo_check.json] [--audio-dir DIR]

What it does (nothing is faked – every check reads the live API):
  reset (final_demo) → Sharma Traders is the active order → the driver speaks the Hinglish sentence through the real
  /ws/driver voice socket (Text-to-Speech audio, 16 kHz, real time) → read-back → "haan" → short-payment approval
  reaches the dispatcher → dispatcher approves over REST → agent resumes and tells the driver → undo within 60 s by
  voice → the ops timeline holds every step.

It also saves the whole conversation (driver + agent voices on one track) as a WAV file: the backup demonstration
if the microphone or network fails on stage. The driver lines are also saved one by one so they can be played aloud
into the Voice Lab microphone.
"""

from __future__ import annotations

import argparse
import array
import asyncio
import json
import os
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qa_e2e as qa  # noqa: E402  (reuses the tested Voice client and helpers)

HERO = ("Sharma Traders ka order deliver ho gaya, chaalis carton... nahi nahi, adtees, do damage the. "
        "Baarah hazaar cash liya, paanch hazaar UPI pe bhejo, baaki do hazaar kal denge.")
YES = "Haan, sahi hai."
UNDO = "Arre ruko, galti ho gayi, undo karo."
LINES = [("1_hero_hinglish", HERO), ("2_haan", YES), ("3_undo", UNDO)]
OUT_RATE = 24_000


def up24(pcm16k: bytes) -> array.array:
    """16 kHz → 24 kHz (linear interpolation) so both voices share one track."""
    s = array.array("h", pcm16k)
    n = len(s) * 3 // 2
    out = array.array("h", bytes(2 * n))
    for i in range(n):
        x = i * 2 / 3
        a = int(x)
        b = min(a + 1, len(s) - 1)
        out[i] = int(s[a] + (s[b] - s[a]) * (x - a))
    return out


class RecordingVoice(qa.Voice):
    """The QA voice client, plus a recording of both sides of the conversation."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.t_start = time.perf_counter()
        self.track: list[tuple[float, array.array]] = []

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                now = time.perf_counter()
                if isinstance(raw, bytes):
                    self.msgs.append((now, {"type": "_audio"}))
                    self.track.append((now - self.t_start, array.array("h", raw)))
                else:
                    self.msgs.append((now, json.loads(raw)))
        except Exception:  # noqa: BLE001 – socket closed
            pass

    async def say(self, lang_code: str, text: str, wait_reply: bool = True, timeout: float = 30) -> float:
        self.track.append((time.perf_counter() - self.t_start, up24(qa.say_pcm(lang_code, text))))
        return await super().say(lang_code, text, wait_reply, timeout)

    def save(self, path: Path) -> float:
        # agent audio arrives in bursts faster than real time: lay each chunk after the previous one of the same burst
        end = 0
        placed: list[tuple[int, array.array]] = []
        for t, pcm in sorted(self.track, key=lambda x: x[0]):
            start = max(int(t * OUT_RATE), end if len(pcm) < OUT_RATE else int(t * OUT_RATE))
            placed.append((start, pcm))
            end = start + len(pcm)
        total = max((s + len(p) for s, p in placed), default=0)
        mix = array.array("i", bytes(4 * total))
        for s, p in placed:
            for k, v in enumerate(p):
                mix[s + k] += v
        out = array.array("h", (max(-32768, min(32767, v)) for v in mix))
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(OUT_RATE)
            w.writeframes(out.tobytes())
        return total / OUT_RATE


INDEX = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pahunch – backup demo audio</title><body style="font-family:system-ui;max-width:640px;margin:24px auto;padding:0 16px">
<h2>Pahunch – backup demo audio</h2>
<p>Use these if the microphone or the network fails on stage. Driver lines: play them aloud next to the phone running
the Voice Lab, one by one, and wait for the agent each time. The full conversation is a real recorded run of the demo
(driver voice is Text-to-Speech; the agent voice is Gemini Live).</p>
{items}</body>"""


def write_index(audio_dir: Path) -> None:
    items = []
    for f in sorted(audio_dir.glob("*.wav")):
        label = dict((f"driver_{n}.wav", t) for n, t in LINES).get(f.name, "Full recorded conversation (driver + agent)")
        items.append(f'<p><b>{f.name}</b><br><small>{label}</small><br><audio controls preload="none" src="{f.name}"></audio></p>')
    (audio_dir / "index.html").write_text(INDEX.format(items="\n".join(items)), encoding="utf-8")


def save_lines(audio_dir: Path) -> None:
    for name, text in LINES:
        with wave.open(str(audio_dir / f"driver_{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16_000)
            w.writeframes(qa.say_pcm("en-IN", text))
    write_index(audio_dir)


async def run(base: str, audio_dir: Path | None) -> dict:
    steps: list[dict] = []

    def step(n: int, name: str, ok: bool, detail: object = "") -> None:
        steps.append({"step": n, "name": name, "passed": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {n:>2}. {name}  {detail if not ok else ''}", flush=True)

    t_begin = time.perf_counter()
    code, msg = qa.api(base, "POST", "/api/v1/demo/reset?scenario=final_demo")
    ravi = next(d for d in qa.api(base, "GET", "/api/v1/drivers")[1] if d["code"] == "D-101")
    step(1, "Driver Ravi opens Pahunch (driver + route load)", code == 200 and ravi["name"].startswith("Ravi"), [code, msg])
    route = qa.api(base, "GET", f"/api/v1/drivers/{ravi['id']}/route")[1]
    active = next((s for s in route["stops"] if s["status"] == "assigned"), None)
    step(2, "Active order is Sharma Traders", active and active["order_code"] == "ORD-1042", active and active["customer_name"])
    seq0 = max([e["seq"] for e in qa.api(base, "GET", "/api/v1/ops/events?newest_first=true&limit=1")[1]] or [0])

    async with RecordingVoice(base, "hinglish") as v:
        t_say = await v.say("en-IN", HERO, timeout=40)
        step(3, "Ravi speaks in Hinglish (real Gemini Live session)", bool(v.agent_text(t_say)), v.agent_text(t_say)[-200:])
        d = qa.latest(base, "ORD-1042")
        drafts = [c.get("args") or {} for c in v.tool_calls("close_delivery")]
        step(4, "40 corrected to 38 (no draft ever used 40)", d and d["delivered_qty"] == 38
             and all(a.get("delivered_qty") != 40 for a in drafts), d and d["delivered_qty"])
        step(5, "Two damaged cartons understood", d and d["damaged_qty"] == 2, d and d["damaged_qty"])
        step(6, "Cash ₹12,000 captured", d and d["cash_paise"] == 12_000_00, d and d["cash_paise"])
        step(7, "UPI link amount ₹5,000 from the corrected bill (38 × ₹500 = ₹19,000)", d and d["upi_paise"] == 5_000_00
             and d["due_paise"] == 19_000_00, d and [d["upi_paise"], d["due_paise"]])
        step(8, "Damage claim ₹1,000 prepared", d and d["damage_value_paise"] == 1_000_00, d and d["damage_value_paise"])
        await v.say("en-IN", YES, timeout=30)
        d = qa.latest(base, "ORD-1042")
        aps = [a for a in qa.api(base, "GET", "/api/v1/approvals")[1] if a.get("status") == "pending"]
        step(9, "Short payment ₹2,000 sent to the dispatcher", d and d["status"] == "pending_approval" and d["short_paise"] == 2_000_00
             and any(a["kind"] == "short_payment" for a in aps), d and [d["status"], d["short_paise"], [a["kind"] for a in aps]])
        if aps:
            t_dec = time.perf_counter()
            c, _ = qa.api(base, "POST", f"/api/v1/approvals/{aps[0]['id']}/decision",
                          {"decision": "approve", "note": "Regular customer, ₹2,000 tomorrow is fine"})
            step(10, "Dispatcher approves", c == 200, c)
            done = await qa.until(lambda: (x := qa.latest(base, "ORD-1042")) and x["status"] == "committed" and x, 25)
            committed = [x for x in qa.deliveries(base, "ORD-1042") if x["status"] == "committed"]
            step(11, "Agent resumes: saved exactly once (cash, UPI link, claim)", done is not None and len(committed) == 1
                 and done["upi_link"] and done["upi_link"]["amount_paise"] == 5_000_00 and done["claim"]
                 and done["claim"]["amount_paise"] == 1_000_00, done and [done["status"], bool(done["upi_link"]), bool(done["claim"])])
            await asyncio.sleep(8)
            spoken = v.agent_text(t_dec)
            step(12, "Driver hears the spoken confirmation (unprompted)", len(spoken) > 15, spoken[-220:])
            left = done and done.get("undo_seconds_left")
            t_undo = await v.say("en-IN", UNDO, timeout=30)
            u = await qa.until(lambda: (x := qa.latest(base, "ORD-1042")) and x["status"] == "undone" and x, 15)
            step(13, "60-second undo by voice", u is not None and (left or 0) > 0, [left, u and u["status"], v.agent_text(t_undo)[-160:]])
        else:
            for n, name in ((10, "Dispatcher approves"), (11, "Agent resumes"), (12, "Spoken confirmation"), (13, "Undo")):
                step(n, name, False, "no pending approval")
        await asyncio.sleep(2)
        recording = None
        if audio_dir:
            recording = v.save(audio_dir / "backup_full_conversation.wav")

    evs = qa.api(base, "GET", f"/api/v1/ops/events?after_seq={seq0}&limit=500")[1]
    types = [e["type"] for e in evs]
    need = ["session_started", "intent_understood", "order_retrieved", "delivery_record_created",
            "approval_requested", "approval_granted", "cash_logged", "upi_link_generated",
            "damage_claim_created", "delivery_confirmed", "undo_requested", "undo_completed"]
    missing = [t for t in need if t not in types]
    step(14, "Dispatcher timeline shows every step", not missing, {"missing": missing, "events": len(types)})

    return {"url": base, "steps": steps, "passed": sum(s["passed"] for s in steps), "total": len(steps),
            "duration_s": round(time.perf_counter() - t_begin, 1), "event_types": types,
            "first_reply_ms": v.latencies(), "backup_recording_s": recording and round(recording, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default=os.path.expanduser("~/demo_check.json"))
    ap.add_argument("--audio-dir", default="")
    ap.add_argument("--lines-only", action="store_true", help="only write the driver lines as WAV files")
    a = ap.parse_args()
    audio_dir = Path(a.audio_dir) if a.audio_dir else None
    if audio_dir:
        audio_dir.mkdir(parents=True, exist_ok=True)
        save_lines(audio_dir)
    if a.lines_only:
        return
    res = asyncio.run(run(a.url.rstrip("/"), audio_dir))
    if audio_dir:
        write_index(audio_dir)
    Path(a.out).write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print(f"\n{res['passed']}/{res['total']} steps passed in {res['duration_s']} s; first replies {res['first_reply_ms']} ms")


if __name__ == "__main__":
    main()
