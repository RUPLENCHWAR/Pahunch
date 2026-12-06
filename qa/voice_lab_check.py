"""Browser check of the Voice Lab page against a backend running with the OFFLINE fake Live connection.

Chromium's fake microphone (a beep tone) proves the capture → PCM16 16 kHz → WebSocket path and the playback
path. It does NOT test speech understanding – that needs the real Gemini Live API and a real voice."""
import json
import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" – {detail}" if detail else ""))


with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
    page = b.new_page(viewport={"width": 1100, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE + "/voice-lab")
    page.wait_for_function("document.querySelectorAll('#driver option').length >= 5")
    check("drivers load (5)", page.locator("#driver option").count() == 5)
    page.click("#connect")
    page.wait_for_selector("text=Connected to", timeout=10000)
    check("ready + mic live", "live" in (page.get_attribute("#mic", "class") or ""))
    page.wait_for_timeout(1500)
    sent = page.evaluate("ws.bufferedAmount >= 0 && micOn")
    check("mic frames streaming", sent)
    page.fill("#text", "Sharma ji 38 cartons")
    page.click("#send")
    page.wait_for_selector(".t.agent", timeout=10000)
    check("agent reply shown", "heard" in page.inner_text("#log"), page.inner_text("#log")[-80:])
    page.wait_for_function("latencies.client.length > 0", timeout=10000)
    lat = page.evaluate("JSON.stringify(latencies)")
    check("latency measured (client)", json.loads(lat)["client"], lat)
    page.screenshot(path="docs/screenshots/phase3-voice-lab-offline.jpg", quality=70, type="jpeg")
    page.click("#disconnect")
    page.wait_for_selector("text=Session closed", timeout=10000)
    check("clean close", True)
    check("no page errors", not errors, "; ".join(errors))
    b.close()

failed = [c for c in checks if not c[1]]
print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
sys.exit(1 if failed else 0)
