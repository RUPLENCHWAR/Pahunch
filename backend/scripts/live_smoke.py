"""Smoke test of /ws/driver against the REAL Gemini Live API (run where Google is reachable, e.g. Cloud Shell).

Sends typed turns (not audio) through the full path: gateway → Gemini Live → tool calls → services → DB.
Prints every message so the result can be read as-is. Measured numbers only.

    python scripts/live_smoke.py ws://127.0.0.1:8080
"""

import asyncio
import json
import sys
import time

import websockets

BASE = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8080"
TURNS = [
    "Sharma ji ka order — 40 cartons... nahi nahi, 38 cartons diye, 2 damaged, 15000 cash mila, baaki UPI pe bhejo.",
    "haan, sahi hai",
]


async def main() -> None:
    import urllib.request

    http = BASE.replace("ws://", "http://").replace("wss://", "https://")
    drivers = json.load(urllib.request.urlopen(http + "/api/v1/drivers"))
    ravi = next(d for d in drivers if d["code"] == "D-101")
    async with websockets.connect(BASE + "/ws/driver", max_size=None) as ws:
        await ws.send(json.dumps({"type": "start", "driver_id": ravi["id"], "language": "hinglish"}))
        print("<", await ws.recv())
        for turn in TURNS:
            print(f"\n> {turn}")
            await ws.send(json.dumps({"type": "text", "text": turn}))
            t0, first, audio, done = time.perf_counter(), None, 0, 0
            while True:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=25)
                except TimeoutError:
                    print("  (no more messages for 25 s)")
                    break
                if isinstance(msg, bytes):
                    audio += len(msg)
                    first = first or time.perf_counter() - t0
                    continue
                m = json.loads(msg)
                if m["type"] == "transcript" and m["role"] == "agent":
                    print(m["text"], end="", flush=True)
                elif m["type"] in ("tool_call", "tool_result", "latency", "error", "delivery", "reconnecting"):
                    short = {k: v for k, v in m.items() if k not in ("result",)}
                    if m["type"] == "tool_result":
                        r = m.get("result") or {}
                        short["summary"] = {k: r.get(k) for k in ("ok", "code", "status", "delivered", "damaged", "cash", "upi", "read_back", "message") if r.get(k) is not None}
                    print("\n  ", json.dumps(short, ensure_ascii=False)[:600])
                elif m["type"] == "turn_complete":
                    done += 1
                    # a turn with tool calls produces several model turns; stop when nothing is pending
                    try:
                        nxt = await asyncio.wait_for(ws.recv(), timeout=4)
                    except TimeoutError:
                        break
                    if isinstance(nxt, bytes):
                        audio += len(nxt)
                        continue
                    m2 = json.loads(nxt)
                    print("\n  ", json.dumps({k: v for k, v in m2.items() if k != "result"}, ensure_ascii=False)[:400])
            print(f"\n  measured: first reply audio {first * 1000 if first else -1:.0f} ms after sending text; "
                  f"{audio} bytes audio ({audio / 48000:.1f} s); {done} model turn(s)")
        await ws.send(json.dumps({"type": "stop"}))
        try:
            while True:
                m = await asyncio.wait_for(ws.recv(), timeout=5)
                if isinstance(m, str) and '"closed"' in m:
                    print("<", m)
                    break
        except Exception:
            pass


asyncio.run(main())
