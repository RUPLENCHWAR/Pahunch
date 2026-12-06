"""Voice bench: first-reply latency and number accuracy in truck-cab noise, through the REAL /ws/driver endpoint.

Speech comes from Google Cloud Text-to-Speech (one voice per language); truck-cab noise is synthesised (diesel engine
harmonics + road rumble + cabin hiss + occasional horn) and mixed at a chosen signal-to-noise ratio. Each run resets
the demo data, speaks one delivery sentence, keeps the noise running (as in a real cab), and scores the numbers Gemini
puts into close_delivery. "asked again" (no draft, or a clarifying question) is counted as SAFE, not as correct.

Nothing is estimated: every number in the report is measured in this run. TTS speech is synthetic – stated in the report.

  python scripts/bench_voice.py --url https://<service> --snr clean,15,5,0 --out ~/bench_noise.json
  python scripts/bench_voice.py --url https://<service> --snr clean --repeat 3 --cases short --out ~/bench_latency.json
"""

import argparse
import asyncio
import json
import math
import os
import random
import statistics
import struct
import time
import urllib.request
from pathlib import Path

import websockets

RATE = 16_000
CHUNK_MS = 40
CACHE = Path(os.path.expanduser("~/pahunch-eval/audio"))

# (id, language, tts language code, sentence, expected delivered, damaged, cash ₹)
CASES = [
    ("hinglish_hero", "hinglish", "en-IN",
     "Sharma Traders ka order deliver ho gaya, chaalis carton... nahi nahi, adtees, do damage the. Baarah hazaar cash liya, baaki UPI pe bhejo.",
     38, 2, 12000),
    ("hindi_gupta", "hi-IN", "hi-IN", "गुप्ता स्टोर्स का ऑर्डर दे दिया, बीस कार्टन, दस हज़ार रुपये नकद मिले।", 20, 0, 10000),
    ("english_mehta", "en-IN", "en-IN", "Delivered Mehta Wholesale, all eight bags, seventeen thousand six hundred rupees in cash.", 8, 0, 17600),
    ("marathi_sharma", "mr-IN", "mr-IN", "शर्मा ट्रेडर्सची डिलिव्हरी झाली, अडतीस कार्टन चांगले, दोन खराब, बारा हजार रोख, बाकी यूपीआय वर पाठवा.", 38, 2, 12000),
    ("gujarati_gupta", "gu-IN", "gu-IN", "ગુપ્તા સ્ટોર્સનો ઓર્ડર આપી દીધો, વીસ કાર્ટન, દસ હજાર રૂપિયા રોકડા.", 20, 0, 10000),
    ("hinglish_mehta", "hinglish", "en-IN", "Mehta Wholesale ko aath bori de di, satrah hazaar chhe sau cash mile.", 8, 0, 17600),
]
SHORT = ["hinglish_hero", "english_mehta"]


# ---------------------------------------------------------------- audio
def tts(case_id: str, lang_code: str, text: str) -> bytes:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{case_id}.pcm"
    if f.exists():
        return f.read_bytes()
    from google.cloud import texttospeech as t

    client = t.TextToSpeechClient(client_options={"quota_project_id": os.environ.get("PAHUNCH_GCP_PROJECT", "pahunch-ai")})
    resp = client.synthesize_speech(
        input=t.SynthesisInput(text=text), voice=t.VoiceSelectionParams(language_code=lang_code),
        audio_config=t.AudioConfig(audio_encoding=t.AudioEncoding.LINEAR16, sample_rate_hertz=RATE))
    pcm = resp.audio_content[44:] if resp.audio_content[:4] == b"RIFF" else resp.audio_content
    f.write_bytes(pcm)
    return pcm


def samples(pcm: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2]))


def to_pcm(xs: list[float]) -> bytes:
    return struct.pack(f"<{len(xs)}h", *(max(-32768, min(32767, int(v))) for v in xs))


def truck_noise(n: int, seed: int) -> list[float]:
    """Diesel idle ~28 Hz with harmonics, slow RPM wobble, brown road rumble, cabin hiss, 0–2 horn bursts."""
    rnd = random.Random(seed)
    out, brown = [], 0.0
    horns = [(rnd.randint(0, max(1, n - RATE)), rnd.randint(RATE // 5, RATE // 2)) for _ in range(rnd.randint(0, 2))]
    for i in range(n):
        t = i / RATE
        f0 = 28 + 3 * math.sin(2 * math.pi * 0.3 * t)
        engine = sum(math.sin(2 * math.pi * f0 * k * t + k) / k for k in range(1, 7))
        brown = 0.995 * brown + rnd.gauss(0, 1) * 0.1
        hiss = rnd.gauss(0, 0.15)
        horn = sum(0.8 * math.sin(2 * math.pi * 420 * t) for s, d in horns if s <= i < s + d)
        out.append(engine + 3 * brown + hiss + horn)
    return out


def rms(xs: list[float]) -> float:
    return math.sqrt(sum(v * v for v in xs) / max(1, len(xs)))


def mix(speech: bytes, snr_db: float | None, seed: int, lead_s: float = 0.6, tail_s: float = 2.5) -> tuple[bytes, int]:
    """Returns (pcm, index of the last speech sample). Noise also runs before and after the speech, as in a cab."""
    s = samples(speech)
    lead, tail = int(lead_s * RATE), int(tail_s * RATE)
    total = lead + len(s) + tail
    sig = [0.0] * lead + [float(v) for v in s] + [0.0] * tail
    if snr_db is None:
        return to_pcm(sig), lead + len(s)
    noise = truck_noise(total, seed)
    gain = (rms([float(v) for v in s]) / (10 ** (snr_db / 20))) / max(rms(noise), 1e-9)
    return to_pcm([a + gain * b for a, b in zip(sig, noise)]), lead + len(s)


# ---------------------------------------------------------------- one run
def http(base: str, method: str, path: str) -> object:
    req = urllib.request.Request(base + path, method=method, headers={"Idempotency-Key": os.urandom(8).hex()})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


async def run_once(base: str, case: tuple, snr: float | None, seed: int) -> dict:
    cid, lang, lang_code, text, exp_d, exp_dmg, exp_cash = case
    http(base, "POST", "/api/v1/demo/reset")
    ravi = next(d for d in http(base, "GET", "/api/v1/drivers") if d["code"] == "D-101")
    pcm, speech_end = mix(tts(cid, lang_code, text), snr, seed)
    ws_url = base.replace("https://", "wss://").replace("http://", "ws://") + "/ws/driver"
    result = {"case": cid, "language": lang, "snr_db": "clean" if snr is None else snr, "expected": [exp_d, exp_dmg, exp_cash]}
    async with websockets.connect(ws_url, max_size=None, open_timeout=30) as ws:
        await ws.send(json.dumps({"type": "start", "driver_id": ravi["id"], "language": lang}))
        while True:
            m = json.loads(await asyncio.wait_for(ws.recv(), 30))
            if m.get("type") == "ready":
                result["model"] = m.get("model")
                break
        step = RATE * CHUNK_MS // 1000 * 2
        t_speech_end = None
        draft, heard, first_audio_client, server_latency = None, [], None, None

        async def reader() -> None:
            nonlocal draft, first_audio_client, server_latency
            async for raw in ws:
                if isinstance(raw, bytes):
                    if t_speech_end is not None and first_audio_client is None and time.perf_counter() > t_speech_end:
                        first_audio_client = int((time.perf_counter() - t_speech_end) * 1000)
                    continue
                m = json.loads(raw)
                if m.get("type") == "latency" and server_latency is None:
                    server_latency = m.get("first_audio_ms")
                elif m.get("type") == "transcript" and m.get("role") == "driver":
                    heard.append(m.get("text", ""))
                elif m.get("type") == "tool_call" and m.get("name") == "close_delivery" and draft is None:
                    draft = m.get("args") or {}
                    return

        task = asyncio.create_task(reader())
        for i in range(0, len(pcm), step):
            await ws.send(pcm[i:i + step])
            if t_speech_end is None and i + step >= speech_end * 2:
                t_speech_end = time.perf_counter()
            await asyncio.sleep(CHUNK_MS / 1000)
        try:
            await asyncio.wait_for(task, 25)
        except TimeoutError:
            task.cancel()
        with __import__("contextlib").suppress(Exception):
            await ws.send(json.dumps({"type": "stop"}))
    got = None if draft is None else [draft.get("delivered_qty"), draft.get("damaged_qty"), draft.get("cash_rupees")]
    result.update(got=got, heard="".join(heard)[:200], first_reply_server_ms=server_latency, first_reply_client_ms=first_audio_client,
                  outcome="correct" if got == result["expected"] else "asked_again" if got is None else "wrong")
    return result


def summarise(runs: list[dict]) -> dict:
    out: dict = {}
    for snr in dict.fromkeys(r["snr_db"] for r in runs):
        rs = [r for r in runs if r["snr_db"] == snr]
        # Latency only from clean runs: in noise the server's "last voiced frame" includes engine noise, so it is not a fair clock.
        lat = sorted(r["first_reply_server_ms"] for r in rs if r["first_reply_server_ms"] is not None) if snr == "clean" else []
        cl = sorted(r.get("first_reply_client_ms") for r in rs if r.get("first_reply_client_ms") is not None)
        out[str(snr)] = {
            "runs": len(rs), "correct": sum(r["outcome"] == "correct" for r in rs),
            "asked_again": sum(r["outcome"] == "asked_again" for r in rs), "wrong": sum(r["outcome"] == "wrong" for r in rs),
            "first_reply_p50_ms": int(statistics.median(lat)) if lat else None,
            "first_reply_p90_ms": lat[min(len(lat) - 1, int(round(0.9 * (len(lat) - 1))))] if lat else None,
            "client_speech_end_to_reply_p50_ms": int(statistics.median(cl)) if cl else None,
        }
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--snr", default="clean,15,5,0")
    ap.add_argument("--cases", default="all")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out", default=os.path.expanduser("~/bench_voice.json"))
    a = ap.parse_args()
    base = a.url.rstrip("/")
    cases = CASES if a.cases == "all" else [c for c in CASES if c[0] in (SHORT if a.cases == "short" else a.cases.split(","))]
    snrs = [None if s == "clean" else float(s) for s in a.snr.split(",")]
    runs = []
    for rep in range(a.repeat):
        for snr in snrs:
            for i, c in enumerate(cases):
                try:
                    r = await run_once(base, c, snr, seed=1000 * rep + i)
                except Exception as e:  # noqa: BLE001
                    r = {"case": c[0], "snr_db": "clean" if snr is None else snr, "outcome": "error", "error": repr(e)[:200],
                         "first_reply_server_ms": None}
                runs.append(r)
                print(json.dumps(r, ensure_ascii=False), flush=True)
    report = {"server": base, "measured_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "speech": "Google Cloud TTS (synthetic voices)",
              "noise": "synthetic truck cab: engine harmonics + road rumble + hiss + horn", "summary": summarise(runs), "runs": runs}
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    asyncio.run(main())
