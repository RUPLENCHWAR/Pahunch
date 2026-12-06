"""End-to-end UI walkthrough of both apps against the real backend. Saves a screenshot per screen."""

import json
import os
import sys
import urllib.request

from playwright.sync_api import expect, sync_playwright

OUT = "/tmp/shots"
os.makedirs(OUT, exist_ok=True)
DRIVER = "http://localhost:4174"
CONSOLE = "http://localhost:4173"
log: list[str] = []
errors: list[str] = []


def shot(page, name):
    page.screenshot(path=f"{OUT}/{name}.png", full_page=False)
    log.append(f"OK  {name}")


def watch(page, label):
    page.on("console", lambda m: errors.append(f"[{label}] {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"[{label}] pageerror {e}"))


def voice_flow(d, expect_summary_text):
    d.get_by_role("button", name="Tap and speak").click()
    d.wait_for_timeout(600)
    return expect_summary_text


# Start from a fresh demo day so the walkthrough can be repeated.
API = os.environ.get("PAHUNCH_API", "http://localhost:8000")
with urllib.request.urlopen(urllib.request.Request(f"{API}/api/v1/demo/reset", method="POST")) as r:
    assert json.load(r)["ok"] is True

with sync_playwright() as p:
    b = p.chromium.launch()
    d = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    c = b.new_page(viewport={"width": 1440, "height": 900})
    watch(d, "driver")
    watch(c, "console")

    # ---------------- Driver: hero scenario (Sharma Traders) ----------------
    d.goto(DRIVER)
    expect(d.get_by_text("Ravi Kumar")).to_be_visible(timeout=15000)
    expect(d.get_by_text("MP 09 GH 4521 ", exact=False)).to_be_visible()
    # language check: exactly the five languages
    for lang in ["Hinglish", "Hindi", "English", "Marathi", "Gujarati"]:
        expect(d.get_by_role("radio", name=lang)).to_be_visible()
    assert d.get_by_role("radio").count() == 5, "expected exactly 5 language options"
    shot(d, "d1_home")

    # Gupta (stop 1) first so Sharma becomes the active delivery? Keep order: active = Gupta. Open Sharma from the list.
    d.get_by_role("button", name="Stop 2, Sharma Traders, To deliver").click()
    expect(d.get_by_text("Expected payment")).to_be_visible()
    expect(d.get_by_text("₹20,000")).to_be_visible()
    shot(d, "d2_active_delivery")

    d.get_by_role("button", name="Close with voice").click()
    expect(d.get_by_role("button", name="Tap and speak")).to_be_visible()
    shot(d, "d3_voice_idle")

    d.get_by_role("button", name="Tap and speak").click()
    d.wait_for_timeout(700)
    shot(d, "d4_listening")

    expect(d.get_by_text("Correction understood: 40 → 38")).to_be_visible(timeout=10000)
    shot(d, "d5_transcript_correction")

    expect(d.get_by_role("button", name="Review delivery summary")).to_be_visible(timeout=15000)
    expect(d.get_by_text("₹7,000 ka UPI link", exact=False).first).to_be_visible()
    shot(d, "d5b_agent_reply")

    d.get_by_role("button", name="Review delivery summary").click()
    expect(d.get_by_text("Ready to save")).to_be_visible()
    expect(d.get_by_text("38 of 40")).to_be_visible()
    expect(d.get_by_text("No approval needed", exact=False)).to_be_visible()
    shot(d, "d6_summary")

    d.get_by_role("button", name="Looks right – continue").click()
    expect(d.get_by_role("button", name="Haan, save")).to_be_visible()
    shot(d, "d7_confirm")

    d.get_by_role("button", name="Haan, save").click()
    expect(d.get_by_text("Delivery saved", exact=False).first).to_be_visible(timeout=10000)
    expect(d.get_by_role("button", name="Undo", exact=False)).to_be_enabled()
    import re as _re
    secs = int(_re.search(r"\((\d+)s\)", d.get_by_role("button", name="Undo", exact=False).inner_text()).group(1))
    assert 55 <= secs <= 60, f"undo countdown shows {secs}s"
    log.append(f"OK  undo countdown starts at {secs}s (≤ 60)")
    shot(d, "d7b_saved_with_undo")

    d.get_by_role("button", name="Done").click()
    expect(d.get_by_text("Delivery closed")).to_be_visible()
    shot(d, "d8_final")

    # Phase 2: claims service – attach the (demo) damage photo from the driver app
    d.get_by_role("button", name="Attach damage photo (demo)").click()
    expect(d.get_by_text("Damage photo attached", exact=False)).to_be_visible(timeout=15000)
    shot(d, "d9_photo_attached")

    # ---------------- Console: overview + delivery detail after the hero ----------------
    c.goto(CONSOLE)
    expect(c.get_by_text("Live", exact=True)).to_be_visible(timeout=10000)
    expect(c.get_by_text("Delivery ORD-1042 saved").first).to_be_visible(timeout=10000)
    shot(c, "c1_overview")

    # ---------------- Driver: create three exceptions ----------------
    d.get_by_role("button", name="Next stop", exact=False).click()
    expect(d.get_by_text("Ravi Kumar")).to_be_visible()
    expect(c.get_by_text("Agent session ended").first).to_be_visible(timeout=10000)  # session closed when leaving the stop

    def run_stop(button_name):
        d.get_by_role("button", name=button_name).click()
        d.get_by_role("button", name="Close with voice", exact=False).or_(d.get_by_role("button", name="Close again", exact=False)).click()
        d.get_by_role("button", name="Tap and speak").click()
        expect(d.get_by_role("button", name="Review delivery summary")).to_be_visible(timeout=15000)
        d.get_by_role("button", name="Review delivery summary").click()

    def back_home():
        for _ in range(4):
            if d.get_by_text("Today's route", exact=False).count():
                return
            d.get_by_role("button", name="Back").click()
            d.wait_for_timeout(200)

    run_stop("Stop 3, Patel Kirana, To deliver")            # damage 3 × ₹2,000 = ₹6,000 → approval
    expect(d.get_by_text("Waiting for dispatcher")).to_be_visible()
    shot(d, "d6b_summary_waiting_damage")
    back_home()
    run_stop("Stop 4, Joshi Medical, To deliver")           # short ₹2,500 → approval
    expect(d.get_by_text("Waiting for dispatcher")).to_be_visible()
    back_home()
    run_stop("Stop 2, Sharma Traders, Partly delivered")           # closing again → duplicate
    expect(d.get_by_text("Possible duplicate").first).to_be_visible()
    shot(d, "d6c_summary_waiting_duplicate")

    # ---------------- Console: approvals queue with all three card types ----------------
    c.get_by_role("link", name="Approvals").click()
    expect(c.get_by_text("Short by").first).to_be_visible(timeout=10000)
    expect(c.get_by_text("Claim value").first).to_be_visible()
    expect(c.get_by_text("Approve only if this is a genuine second delivery", exact=False)).to_be_visible()
    shot(c, "c2_approvals_queue")
    c.locator("article.approval-short_payment").screenshot(path=f"{OUT}/c3_short_payment_card.png"); log.append("OK  c3_short_payment_card")
    c.locator("article.approval-high_value_damage").screenshot(path=f"{OUT}/c4_damage_card.png"); log.append("OK  c4_damage_card")
    c.locator("article.approval-duplicate_order").screenshot(path=f"{OUT}/c5_duplicate_card.png"); log.append("OK  c5_duplicate_card")

    # Dispatcher approves the duplicate → the waiting driver screen resumes on its own.
    dup = c.locator("article.approval-duplicate_order")
    dup.get_by_placeholder("Note for the driver (optional)").fill("Re-delivery confirmed by phone")
    dup.get_by_role("button", name="Approve").click()
    expect(d.get_by_text("Approved by dispatcher")).to_be_visible(timeout=10000)
    shot(d, "d6d_driver_resumed_after_approval")

    # Driver saves, then undoes within 60 s.
    d.get_by_role("button", name="Looks right – continue").click()
    d.get_by_role("button", name="Haan, save").click()
    expect(d.get_by_role("button", name="Undo", exact=False)).to_be_enabled(timeout=10000)
    d.get_by_role("button", name="Undo", exact=False).click()
    expect(d.get_by_text("Every entry was reversed", exact=False)).to_be_visible(timeout=10000)
    shot(d, "d8b_final_undone")

    # Approve the short payment, reject the damage.
    c.locator("article.approval-short_payment").get_by_role("button", name="Approve").click()
    expect(c.locator("article.approval-short_payment")).to_have_count(0, timeout=10000)
    c.locator("article.approval-high_value_damage").get_by_role("button", name="Reject").click()
    expect(c.get_by_text("Queue is clear")).to_be_visible(timeout=10000)
    shot(c, "c2b_approvals_cleared")

    # ---------------- Console: delivery detail, simulate UPI payment ----------------
    c.get_by_role("link", name="Delivery history").click()
    expect(c.get_by_role("cell", name="ORD-1042").first).to_be_visible(timeout=10000)
    shot(c, "c8_history")
    c.locator("tr", has_text="Saved").filter(has_text="Sharma Traders").first.click()
    expect(c.get_by_role("button", name="Simulate customer payment")).to_be_visible(timeout=10000)
    c.get_by_role("button", name="Simulate customer payment").click()
    expect(c.get_by_text("paid", exact=True).first).to_be_visible(timeout=10000)
    expect(c.get_by_role("img", name="Damage photo for ORD-1042")).to_be_visible()
    expect(c.get_by_text("Agent session")).to_be_visible()
    expect(c.get_by_text("propose_delivery").first).to_be_visible()
    expect(c.get_by_role("heading", name="Payments")).to_be_visible()
    c.wait_for_function("() => [...document.images].every(i => i.complete && i.naturalWidth > 0)")
    shot(c, "c6_delivery_detail")
    c.mouse.wheel(0, 900)
    c.wait_for_timeout(300)
    shot(c, "c6b_delivery_detail_lower")

    c.get_by_role("link", name="Live timeline").click()
    expect(c.get_by_text("Audit chain intact", exact=False)).to_be_visible(timeout=10000)
    shot(c, "c7_timeline")
    c.get_by_role("link", name="Cash reconciliation").click()
    expect(c.get_by_text("By driver")).to_be_visible()
    shot(c, "c9_reconciliation")
    # Phase 2: ledger service – freeze Ravi's day into a reconciliation record
    c.locator("tr", has_text="Ravi Kumar").get_by_role("button", name="Close day").click()
    expect(c.get_by_text("Closed ✓")).to_be_visible(timeout=10000)
    shot(c, "c9b_day_closed")

    # Phase 2: policy service – question in Marathi, answer with source
    c.get_by_role("link", name="Company policies").click()
    expect(c.get_by_text("Accepting cheques").first).to_be_visible(timeout=10000)
    c.get_by_label("Language").select_option(label="Marathi")
    c.get_by_role("button", name="Ask").click()
    expect(c.get_by_text("Cash and Payment Handling SOP v3.2, §4.1").first).to_be_visible(timeout=10000)
    shot(c, "c12_policies")
    c.get_by_role("link", name="Metrics").click()
    expect(c.get_by_text("Not measured yet")).to_be_visible()
    shot(c, "c10_metrics")
    c.get_by_role("link", name="Overview").click()
    c.wait_for_timeout(800)
    shot(c, "c1b_overview_after")

    # Responsive check: console on a tablet-width screen.
    c.set_viewport_size({"width": 820, "height": 1000})
    c.wait_for_timeout(300)
    shot(c, "c11_console_tablet")
    b.close()

print("\n".join(log))
print("console errors:", errors if errors else "none")
sys.exit(1 if errors else 0)
