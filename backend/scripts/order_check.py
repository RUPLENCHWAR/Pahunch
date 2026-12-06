"""Phase 10 live check: the dispatcher adds an order for the team's shop, it appears on the route, and the driver
closes it by voice with real Gemini Live (owner name "Kaushal ji" → Madhuban Traders).

    python scripts/order_check.py --url https://<service>
"""
import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qa_e2e as qa  # noqa: E402


async def run(base: str) -> int:
    ok = 0
    def check(name, cond, detail=""):
        nonlocal ok
        ok += bool(cond)
        print(f"{'PASS' if cond else 'FAIL'}  {name}  {'' if cond else detail}", flush=True)
    qa.api(base, "POST", "/api/v1/demo/reset?scenario=final_demo")
    ravi = next(d for d in qa.api(base, "GET", "/api/v1/drivers")[1] if d["code"] == "D-101")
    cust = {c["name"]: c for c in qa.api(base, "GET", "/api/v1/customers")[1]}
    check("team shops exist (Madhuban Traders / Kaushal, Shyam Traders / Rohan)", "Madhuban Traders" in cust and "Shyam Traders" in cust)
    code, o = qa.api(base, "POST", "/api/v1/orders", {"customer_id": cust["Madhuban Traders"]["id"], "driver_id": ravi["id"], "sku": "ATTA10", "qty": 12})
    check("dispatcher creates order (201)", code == 201, [code, o])
    stops = qa.api(base, "GET", f"/api/v1/drivers/{ravi['id']}/route")[1]["stops"]
    check("order is on Ravi's route right away", any(s["order_code"] == o.get("code") for s in stops), [s["order_code"] for s in stops])
    async with qa.Voice(base, "hinglish") as v:
        t = await v.say("en-IN", "Kaushal ji ka order de diya, Madhuban Traders, baarah carton wala, sab theek. Chhe hazaar cash mil gaya.", timeout=40)
        print("agent:", v.agent_text(t)[-200:])
        await v.say("en-IN", "Haan, sahi hai.", timeout=30)
        d = await qa.until(lambda: (x := qa.latest(base, o["code"])) and x["status"] == "committed" and x, 20)
        check("closed by voice: 12 cartons, ₹6,000 cash, committed once",
              d and (d["delivered_qty"], d["damaged_qty"], d["cash_paise"]) == (12, 0, 6_000_00), d and [d["status"], d["delivered_qty"], d["cash_paise"]])
        print("first replies ms:", v.latencies())
        t = await v.say("en-IN", "Rohan ji ka order, Shyam Traders, chhe tin diye, sab theek. Chhe hazaar cash liya, baaki chhe hazaar UPI se mil gaya.", timeout=40)
        print("agent:", v.agent_text(t)[-200:])
        await v.say("en-IN", "Haan, sahi hai.", timeout=30)
        s2 = await qa.until(lambda: (x := qa.latest(base, "ORD-1052")) and x["status"] == "committed" and x, 20)
        check("'UPI se mil gaya' = collected at the shop (not a pending link)",
              s2 and s2["upi_mode"] == "at_shop" and s2["upi_paise"] == 6_000_00 and s2["settlement"]["payment"]["upi_pending_paise"] - s2["settlement"]["payment"]["upi_reported_paise"] == 0,
              s2 and [s2["status"], s2["upi_mode"], s2["upi_paise"], bool(s2["upi_link"])])
    # Language lock: driver Sana chose Marathi – the agent must answer in Marathi, not Hinglish
    async with qa.Voice(base, "mr-IN") as v3:
        t = await v3.say("mr-IN", "मला एक ऑर्डर डिलिव्हर करायची आहे.", timeout=30)
        t2 = await v3.say("mr-IN", "पटेल किराणा.", timeout=30)
        said = v3.agent_text(t)
        print("agent (mr):", said[-200:])
        import re
        marathi = bool(re.search(r"आहे|का\?|बरोबर|सांगा|किती|झाल|केल|हो,|ऑर्डर", said))
        hinglish = bool(re.search(r"\b(hai|bataiye|kitni|kya)\b", said, re.I))
        check("chosen language Marathi is used (not Hinglish)", marathi and not hinglish, said[-160:])
    print(f"\n{ok}/6 checks passed")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--url", required=True)
    asyncio.run(run(ap.parse_args().url.rstrip("/")))
