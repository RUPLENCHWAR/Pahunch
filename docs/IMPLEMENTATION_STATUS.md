# Pahunch – Implementation status, phase plan and traceability

Last updated: **5 Dec 2026 – Phase 2 (backend and database) complete; awaiting approval.**
Prototype deadline: **Sun 6 Dec 2026, 11:59 PM IST.**
Language scope: **Hinglish, Hindi, English, Marathi, Gujarati** (re-checked at the end of every phase).

> Note on order of work: the business core (Phase 1) was already built and tested before this Phase 0 documentation pass.
> It stays as is; the newly identified deck requirements X5 (credit limit) and X6 (re-delivery) are added to Phase 2.

## 1. Phase plan with acceptance criteria

### Phase 0 – Project analysis and development setup ✅ (awaiting approval)
Deliverables: 7 docs, traceability matrix, architecture, data flows, lifecycle, mocks, folder structure, API + event contracts, risks, acceptance criteria; repo skeleton (backend, mobile, dispatcher, contracts, infra).
Acceptance criteria:
- [x] Every requirement from S-A, S-B, S-C listed with an ID and acceptance criterion (R1–R18, X1–X12, N1–N15)
- [x] Traceability matrix maps every ID to phase, component and test
- [x] Architecture, data flows, lifecycle, exception catalogue, mocked services, folder structure, API and event contracts documented
- [x] Risks, ambiguities and dependencies listed with mitigation
- [x] Language scope = 5 languages, verified in code (`Language` enum) and docs

### Phase 1 – Business core ✅ (built and tested)
Database + migrations, seed data, rules, state machine, delivery workflow, approvals, undo, audit log, sandbox providers, REST API, dispatcher event feed.
Acceptance criteria:
- [x] Scenarios S1–S6 pass against real PostgreSQL
- [x] Money never moves before confirmation or approval (illegal transitions refused)
- [x] Undo works at 45 s, refused at 61 s and after UPI payment
- [x] Ledger and audit log cannot be edited (database triggers)
- [x] Retries are idempotent (service and HTTP level)
- [x] `alembic check` shows no drift; all tests green (73 passed)

### UI prototype (team's "Phase 1 – UI Prototype", 5 Dec 2026) ✅
Driver app (React Native/Expo, runs as a PWA in the browser) with 8 screens and demo-mode voice; dispatcher console (React + Vite) with 10 screens; shared design system and data model in `contracts/`; both apps connected live through the real backend. This delivers the demo-mode versions of Phases 4 and 5; real voice (Phase 3) and Gemini (Phase 2) are not connected.
Acceptance criteria:
- [x] Driver: home (name, vehicle, active delivery), active delivery (customer, order, invoice qty, expected payment), voice screen with big mic, animated listening state, live transcript showing the correction (40 → 38), summary (delivered, damaged, cash, UPI balance, approval status), confirm with Save + 60 s Undo, final status
- [x] Console: overview, approval queue, short-payment card, damage card, duplicate warning, delivery details, live timeline, history, reconciliation, metrics
- [x] Same data model for both apps (`contracts/src/api.ts`), same design tokens (`contracts/src/design.ts`)
- [x] Demo mode clearly labelled in both apps; sandbox systems labelled; no fabricated latency (voice latency shows "Not measured yet")
- [x] Language picker offers exactly Hinglish, Hindi, English, Marathi, Gujarati; Sharma script and agent replies exist in all five
- [x] Automated walkthrough of every screen and interaction passes with no browser console errors (`qa/ui_walkthrough.py`)

### Team's "Phase 2 – Backend and Database Implementation" (5 Dec 2026) ✅
Schema reshaped to the 15 requested entities (+ supporting tables) in one clean migration; six mock services with typed
models, server-side validation, idempotency, audit logs, transactions and consistent errors; OpenAPI docs; tests; both apps connected.
Acceptance criteria:
- [x] Entities: distributors, drivers, customers, orders, invoices, delivery_attempts, delivery_items, payments, damage_claims, approvals, agent_sessions, agent_actions, audit_logs, undo_transactions, company_policies – with relationships, CHECK constraints, indexes and timestamps
- [x] Delivery service: get order, get invoice, validate (dry run), close, duplicate detection
- [x] Ledger service: cash collection, customer outstanding balance (incl. pending UPI), reconciliation records (close day)
- [x] UPI service: simulated payment link, status tracking, simulated payment
- [x] Claims service: create claim, upload/associate photo (type, size and content checked), approval status
- [x] Approval service: create (via rules), approve/reject, resume suspended agent session
- [x] Policy service: rules with source + conditions; Q&A in all 5 languages; condition check for a concrete case
- [x] Credit-limit check (X5) on short payments
- [x] Seeded Sharma Traders scenario; frontend connected; flows verified end to end

### Team's "Phase 3 – Gemini Agent and Voice Integration" (5 Dec 2026) ✅ functional, latency open
- Realtime gateway `/ws/driver` on the GenAI SDK Live API (Vertex AI, `gemini-3.8-live`; `gemini-4-live` is not served on Vertex for this project), 11 typed tools, confidence gate, read-back check, resumption, interruption relay, per-turn transcripts, honest latency clock; ADK wrapper over the same tools; Voice Lab test page; billing guard (₹9,000 budget + automatic cut-off).
- Real-mic test by the team: hero flow saved end to end. Measured first reply audio 1.4–2.2 s (target < 1 s → open). Marathi shop-name recognition missed once.

### Team's "Phase 4 – End-to-End Delivery Workflow Automation" (5 Dec 2026) ✅
- 15 persisted workflow steps per delivery (`workflow_steps`), each change audited; resume after approval executes the closure exactly once without re-asking the driver.
- Never close an order twice: refused outright (ORDER_ALREADY_CLOSED) + database unique index on committed closures.
- Delivery completion, damage-claim status and payment settlement reported separately (`settlement`); a UPI link is "pending", never "received"; `reconciled` only when every rupee is in.
- Gateway pushes dispatcher decisions into the live Gemini session ("[SYSTEM UPDATE …]").
- Verified with real Gemini (typed turns) for the brief's exact sentence and for the short-payment → approve → resume path; 144 automated tests.

### Team's "Phase 5 – Human-in-the-Loop Approval System" (5 Dec 2026) ✅
- Four triggers create approvals automatically: short payment, damage above ₹5,000, duplicate order (same shop + same amount today), unclear audio (confidence < 0.7: asked to repeat once, still unclear → dispatcher). Closing the *same* order twice stays refused outright – no approval can override it.
- Each approval carries its full context from the database (driver, customer, order, invoice, quantities, due/cash/UPI/short/damage, shop's outstanding, whether the driver already said yes) plus the requested action and what Approve / Reject will do → one-click decision, nothing re-entered.
- Decide once: same click again = no-op; conflicting click = 409 `APPROVAL_ALREADY_DECIDED` (names who decided); concurrent clicks serialised by a row lock. Approver identity (`decided_by`) and timestamp stored and in the audit chain; unknown dispatcher → 422.
- Timeout: undecided after 10 min (`PAHUNCH_APPROVAL_TIMEOUT_SECONDS`) → expired by a background sweeper (every 15 s) or at the late click; delivery stops, nothing executed, agent resumes and tells the driver.
- Real time over WebSockets: dispatcher console + Voice Lab console on `/ws/dispatcher`; driver app on the new `/ws/driver/events?driver_id=` (polling only as fallback); live voice session gets a system update with the right wording for approve / reject (with the dispatcher's note) / timeout.
- 164 automated tests (17 new: every trigger, approve, reject, timeout, late click, repeated clicks, 3 concurrent approvals, approve-vs-reject race, driver WebSocket).

### Team's "Phase 6 – Spoken Confirmation and Undo System" (5 Dec 2026) ✅
- Read-back before saving always states six facts – delivered, damaged, cash, UPI request (labelled "sandbox link – not a payment"), approval status, claim status – as `confirmation` (structured) and in `read_back`; the agent is told to say all six in the driver's language and save only after a clear yes with the same numbers.
- After saving: final summary read back, transaction summary shown, visible 60 s timer driven by the server's `undo_seconds_left` (Voice Lab and driver app), undo by voice (tool) or button (REST).
- Undo = compensating entries: one `reversal` ledger row per original, payments/claims/POD change status, nothing deleted; `undo_summary` says what was reversed; original + reversal both in the hash-chained audit; dispatcher dashboard updates live (`delivery.undone`, `ledger.reversal` events); voice session is told when undo was pressed in the app.
- Server-side window (the client never supplies the time); idempotent (repeat = same result, one reversal set); simultaneous presses serialised by the row lock (4 at once → one reversal set); a settled UPI payment (link paid or shop UPI verified) is never reversed → 409 `UNDO_BLOCKED_UPI_PAID`.
- 177 automated tests (13 new).

### Team's "Phase 7 – Live Event Timeline and Operational Analytics" (5 Dec 2026) ✅
- New `ops_events` table (migration 4829eb7a1d3c): event_id, seq (strict order), ts, type (16 brief types + `approval_expired`, `first_reply`), session/driver/order/delivery ids, duration_ms, ok/error, source, safe metadata (no transcripts, phones, PINs, payment refs, notes).
- Most events derived automatically from the audit log inside the same transaction; voice-only events (audio received, intent understood, order retrieved, first spoken reply) emitted by the gateway/tools in the background. Same advisory lock as the audit chain → seq order = commit order.
- Broker-neutral `EventPublisher`: local in-process bus (dev, live dashboard) and Google Cloud Pub/Sub adapter (`PAHUNCH_EVENT_BROKER=pubsub`, topic `pahunch-ops-events`); the database row is the source of truth, a broker failure never loses or blocks an event.
- `/ws/ops`: subscribe-then-replay (`after_seq` on reconnect), duplicates skipped, a jump in seq filled from the database, and a 2 s quiet-time catch-up for a lost tail. REST: `/api/v1/ops/events`, `/api/v1/ops/metrics`.
- Dispatcher "Live operations": the 10 numbers computed on the server with written definitions + live event timeline. First-reply latency counts real Gemini replies only; simulator replies are shown separately and excluded.
- 191 automated tests (14 new).

### Running cost (measured setup, 6 Dec 2026)
Cloud Run (1 vCPU / 1 GiB, 1 warm instance) + Cloud SQL db-f1-micro in us-central1 ≈ ₹60–80 per day before usage;
Gemini calls are per use. After the submission Cloud Run is set to scale to zero (pay only when used; ~10 s first
wake-up); everything is deleted after judging. All within the free credits, budget guard active (₹9,000 cut-off).

### Pre-testing: team feedback + edge cases (6 Dec 2026)
Feedback: "prove sub-second latency and camera damage-check accuracy in noisy truck-cab conditions, and integrate a live UPI/order sandbox". (The feedback mentions Tamil; the team decided to keep the 5 languages.)
- **Latency:** end-of-speech wait 500 → 300 ms (`PAHUNCH_LIVE_SILENCE_MS`); agent says a 2–3 word acknowledgement before slow tool calls; Cloud Run + Cloud SQL deployment in us-central1 next to Gemini (`backend/deploy/cloudrun.sh`, Dockerfile; dispatcher served at `/dispatcher/`); `scripts/bench_voice.py` measures first reply through the real `/ws/driver`. Results: see verification log (only measured numbers).
- **Camera damage check:** `app/agent/vision.py` – Gemini (`vision_model`) returns damaged?/units/types/photo quality/confidence; recommendation (consistent / partly consistent / check manually / retake) stored on the claim as advice – a human still decides; a failing check never blocks the upload. `scripts/eval_damage.py` scores real + synthetic photos under truck-cab conditions (motion blur, low light + sensor noise, glare, JPEG q15, far away).
- **Voice in truck noise:** `bench_voice.py --snr clean,15,5,0` mixes synthetic truck-cab noise (engine harmonics, road rumble, hiss, horn) into TTS sentences in all 5 languages and scores the numbers Gemini puts in the draft (correct / asked again = safe / wrong).
- **UPI sandbox:** Razorpay **test mode** adapter (`PAHUNCH_UPI_PROVIDER=razorpay_test`): only `rzp_test_` keys accepted (live keys refused → never chargeable); payment links, cancel on undo, status by signed webhook or `sync`; a paid link is never reversed. Default stays the labelled mock.
- **Edge cases:** 14 new tests (all damaged, all returned, UPI only, overpayment, over-delivery, negatives, exact cash, unknown shop, Devanagari shop name, missing values, yes with different numbers, low-confidence yes, redo after cancel, other driver's order) – all behaved correctly, no product change needed.
- 219 automated tests.

### Phase 2 (original plan) – Agent core (no voice yet)
ADK orchestrator + sub-agents with tools; system instructions per language; `LlmClient` with Vertex AI and a deterministic fake; policy Q&A over seeded SOPs with citations; pause/resume logic; credit-limit check (X5); re-delivery booking (X6); Model Armor hook (X12).
Acceptance criteria:
- [ ] With the fake LLM, a scripted Hinglish transcript drives find → propose → revise → confirm, and the DB matches S2
- [ ] Short-payment transcript pauses, then resumes on `approval.decided` and commits
- [ ] "Cheque le sakta hoon?" returns an answer with document + section citation
- [ ] Agent can't create approvals or move money except through the tools and rules
- [ ] Live Gemini smoke test (Cloud Shell) passes for at least Hinglish and Marathi text prompts — results recorded with date and place
- [ ] Prompts exist for exactly the 5 languages

### Phase 3 – Real-time voice
`/ws/driver/{session_id}` gateway ↔ Gemini Live (native audio); barge-in; transcripts; latency instrumentation; `agent_sessions`, `agent_turns`, `tool_calls`.
Acceptance criteria:
- [ ] Spoken Hinglish S2 closes a delivery end to end through the gateway
- [ ] Barge-in stops agent audio; spoken correction applied
- [ ] Each turn records `first_audio_ms`; p50 measured and reported (target < 800 ms), never estimated
- [ ] Low-confidence audio triggers a clarifying question
- [ ] At least one Marathi and one Gujarati turn understood

### Phase 4 – Driver app (React Native)
Expo Router screens: login (code + PIN), today's stops, voice screen (big mic, listening/speaking states, live transcript, language picker with 5 languages, latency badge), delivery summary card, cash/UPI breakdown, claim status + camera, confirm/cancel, 60 s undo countdown; button fallback when voice is unavailable; loading/empty/error states.
Acceptance criteria:
- [ ] Runs as an Expo development build on an Android phone and in the browser
- [ ] Full S2 flow completed from the app (voice, or buttons as fallback)
- [ ] Undo countdown matches server `undo_until`
- [ ] Type check passes; no API key in the bundle (checked)

### Phase 5 – Dispatcher dashboard
Approvals (short payment, damage, duplicate) with approve/reject, delivery and driver details, live timeline (WebSocket), history, reconciliation, metrics (`/metrics`), ops questions (X8), sandbox controls.
Acceptance criteria:
- [ ] Approving in the dashboard resumes the driver's agent (S3) within ~1 s
- [ ] Timeline shows every step of S1–S5 live
- [ ] Reconciliation and metrics match the database
- [ ] Build + lint pass; loading/empty/error states present

### Phase 6 – Damage photos and noise testing
Photo upload → Cloud Storage → Gemini vision assessment; labelled test set; noise harness (truck cab, market, traffic at 3 levels).
Acceptance criteria:
- [ ] Claim shows photo + assessment (damaged, count, confidence)
- [ ] Accuracy on the labelled set reported honestly (judges' ask)
- [ ] S1/S2 results with noise recorded per level

### Phase 7 – Deployment and demo
Cloud Run, Cloud SQL, Pub/Sub, Cloud Storage, Secret Manager; live measurements; demo script + 1–2 min video; LinkedIn post content (10% of score).
Acceptance criteria:
- [ ] Public HTTPS backend + dashboard; driver app build connects to it
- [ ] Live latency and automation numbers recorded in `TEST_PLAN.md`
- [ ] Demo video covers every item in the PS 02 expected output
- [ ] Submission files in the team folder and GitHub repo

### Later (after the hackathon)
Phone-call channel (X10), Firebase Auth (D7), BigQuery + Looker (X11), Gemini Enterprise registration (X9).

## 2. Requirement traceability matrix

| Req | Description | Phase | Component(s) | Test(s) | Status |
|---|---|---|---|---|---|
| R1 | Code-switched voice (Hinglish, Hindi, English, Marathi, Gujarati) | 0, 2, 3 | `domain/constants.Language`, `/api/v1/meta`, app picker, agent prompts, Live config; Devanagari/Gujarati shop-name matching | `test_meta_lists_languages_and_thresholds`, `test_spoken_shop_names_*`; S9 (live) | 🟡 Language list + name matching ✅; voice pending |
| R2 | Real-time voice | 3 | `realtime/` gateway, app audio module | S7 | ⬜ |
| R3 | Interruptions and corrections | 1, 3 | `deliveries.revise` ✅; barge-in (Phase 3) | `test_s2_*`; S7 | 🟡 Correction logic ✅ |
| R4 | Delivery and invoice validation | 1 | `domain/rules.assess` | `test_rules.py`, S1–S6 | ✅ |
| R5 | Delivery record creation | 1 | `deliveries.confirm`, sandbox TMS POD | `test_s1_*` | ✅ |
| R6 | Cash ledger updates | 1 | `ledger_entries`, driver cash-in-hand | `test_s1_*`, `test_s2_*`, reconciliation test | ✅ |
| R7 | UPI payment link (mocked) | 1 | `SandboxUpi`, `/sandbox/upi/...` | `test_s2_*`, HTTP flow test | ✅ |
| R8 | Damage claim + photo upload | 1, 2, 6 | claims service: claim on commit, photo upload + download, approval status; driver app attaches (demo) photo; console shows it | `test_photo_*`, `test_bad_photos_*`, UI walkthrough `d9_photo_attached` | 🟡 Claim + photo ✅; AI check (Phase 6) |
| R9 | Short-payment detection | 1 | rules → `approval(short_payment)` | `test_s3_*` | ✅ |
| R10 | Duplicate-order detection | 1 | rules + partial unique index | `test_s4_*`, `test_second_in_progress_*` | ✅ |
| R11 | Dispatcher approval | 1, UI, 5 | `approvals.decide/expire_overdue`; one-click cards with full context, countdown, approver + time | `test_phase5_approvals.py`, `test_phase5_api.py`, `test_s3_*`, UI walkthrough | ✅ |
| R12 | Agent pause and resume | 1, 2, UI, 3 | `agent_sessions` suspended on approval request, resumed on decision; `agent.paused/resumed` events | `test_agent_session_suspends_and_resumes_*`, UI walkthrough | 🟡 Backend + UI ✅; voice resume (3) |
| R13 | Spoken read-back | 1, UI, 2, 3 | `read_back` + localized agent line on confirm screen ✅; spoken audio (2–3) | `test_s1_*`, UI walkthrough | 🟡 Text ✅ |
| R14 | 60-second undo | 1, UI | compensating undo + app countdown (skew-safe) | `test_s6_*`, `test_undo_blocked_*`, UI walkthrough (countdown ≤ 60 s, undo works) | ✅ |
| R15 | Policy Q&A with sources | 2 | policy service: 6 rules, citations, 5-language summaries, keyword Q&A, condition checks; console Policies page | `test_cheque_question_in_all_five_languages`, `test_policy_check_*` | 🟡 Keyword Q&A ✅; Gemini-grounded answers next |
| R16 | Live dispatcher timeline | 1, UI | `/ws/dispatcher` → console timeline with actor filters + audit-chain badge | `test_dispatcher_websocket_*`, UI walkthrough | ✅ |
| R17 | Latency and execution metrics | 2, 3, 5 | `agent_actions.duration_ms` per tool call ✅; voice latency (3) | `test_agent_session_*` | 🟡 Tool timings ✅ |
| R18 | Audit trail | 1 | hash-chained `events`, triggers, correlation ids | `test_every_step_is_audited_*`, `test_ledger_and_audit_log_cannot_be_edited`, `test_timeline_and_audit_verification` | ✅ |
| X1 | Camera damage-check accuracy | 6 | vision service + labelled set | accuracy report | ⬜ |
| X2 | Noise resilience | 3, 6 | low-confidence rule ✅; noise harness | `test_low_confidence_asks_to_repeat`; S10 | 🟡 |
| X3 | UPI/order sandbox | 1 | `providers/base` + `providers/sandbox` | S2, HTTP tests | ✅ (mock) |
| X4 | Thresholds (₹5,000 / 0.7) | 1 | `config.py`, rules | `test_damage_at_exactly_threshold_*`, `test_low_confidence_*` | ✅ |
| X5 | Credit-limit check | 2 | rules + approval payload (outstanding before/after, limit, breach) | `test_s3_*` | ✅ |
| X6 | Re-delivery booking | 2 | `redelivery_bookings`, `SandboxTms.book_redelivery`, tool | new scenario test | ⬜ |
| X7 | Multi-agent design | 2 | `agent/` orchestrator + sub-agents | agent tests | ⬜ |
| X8 | Ops questions | 5 | `/api/v1/ops/ask` | API test | ⬜ |
| X9 | Gemini Enterprise | Later | – | – | ⬜ Could |
| X10 | Phone-call channel | Later | – | – | ⬜ Could |
| X11 | BigQuery + Looker | Later | Pub/Sub adapter | – | ⬜ Later |
| X12 | Guardrails (Model Armor, DLP) | 2, 7 | agent input filter, log masking | tests | ⬜ |
| N1–N3 | Latency, closure time, automation | 3, 5, 7 | metrics | live | ⬜ |
| N4–N7 | Money, safety, idempotency, audit | 1 | domain + services + DB | Phase 1 suite | ✅ |
| N8–N9 | Security, privacy | all, 6, 7 | config, storage | review | 🟡 Secrets in env ✅ |
| N10–N12 | Device, accessibility, reliability | UI, 4 | 48–56 px touch targets, labels/roles, loading/error/empty states, button fallback | UI walkthrough; real-device test pending | 🟡 |
| N13 | Observability | 1, 3, 7 | correlation ids ✅ | `test_every_response_has_correlation_id` | 🟡 |
| N14 | Cost within credits | 7 | budget alert | billing | ⬜ |
| N15 | Exactly 5 languages | 0 | `Language` enum | `test_meta_lists_languages_and_thresholds` | ✅ |

Legend: ✅ done and tested · 🟡 partly done · ⬜ not started.

## Known gaps after the UI prototype

- Voice is scripted (demo mode); Gemini Live and the ADK agent are not connected yet (Phases 2–3).
- Driver app UI labels are English; the agent's spoken lines are in all 5 languages. Hindi/Marathi/Gujarati UI labels can be added in Phase 4.
- Exception scripts (Patel damage, Joshi short payment) exist in Hinglish and English; other languages fall back to Hinglish with a visible note.
- Driver waits for approval by polling every 2 s; the voice gateway will push this in Phase 3.
- Damage photo upload works (demo sample image in the app); the AI damage check is not built yet (Phase 6). App icon is the Expo placeholder.
- Not yet tested on a physical Android phone.
- Policy Q&A uses keyword matching until Gemini is connected. Re-delivery booking (X6) is not built.
- Photos are stored in a local folder (`backend/var/claim_photos`); Cloud Storage adapter comes with deployment.

## 3. Phase completion checklist (used at the end of every phase)

- [ ] Relevant requirements re-read; plan and file list stated
- [ ] Existing code inspected before changing it
- [ ] Implemented with tests; tests and type checks run, results recorded (no fabricated numbers)
- [ ] Error, loading and empty states covered (UI phases)
- [ ] No secrets in code; no Gemini key in any frontend
- [ ] **Language scope re-checked: only Hinglish, Hindi, English, Marathi, Gujarati**
- [ ] Traceability matrix and docs updated
- [ ] Files copied to `Desktop/Pahunch` (and pushed to GitHub once linked)
- [ ] Completed functionality and remaining gaps reported; wait for approval

## 4. Verification log (actually run)

| Date | Phase | Where | Check | Result |
|---|---|---|---|---|
| 5 Dec 2026 | 0 | Build workspace | Backend tests, app type checks, Android bundle, dispatcher build/lint, headless smoke | 21 passed; all builds OK |
| 5 Dec 2026 | 1 | Build workspace, PostgreSQL 16.15 | `pytest -q`; Alembic up/down/up + `alembic check`; live server hero flow; audit verify | 73 passed; no drift; flow OK; chain OK |
| 5 Dec 2026 | Language change | Build workspace | Tamil removed; exact-5 language test; seed shows 5 drivers (one per language) | 73 passed |
| 5 Dec 2026 | Phase 2 backend | Build workspace, PostgreSQL 16.15, headless Chromium | `pytest` 106 passed; migration up/down/up + `alembic check` clean; both apps build/type-check/lint; `qa/ui_walkthrough.py` 32 checks × 2 runs, 0 console errors | Fixed: agent-action ordering within one transaction |
| 5 Dec 2026 | UI prototype | Build workspace, headless Chromium (390×844 phone, 1440×900 desktop, 820 px tablet) | `pytest` 77 passed; both apps type-check; dispatcher build + lint clean; driver web export OK; `qa/ui_walkthrough.py`: 27 screens/interactions OK, 0 console errors | Found and fixed 2 real bugs (stale delivery after going back; approval after a correction stayed blocked) + undo countdown off by 1 s |
| 5 Dec 2026 | Phase 3 | Build workspace + Cloud Shell/Vertex AI + team's real microphone | 134 → 136 tests; real Gemini smoke; real-mic sessions in 3 languages | Function OK; latency 1.4–2.2 s (open); thinking-level not allowed → disabled |
| 5 Dec 2026 | Phase 4 | Build workspace, PostgreSQL 16 | `pytest` 144 passed (6 scenario + 2 gateway integration tests new; duplicate rule tests updated); migration autogenerated + upgrade; Voice Lab workflow/dispatcher panel checked headless, 0 page errors | OK |
| 5 Dec 2026 | Phase 5 | Build workspace, PostgreSQL 16, headless Chromium | `pytest` 164 passed (17 new); dispatcher type-check + build; driver app type-check; Voice Lab console: damage ₹6,000 card with full context + countdown → Reject → "rejected by Meera Joshi"; dispatcher Approvals card → Approve clears the queue | OK; fixed "Traders's" possessive |
| 6 Dec 2026 | Feedback: latency | Cloud Run us-central1 (revision 00001) + Cloud SQL, `bench_voice.py` through real `/ws/driver`, Google Cloud TTS speech (synthetic voices), 2 sentences × 3 repeats, clean audio | **6/6 numbers correct; first reply (server) p50 1,328 ms, p90 1,346 ms; client (speech end → reply audio, measured from Cloud Shell) p50 1,113 ms.** End-of-speech wait 150 ms instead of 300 ms: p50 1,355 ms (no gain → reverted to 300 ms). Not sub-second: ~1 s is Gemini Live's own response time | Measured; target < 1 s not met |
| 6 Dec 2026 | Feedback: truck-cab noise | Cloud Run, `bench_voice.py --snr clean,15,5,0`, 6 sentences (Hinglish ×2, Hindi, English, Marathi, Gujarati), synthetic truck-cab noise (engine harmonics + road rumble + hiss + horn) | **24/24 correct** (delivered, damaged, cash) at clean, 15 dB, 5 dB and 0 dB SNR (noise as loud as the voice); 0 wrong, 0 asked again. Clean first reply p50 1,379 ms, p90 1,533 ms. Speech is TTS, noise synthetic – a real cab test with a phone is still to do | Measured |
| 6 Dec 2026 | Feedback: synthetic photos | Vertex AI in pahunch-ai | First `--generate` run made **14 images with Imagen 4 Fast** (12 damaged, 2 good; ≈ ₹25) before later calls failed; the retry with other model names found none (404). Synthetic set is unbalanced and labelled synthetic | Partial |
| 6 Dec 2026 | Final check round 2 | Build workspace + live Cloud Run (redeployed revision with the fixes) | `pytest` 219 passed; `alembic check` clean; dispatcher type-check/lint (0 warnings)/build; driver app type-check; repo = team folder (8b61b23). Live: new Voice Lab served; hero save (pending_upi, 60 s), photo check on an intact box → damaged 0.85 = the same single false alarm as in the accuracy test (good_01, same confidence → repeatable), undo, damage ₹6,000 → reject → delivery rejected, clean close reconciled, metrics (1 completed, ₹10,000 cash, 50% intervention, 0% failures), audit chain OK. Real Gemini (typed): "Gupta Stores … bees carton, das hazaar cash" → instant acknowledgement → six facts (0 damaged, no UPI, no approval) → "haan" → saved + undo offer; server first reply 1,253 ms; browser latency box no longer counts talked-over audio | OK |
| 6 Dec 2026 | Final check round 1 | Build workspace + live Cloud Run | `pytest` 219 passed; migrations up/down/up + `alembic check` clean; dispatcher type-check, build, lint (1 warning fixed); driver app type-check. Live: health, reset, propose → six-fact read-back, confirm (60 s timer, sandbox link, claim submitted), **real photo check on Cloud Run** (damaged 0.98 → "partly consistent": 1 visible vs 2 claimed, 7.6 s incl. upload), undo + repeat undo, short-payment approval → approve → conflicting reject 409, audit chain OK, dashboard 200, ops events live. Real Gemini on Cloud Run (typed): hero → six facts incl. "Approval nahi chahiye" → haan → saved → "undo karo" → "Haan, abhi undo karta hoon" → reversed; server first reply p50 1,251 ms. **Found:** Voice Lab's browser-side latency counted leftover audio after typing over the agent (52 ms) → fixed like the server | Fixed |
| 6 Dec 2026 | Feedback: camera damage check (run 2, after the prompt fix; same 22 real + 14 synthetic photos) | Cloud Shell → `gemini-3.8-flash` (global) | **Real photos – original: 19/20 correct when decided (95%), recall 100%, 1 false alarm, 2 retakes** · motion blur: 22/22 retake asked · low light: 22/22 retake · glare: 16/17 (94%), 5 retakes · JPEG q15: 21/22 (95%) · far away: 12/13 (92%), 9 retakes, 1 damaged item missed. Synthetic: 100% where decided. 4–6 s per check. Cloud Run redeployed with this prompt + `vision_location=global` | Measured |
| 6 Dec 2026 | Feedback: camera damage check (run 1) | Cloud Shell → Vertex AI `gemini-3.8-flash` on the **global** endpoint (404 in us-central1 → `vision_location=global`); 22 real Wikimedia Commons photos (11 damaged, 11 good, labels checked by eye, `backend/eval/ATTRIBUTION.md`) × 6 truck-cab conditions | Real photos – original: 17/21 correct when decided (81%), **recall 100% (no damage missed)**, 4 false alarms, 1 retake asked · motion blur: 22/22 retake asked (never guessed) · low light: 22/22 retake · glare: 79% · JPEG q15: 77% · far away: 94% (6 retakes). Synthetic (14): 100% where decided. False alarms mostly worn-but-intact packaging (good_02/04/10) → prompt tightened ("normal wear is not damage"). ~5 s per check | Measured; run 2 after the prompt fix pending |

| 5 Dec 2026 | Phase 7 | Cloud Shell → Vertex AI `gemini-3.8-live`, typed turns | Hero → "haan": events session_started, intent_understood (45 ms), order_retrieved (46 ms), invoice_validated, delivery_record_created (81 ms), cash_logged, upi_link_generated, damage_claim_created, delivery_confirmed (82 ms); metrics matched (1 completed, ₹12,000 cash, ₹7,000 UPI outstanding, 1 claim, closure 9.9 s, 0% intervention, 0% failures); read-back now says "Koi approval nahi chahiye". **Bug found:** a 155 ms "first reply" was leftover audio after typing over the agent → such audio is no longer timed (test added); measured first reply in this run: 2,586 ms | Fixed |
| 5 Dec 2026 | Phase 7 | Build workspace, PostgreSQL 16, headless Chromium | `pytest` 191 passed (14 new: hero flow order/ids, metadata safety, approvals/timeout status, metrics, measured-vs-simulated latency, 20 concurrent writers, Pub/Sub adapter + failure, live order, reconnect replay, lost middle event, lost tail, duplicates, metrics definitions); Live operations page: 9 events live, numbers matched (₹12,000 cash, ₹7,000 UPI outstanding, 1 claim, 1 pending), latency "Not measured"; 0 page errors | OK; found + fixed: a lost tail was never delivered → quiet-time catch-up |
| 5 Dec 2026 | Phase 6 | Cloud Shell → Vertex AI `gemini-3.8-live`, typed turns | Hero sentence → read-back said delivered 38, damaged 2, cash ₹12,000, UPI link ₹7,000, claim ₹1,000 (approval status left out → tool instruction now carries the exact six-fact sentence; not yet re-run) → "haan" → committed → driver interrupted with "arre galti ho gayi, undo karo" → undo_delivery_transaction → undone with 51 s left, all steps reversed, undo summary shown; agent: "Pichhla save reverse ho gaya, order abhi khula hai" | OK, one wording gap fixed |
| 5 Dec 2026 | Phase 6 | Build workspace, PostgreSQL 16, headless Chromium | `pytest` 177 passed (13 new); driver app + dispatcher type-check; Voice Lab: read-back box shows all six facts; after confirm the Undo timer showed 58 s and counted down; Undo click → "ORD-1042 undone with 57 s left; cash entry ₹12,000 reversed …; 2 ledger entries reversed with compensating entries – originals kept"; 0 page errors | OK |
| 5 Dec 2026 | Phase 5 | Cloud Shell → Vertex AI `gemini-3.8-live`, typed turns, Voice Lab console | (1) "Patel Kirana … 7 tin achhe, 3 damage, 14,000 cash" → pending_approval (₹6,000 > ₹5,000), card appeared live with full context → "haan" → waiting → Reject → delivery rejected, cash/UPI/claim/execute steps skipped, agent said unprompted "reject ho gaya, kuch save nahi hua … dispatcher ko call karein". (2) "Sharma Traders … 40 cartons, 15,000 cash, baaki baad mein" → agent said approval needed → "haan" → Approve → committed once, agent announced "₹5,000 short credit par approved". Recorded "approved/rejected by Meera Joshi" with time. First reply audio 1.5–3.4 s | OK (timeout tested by automated tests only) |
| 5 Dec 2026 | Phase 4 | Cloud Shell → Vertex AI `gemini-3.8-live`, typed turns | Brief sentence → get_order_details, validate_delivery, close_delivery(38/2/₹12,000/UPI balance) → read-back → "haan" → committed, UPI link_sent ₹7,000, claim ₹1,000; agent said "payment abhi pending". Short-payment variant → pending_approval → "haan" → waiting → dispatcher approved via REST → executed once → agent announced unprompted | OK; agent said "link bheja hai" before the yes → prompt tightened |


## Phase 8 – Comprehensive QA (6 Dec 2026)
- Full report: `docs/QA_REPORT.md` (team BUG BUSTERS). Run 1 on Cloud Run: 12/15 pass, T5 and T15 failed, T10 not executed (chained after T5).
- T5 fix (prompt + `upi_for_balance` description) deployed; Run 2 (6 Dec): T5, T10, T15 passed after fixes → 15/15 executed and passed. 221 automated tests.
- Driver app is now served by the backend at `/app/` (Expo web export built with `EXPO_PUBLIC_API_URL=same-origin`), so it opens on any phone from one link alongside `/dispatcher/` and `/voice-lab`.

## Phase 9 – Deployment and final demo (6 Dec 2026)
- Cloud Run serves the backend, the driver app (`/app/`), the dispatcher console (`/dispatcher/`), the Voice Lab and the backup audio (`/demo-audio/`). Claim photos are now stored in a private Cloud Storage bucket.
- `POST /api/v1/demo/reset?scenario=final_demo` makes Sharma Traders the active order (Gupta Stores is closed through the normal flow).
- `scripts/demo_check.py`: the judges' 14-step sequence on the live system with real Gemini Live → **14/14 passed** (88.6 s), and the run was recorded as the backup demonstration.
- Docs: `DEPLOYMENT.md`, `DEMO_SCRIPT.md`, `REQUIREMENT_COVERAGE.md`, final architecture diagram in `ARCHITECTURE.md`. Automated tests: 224 passed.
- Not verified by us: a real 4G mobile network (the team checks this on a phone).

## Phase 10 – live operations from the dashboard (6 Dec 2026)
- Dashboard **Orders & partners** page (`/dispatcher/#/orders/new`): add shops (owner name becomes a spoken alias), products, delivery orders and delivery partners; reassign any undelivered order to another partner.
- Team shops seeded on Ravi's route: **Madhuban Traders (Kaushal)** ORD-1051 and **Shyam Traders (Rohan)** ORD-1052.
- UPI: "UPI se mil gaya / collected" is recorded as collected at the shop (not a pending link); unpaid links can be marked paid by the dispatcher (`POST /api/v1/payments/by-ref/{ref}/mark-paid`) from Overview or Reconciliation. Dashboard KPIs: "UPI collected" and "UPI links unpaid".
- Driver app: live Gemini voice in the app (`🎤 Talk to Pahunch (live)`), route refreshes every 4 s (new-order notice), partner list every 10 s. Android APK built with Expo (`android-app/`, WebView of `/app/` with mic permission).
- Tests: 232 automated (all pass); language lock for the chosen language (Marathi, Hindi, Gujarati, English); live check `scripts/order_check.py` (dashboard order → voice close; "UPI se mil gaya" → collected).
