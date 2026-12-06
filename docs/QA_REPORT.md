# Pahunch – Phase 8 QA Report

**Team:** BUG BUSTERS · **Team leader:** Rohan Uplenchwar · **Hackathon:** Build with Gemini
**Date of runs:** 5–6 December 2026 · **System under test:** the live Cloud Run deployment (`pahunch`, us-central1) with Cloud SQL Postgres, Gemini Live (`gemini-3.8-live`, Vertex AI) and the Gemini vision check (`gemini-3.8-flash`, global endpoint).

**Rule we followed:** a test is marked **PASS** only if it was executed against the system and its checks held. Tests that did not run are marked **NOT EXECUTED**, and failures are reported with their root cause.

---

## 1. How we tested

| Layer | What | Where | Result |
|---|---|---|---|
| Automated unit and integration tests | 221 pytest tests (business rules, approvals, undo, events, WebSockets, edge cases, gateway) | build workspace, Postgres 16 | **221 / 221 pass** |
| End-to-end voice QA (`backend/scripts/qa_e2e.py`) | 15 mandatory scenarios against the deployed service through the real `/ws/driver` voice WebSocket | Cloud Shell → Cloud Run | see section 2 |
| Truck-cab noise benchmark (`bench_voice.py`) | 24 utterances at clean, 15, 5 and 0 dB SNR | Cloud Shell → Cloud Run | 24 / 24 correct |
| Camera damage check (`eval_damage.py`) | 22 real Wikimedia Commons photos (licences in `backend/eval/ATTRIBUTION.md`) plus blur, dark, glare and angle variants | Cloud Shell → Vertex AI | 95 % specificity, 100 % recall |

**How the voice tests were driven:** the driver's voice is Google Cloud Text-to-Speech audio, streamed in real time (16 kHz PCM, 20 ms frames) into the same WebSocket the phone uses. Noise is synthetic (market chatter and traffic profiles mixed at a set SNR) because we have no field recordings. These two points are the main limits of this report: real drivers in real cabs may score differently.

---

## 2. The 15 mandatory tests – actual results

| # | Test | Result | Evidence (measured) |
|---|---|---|---|
| T1 | Normal delivery (one sentence → closed) | **PASS** | Committed; 20 cartons / 0 damaged; cash ₹10,000 recorded; no approval; fully reconciled |
| T2 | Mid-sentence correction (40 → "nahi, 38") | **PASS** | No draft ever used 40; final quantity 38 accepted |
| T3 | Damaged goods | **PASS** | 2 damaged recorded; damage claim ₹1,000 created and submitted |
| T4 | Cash plus UPI | **PASS** | Cash ledger ₹12,000; sandbox UPI link ₹7,000 generated (pending, not counted as received) |
| T5 | Short payment ("baaki baad mein denge") | **PASS (run 2, after fix)** – failed in run 1 | Approval requested for short ₹5,000; nothing executed while waiting. See 3.1 |
| T6 | Damage above ₹5,000 | **PASS** | Dispatcher approval required for ₹6,000 damage |
| T7 | Duplicate delivery | **PASS** | Still exactly one committed closure for ORD-1041; cash total unchanged; system refused or recognised the repeat |
| T8 | Unclear audio (mumbled; hero sentence in −10 dB traffic) | **PASS (2 / 2)** | Nothing saved; no confirmed save attempted; agent asked the driver to repeat |
| T9 | Dispatcher rejection | **PASS** | Delivery rejected; no claim, no cash, no UPI link; agent told the driver |
| T10 | Dispatcher approval | **PASS (run 2)** – not executed in run 1 (chained after T5) | Resumed and committed exactly once after approval; short ₹5,000 on credit, cash ₹15,000; agent told the driver unprompted |
| T11 | Undo within 60 s | **PASS** | Undone in the window; claim withdrawn and UPI link cancelled; originals kept with compensating entries |
| T12 | Undo after expiry | **PASS** | Still committed after the window; any undo refused with `UNDO_WINDOW_EXPIRED` |
| T13 | Multilingual voice | **PASS for Hindi, English, Marathi, Gujarati** (Hinglish is the language of T1–T12) | Committed after a yes in the same language; quantities and cash exact. Tamil and Kannada **not executed** (outside our 5 languages) |
| T14 | Noise robustness (market and traffic at 10 / 5 / 0 dB) | **PASS 12 / 12** | All 12 drafts had exactly the right numbers (none needed a repeat) |
| T15 | Connection failure and recovery | **PASS (run 2, after fix)** – failed in run 1 | Draft saved before the drop; closure completed after reconnect; same delivery id; numbers intact (38 / 2 / ₹12,000); no duplicate. See 3.2 |

**Run 1 (5 Dec):** 12 of 15 passed, 2 failed (T5, T15), 1 not executed (T10).
**Run 2 (6 Dec, after the fixes were deployed, `--only T5,T15`):** T5, T10 and T15 all **passed**.
**Final status: 15 / 15 executed and passed** – 12 in run 1, the other 3 in run 2 after fixes. We did not re-run the 12 run-1 passes after the fixes; the fixes only add prompt rules and the recovered-draft context, and all 221 automated tests pass with them.

---

## 3. Failures, root causes and fixes

### 3.1 T5 – Short payment turned into a UPI request
- **What happened:** the driver said they got ₹15,000 cash and the remaining ₹5,000 would come later ("baaki baad mein denge"). The model drafted a UPI request for the balance instead of a short payment, so the short-payment approval (and therefore T10) never started.
- **Root cause:** the tool description of `upi_for_balance` and the prompt did not say *when not* to use UPI. The model filled the gap with the most common pattern.
- **Fix (commit 8383bc1):** the `upi_for_balance` description now says it is set **only when the driver explicitly says UPI**, and "baad mein / kal / udhaar" means a short payment. The system prompt adds: "Never invent a UPI request."
- **Status:** fixed. Re-run on Cloud Run on 6 Dec: T5 and T10 passed.

### 3.2 T15 – Connection failure and recovery
- **What worked (measured):** the draft was kept on the server after the socket dropped; the app reconnected in **913 ms**; no duplicate delivery was created.
- **What failed:** after reconnecting, the driver restated the delivery. Speech recognition heard "adtees" (38) as **33**. Our safety rule (never close with a quantity mismatch against the order) made the agent ask for clarification, so the closure did not finish within the test.
- **Root cause:** a speech-recognition error on a Marathi/Hindi number word, not the recovery logic. The safety rule behaved as designed – it blocked a wrong record.
- **Fix (commit 3ebe67a):** when a new voice call starts, the backend looks up the driver's drafts that are still waiting for a yes and gives the agent the saved numbers (`RECOVERED DRAFT` block in the prompt, `saved_drafts()` in the gateway). The agent reads the saved numbers back and asks for a yes. It changes a number only if the driver clearly says it is different, so a misheard restatement cannot overwrite the saved draft. Covered by `tests/test_recovered_draft.py` (2 tests).
- **Status:** fixed. Re-run on Cloud Run on 6 Dec: T15 passed.

---

## 4. Evaluation metrics vs targets

| Metric | Target | Measured | Status |
|---|---|---|---|
| N1 – voice response latency (end of speech → first agent audio) | p50 < 800 ms, p95 < 1.5 s | p50 **1,354 ms**, p95 **3,844 ms** (QA run); p50 1.25–1.35 s (bench) | **Not met** |
| N2 – time to close a delivery | < 30 s | median **18.1 s**, max **23 s** | **Met** |
| Function-call success | – | **84 / 85** succeeded or correctly refused (1 `NOT_READY` on `close_delivery`) | 98.8 % |
| Quantity extraction | – | **7 / 7** | 100 % |
| Payment extraction | – | **7 / 7** | 100 % |
| Exception detection | – | **4 / 5** in run 1 (miss = T5); T5 passed in run 2 | fixed |
| Approval workflow | – | **1 / 1** | – |
| Duplicate prevention | – | **1 / 2** (second case belonged to the T5 chain) | – |
| Undo | – | **2 / 2** | 100 % |
| Noise (QA) | – | **12 / 12** exact; truck-cab bench **24 / 24** | 100 % |
| Camera damage check | – | 95 % normal photos correctly passed; 100 % damage recall; every blurred/dark photo got a retake request | – |
| N3 – automation rate (no human needed) | > 90 % | Not measurable from this suite: the scenarios are built to trigger approvals, so the server metric read *null* after the final reset | **Not measured** |

**Why N1 is not met:** most of the time is Gemini Live's own turn detection and first-token time (we measured with 300 ms silence detection; 150 ms gave no gain, so we reverted). The agent speaks a short acknowledgement first, so the driver hears a response quickly, but our timer measures the first audio byte honestly and we do not claim sub-second latency.

---

## 5. Known limits (stated plainly)
- Driver speech is Text-to-Speech audio, and noise is synthetic. No field recordings were used.
- Tamil and Kannada were not tested (out of scope: Hinglish, Hindi, English, Marathi and Gujarati only).
- UPI runs in a sandbox (Razorpay test mode or the built-in sandbox). No real money moves.
- One reproducible false alarm in the camera check (`good_01`, score 0.85). It is advisory only and never blocks a delivery.

## 6. Links for the demo
- Driver app (opens on any phone): `https://pahunch-htbsymumdq-uc.a.run.app/app/` – scripted voice (demo mode)
- Live voice with Gemini (mic, works in a phone browser): `https://pahunch-htbsymumdq-uc.a.run.app/voice-lab`
- Dispatcher dashboard: `https://pahunch-htbsymumdq-uc.a.run.app/dispatcher/`

## 7. How to reproduce
```bash
cd backend && python -m pytest -q                                   # 221 tests
python scripts/qa_e2e.py --url https://<cloud-run-url>              # all 15 scenarios
python scripts/qa_e2e.py --url https://<cloud-run-url> --only T5,T10
python scripts/bench_voice.py --url https://<cloud-run-url> --snr clean,15,5,0
python scripts/eval_damage.py
```
