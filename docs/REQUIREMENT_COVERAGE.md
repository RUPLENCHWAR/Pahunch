# Pahunch – Requirement coverage, metrics and known limitations (Phase 9)

**Team BUG BUSTERS** · status on 6 December 2026 · only measured results are reported.

## 1. Final demo – the 14 required steps, run live

Runner: `backend/scripts/demo_check.py`. It runs against the Cloud Run deployment with real Gemini Live through the same `/ws/driver` socket the phone uses (driver voice = Text-to-Speech audio). The dispatcher approves over REST, and every check reads the live API.

**Live run on 6 December 2026, about 15:05 IST: 14 / 14 steps passed in 88.6 s** (from reset to timeline check, including about 20 s of deliberate waits).

| # | Step | Result |
|---|---|---|
| 1 | Driver Ravi opens Pahunch (driver and route load) | PASS |
| 2 | Active order is Sharma Traders | PASS |
| 3 | Ravi speaks in Hinglish (real Gemini Live session) | PASS |
| 4 | 40 corrected to 38 (no draft ever used 40) | PASS |
| 5 | Two damaged cartons understood | PASS |
| 6 | Cash ₹12,000 captured | PASS |
| 7 | UPI link ₹5,000, from the corrected bill (38 × ₹500 = ₹19,000) | PASS |
| 8 | Damage claim ₹1,000 prepared | PASS |
| 9 | Short payment ₹2,000 sent to the dispatcher | PASS |
| 10 | Dispatcher approves | PASS |
| 11 | Agent resumes: saved exactly once (cash, UPI link, claim) | PASS |
| 12 | Driver hears the spoken confirmation, unprompted | PASS |
| 13 | 60-second undo by voice | PASS |
| 14 | Dispatcher timeline shows every step (session → intent → order → record → approval requested and granted → cash → UPI link → claim → confirmed → undo requested and completed) | PASS |

First agent replies in this run: 2,007 ms, 1,503 ms and 1,180 ms. The full conversation was recorded (71.4 s) as the backup demonstration at `/demo-audio/`.

## 2. Requirement coverage

Legend: ✅ built and tested · 🟡 partly built · ⬜ not built.

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| R1 | Hinglish, Hindi, English, Marathi, Gujarati | ✅ | QA T13 (hi, en, mr, gu) and T1–T12 (Hinglish), live |
| R2 | Real-time voice | ✅ | Gemini Live native audio, streamed both ways (`/ws/driver`) |
| R3 | Interruptions and corrections | ✅ | QA T2 (40 → 38), barge-in handling, demo step 4 |
| R4 | Delivery and invoice validation | ✅ | rules engine + `validate_delivery` tool; tests |
| R5 | Delivery record creation | ✅ | QA T1; proof of delivery in the sandbox order system |
| R6 | Cash ledger | ✅ | append-only ledger, compensating undo entries; T1, T11 |
| R7 | UPI payment link (sandbox) | ✅ | sandbox provider + Razorpay test-mode adapter; T4, demo step 7 |
| R8 | Damage claim and photo | ✅ | claims service, private bucket on Cloud Run, Gemini vision check (advisory) |
| R9 | Short-payment detection | ✅ | QA T5 (run 2), demo step 9 |
| R10 | Duplicate detection | ✅ | QA T7 |
| R11 | Dispatcher approval | ✅ | QA T6, T9, T10; demo step 10 |
| R12 | Pause and resume | ✅ | QA T10; demo step 11 |
| R13 | Spoken read-back (six facts) | ✅ | every closure; demo step 9 |
| R14 | 60-second undo | ✅ | QA T11, T12; demo step 13 |
| R15 | Policy Q&A with sources | ✅ | `get_company_policy` tool, 6 seeded rules with document and section |
| R16 | Live dispatcher timeline | ✅ | `/ws/ops` with replay and gap fill; demo step 14 |
| R17 | Latency and execution metrics | ✅ | `/api/v1/ops/metrics`, Live operations page (measured values only) |
| R18 | Audit trail | ✅ | hash-chained `audit_log`, chain verified in tests |
| X1 | Camera damage check accuracy | ✅ | 22 real photos: 95 % specificity, 100 % recall |
| X2 | Noise resilience | ✅ (synthetic noise) | truck cab 24/24; market and traffic 12/12 |
| X3 | UPI and order sandbox | ✅ | provider-like sandbox, webhooks, Razorpay test mode |
| X4 | Thresholds ₹5,000 / 0.7 | ✅ | config + rules; T6, T8 |
| X5 | Credit-limit check | ✅ | approval context shows outstanding before and after, and the limit |
| X6 | Re-delivery booking | ⬜ | not built |
| X7 | Multi-agent design | 🟡 | one live agent with specialised tools; ADK orchestrator outside the live loop |
| X8 | Ops questions in natural language | ⬜ | not built (dashboard numbers instead) |
| X9 | Gemini Enterprise | ⬜ | later |
| X10 | Phone-call channel | ⬜ | later |
| X11 | BigQuery + Looker | ⬜ | later (Pub/Sub adapter ready) |
| X12 | Guardrails (Model Armor, DLP) | ⬜ | not built; server-side validation of every tool argument instead |
| Phase 9 | Cloud deployment of backend, both apps, database, storage, realtime and logs | ✅ | see `DEPLOYMENT.md` |
| Phase 9 | Authentication | ⬜ | no login in the prototype (see limitations) |
| Phase 9 | Real mobile network check | see section 3 | |

## 3. Actual performance metrics (measured)

| Metric | Target | Measured | Source |
|---|---|---|---|
| Time to first agent audio (end of driver speech → first audio byte) | p50 < 800 ms, p95 < 1.5 s | p50 1,354 ms, p95 3,844 ms (QA); p50 1.25–1.35 s (bench) | QA run 1, `bench_voice.py` |
| Delivery closure time (start of speech → saved) | < 30 s | median 18.1 s, max 23 s | QA run 1 |
| Function calls succeeded or correctly refused | – | 84 / 85 | QA run 1 |
| Quantity and payment extraction | – | 7 / 7 and 7 / 7 | QA run 1 |
| Noise (synthetic) | – | truck cab 24 / 24; market and traffic 12 / 12 | bench, QA T14 |
| Camera damage check | – | 95 % specificity, 100 % recall, retake asked on every blurred or dark photo | `eval_damage.py` |
| Mandatory tests | 15 / 15 | 15 / 15 executed and passed (3 after fixes) | `QA_REPORT.md` |
| Automated tests | – | 224 / 224 pass | `pytest` |
| Final demo run | 14 / 14 | **14 / 14** live, 88.6 s; first replies 2.0 s / 1.5 s / 1.2 s | `demo_check.py` |
| Real mobile network | works on 4G | **not yet verified by us** – the team must open `/app/` on a phone with Wi-Fi off (4G) before presenting | phone on mobile data |

## 4. Known limitations
1. **No login.** The driver app acts as Ravi and approvals are recorded as Meera Joshi. Production plan: Firebase Auth / Identity Platform (phone OTP for drivers, Google sign-in for dispatchers) and role checks on every route.
2. **Latency target not met.** The first reply takes about 1.3 s (median). The agent speaks a short acknowledgement first, but we measure the first audio byte and report it honestly.
3. **Driver voice in the phone app is scripted.** Live Gemini voice runs in the Voice Lab page (also works in a phone browser). The phone app's voice screen replays scripted speech and sends the extracted numbers to the real backend.
4. **Test audio is synthetic.** Driver speech is Text-to-Speech and the noise is generated. There were no field recordings.
5. **Sandboxes.** UPI and the order system are sandboxes; no real money moves.
6. **Not built:** re-delivery booking (X6), natural-language ops questions (X8), Model Armor / DLP (X12), phone-call channel, BigQuery.
7. **Single region, small instances.** Cloud SQL has no backups or high availability (cost choice for the hackathon). Max 2 Cloud Run instances. Multi-instance realtime needs Pub/Sub turned on.
8. **Demo reset is public** while `PAHUNCH_ALLOW_RESET=1`. Remove it after judging.
9. **Camera check** has one reproducible false alarm (an intact box scored 0.85 damaged). It is advice only and never blocks a delivery.
