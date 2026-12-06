# Pahunch – Test plan

Language scope for all language tests: Hinglish, Hindi, English, Marathi, Gujarati.

Rule: **no result is recorded here unless it was actually run.** Measurements say where and when they were taken.

## Levels

| Level | Tooling | Runs where |
|---|---|---|
| Domain unit tests (rules, state machine, money) | pytest | Build workspace, CI |
| Service + database tests (real PostgreSQL 16) | pytest + local Postgres | Build workspace, CI |
| API tests | pytest + httpx (FastAPI TestClient) | Build workspace, CI |
| Agent tool tests with a deterministic fake LLM | pytest | Build workspace, CI |
| Live Gemini tests (voice, languages, noise, vision) | scripted runner | Cloud Shell / Cloud Run (Google APIs are blocked in the build workspace) |
| Frontend type checks | `tsc --noEmit` | Build workspace, CI |
| End-to-end demo script | manual + recorded | Deployed environment |

## Scenario catalogue (end to end)

| ID | Scenario | Requirements |
|---|---|---|
| S1 | Clean delivery in Hinglish: full quantity, full cash → commit without a human | R1–R6, R13, R16–R18 |
| S2 | "40 cartons… nahi nahi, 38", 2 damaged, ₹12,000 cash, rest by UPI | R3–R8, R13 |
| S3 | Short payment → dispatcher approves → agent resumes and confirms | R9, R11, R12 |
| S4 | Second closure of the same order → duplicate alert → dispatcher rejects | R10, R11 |
| S5 | Damage above ₹5,000 with photo → AI assessment → approval | R8, X1, X4 |
| S6 | Undo at 45 s succeeds; undo at 61 s is refused | R14 |
| S7 | Barge-in while the agent is reading back | R2, R3 |
| S8 | Policy question "Cheque le sakta hoon?" answered with citation | R15 |
| S9 | Hindi, English, Marathi and Gujarati utterances (Hinglish is covered by S1–S8) | R1 |
| S10 | S1 and S2 with truck-cab and market noise at 3 levels; low confidence → clarification | X2 |
| S11 | Short payment that pushes the shop above its credit limit → approval card shows the credit breach | X5 |
| S12 | 4 cartons refused → returned_qty = 4 → re-delivery booked for tomorrow | X6 |
| S13 | Gemini unavailable → driver completes S1 with buttons (same endpoints) | N12 |
| S14 | Phone drops the connection after propose → reconnect → draft still there, confirm once | N6 |

## Non-functional checks

| ID | Check | Method | Phase |
|---|---|---|---|
| N1 | p50 / p95 time to first agent audio | Gateway timestamps over ≥ 30 live turns | 3, 7 |
| N2 | Closure time < 30 s | Speech start → `committed_at` | 3, 7 |
| N3 | Automation > 90% | Committed without approval / all committed (demo route + synthetic batch) | 5 |
| N4 | Paisa-exact reconciliation | Reconciliation vs ledger sums | 1 ✅ |
| N8 | No Gemini key in app bundles | Search built bundles for key patterns | 4, 7 |
| N10 | Low-end Android over 4G | Real device, mobile data | 4 |
| N15 | Exactly 5 languages | `test_meta_lists_languages_and_thresholds` | 0 ✅ |

## Metrics to measure (R17)

- Time to first agent audio after end of driver speech: p50 and p95 (target p50 < 800 ms).
- Tool execution time per tool.
- Closure time: start of speech → committed (target < 30 s).
- Automation rate: committed without an approval / all committed (target > 90%).
- Damage check: accuracy on a labelled photo set (damaged vs intact, quantity within ±1).

## Results log

| Date | Where | What | Result |
|---|---|---|---|
| 5 Dec 2026 | Build workspace, PostgreSQL 16.15 | Phase 0: system, money | 21 passed |
| 5 Dec 2026 | Build workspace, PostgreSQL 16.15 | Phase 1: rules (12), state machine (11), scenarios S1–S6 + guards (16), HTTP API + live feed (12), Phase 0 suite | 72 passed in total |
| 5 Dec 2026 | Build workspace | UI prototype backend additions + regression test for approval after correction | 77 passed |
| 5 Dec 2026 | Build workspace, PostgreSQL 16.15 | Phase 2: 29 new integration tests (orders/invoice, validate dry run, multi-product items, payments + undo records, refused undo, customer balance, close day, agent pause/resume, session ownership, 5-language policy Q&A, policy checks, photo upload rules, OpenAPI) | 106 passed |
| 5 Dec 2026 | Build workspace, headless Chromium | Phase 2 walkthrough adds photo upload, agent session view, close day, Marathi policy question, session end | 32 checks, 2 consecutive runs, 0 console errors |
| 5 Dec 2026 | Build workspace, headless Chromium | `qa/ui_walkthrough.py`: S2 hero in driver app, S5 damage, S3 short payment, S4 duplicate, dispatcher approve/reject, driver resume, save + undo, UPI payment, all console pages, tablet layout | 27 checks OK, 0 console errors |
| 5 Dec 2026 | Build workspace, PostgreSQL 16 | Phase 3: agent tool layer (19: declarations, spoken-name lookup, route scoping, no guessing of missing numbers, correction 40→38 revises one draft, confidence < 0.7 blocks saving, NUMBERS_CHANGED, NO_DRAFT, clean close + undo, approval routing, damage tool only changes damage, UPI amount required, manual dispatcher request, policy citation, every call logged, ADK wrapper reuses tools, 5-language prompt) + gateway with scripted fake Live connection (9: config per docs, start handshake, hero flow with correction over WebSocket, low-confidence refusal, interruption relay, reconnect with resumption handle, unknown driver, permanent errors not retried) | 134 passed |
| 5 Dec 2026 | Build workspace, headless Chromium, fake mic | `qa/voice_lab_check.py` against offline fake connector: drivers load, mic capture streams PCM16, transcript + reply shown, client latency measured, clean close (speech understanding NOT tested here) | 7/7 checks |
| 5 Dec 2026 | Google Cloud Shell → Vertex AI, project pahunch-ai | `livecheck.py`, typed prompt, AUDIO response: `gemini-4-live` us-central1 + global → "publisher model not found"; `gemini-3.8-live` global → not found; **`gemini-3.8-live` us-central1 → OK: connect 1,626 ms, first reply audio 777 ms, 3.0 s of audio, Hinglish reply** | 1 model works |
| 5 Dec 2026 | Cloud Shell, backend + PostgreSQL 16 + Vertex AI | First gateway run against real Gemini: Live API closed with 1007 "Current project is not allowlisted to customize the thinking level for this model" → thinking level now off by default; permanent errors no longer retried | Fixed; re-run pending |
| 5 Dec 2026 | Cloud Shell (asia-southeast1) → Vertex AI gemini-3.8-live (us-central1), typed turns via `scripts/live_smoke.py` | S2 hero with correction: get_order_details → close_delivery(38 delivered, 2 damaged, ₹15,000, UPI balance) → read-back → "haan" → committed, sandbox UPI link, undo window. Agent spoke Hinglish. First reply audio after text: 2,428 ms (2 model turns, tools 139 ms) and 1,461 ms | **Pass (function)**; latency above 1 s target |
| 5 Dec 2026, 20:24–20:27 IST | Same server, **user's real microphone** in Chrome via /voice-lab | Session 1 (gu-IN selected): Sharma ji → draft 38/2 → confirm → committed. Server first-audio after last loud mic frame (includes end-of-speech wait + tools): 2,203 / 2,071 / 1,747 / 1,396 ms. Session 2 (Hinglish): agent found order already delivered, validated only, did not re-save. Session 3 (mr-IN): first lookup heard the shop as "Amarjeet" → ORDER_NOT_FOUND → driver repeated → Sharma ji → closure **sent to dispatcher approval as a duplicate** (order already delivered in session 1) — correct rule behaviour. Two readings of 20 ms and 112 ms were measurement artefacts (loud frames while the agent was still speaking) → clock fixed. Transcripts were not stored → now saved per turn (`live.turn`) | Pass (function); Marathi name recognition weak (1 miss); latency 1.4–2.2 s |
| 5 Dec 2026, 21:00 IST | Cloud Shell + **team's real microphone** (Phase 4) | Driver corrected twice, used "undo" twice, then said the balance was ALREADY paid by UPI at the shop. Agent said "₹7,000 UPI se mile" but the database recorded a UPI **link** (pending) – mismatch; agent also called an undo "delivery cancel". | **Bug found** → new "UPI paid at shop" path (reported → verified/not received), undo wording fixed |
| 5 Dec 2026 | Build workspace | 3 new tests: paid-at-shop recorded as `reported` (not received) → verified → reconciled; not received → owed by shop; undo + mode switch needs a new yes. Gateway race fixed (approval announced before the automatic save finished). Migration up/down/up + `alembic check` clean | 147 passed |

### Phase 5 – human-in-the-loop approvals (5 Dec 2026, build workspace, measured)
| Scenario | Test | Result |
|---|---|---|
| Short payment → approval with driver, shop, order, invoice, amounts, requested action, expiry | `test_short_payment_creates_an_approval_with_everything_the_dispatcher_needs` | pass |
| Damage ₹6,000 (> ₹5,000) → reject → nothing executed (0 ledger, payments, claims, PODs), approver + time stored, agent resumed | `test_high_value_damage_rejected_executes_nothing_and_records_the_approver` | pass |
| Damage ₹6,000 → approve after the driver's yes → committed once, one claim | `test_high_value_damage_approved_resumes_and_executes_exactly_once` | pass |
| Duplicate (same shop + ₹10,000 today) → approve → driver's yes → committed | `test_duplicate_order_needs_approval_and_continues_after_it` | pass |
| Same order twice → still refused (not overridable) | `test_closing_the_same_order_twice_stays_blocked_even_with_approvals` | pass |
| Unclear audio 0.50 → repeat; still 0.55 → dispatcher; approve → resumes | `test_unclear_audio_asks_once_then_escalates_to_the_dispatcher` | pass |
| Clear repeat → no dispatcher | `test_clear_repeat_needs_no_dispatcher` | pass |
| Timeout (599 s: nothing; 601 s: expired) → nothing executed, late click 409 | `test_timeout_expires_the_request_and_executes_nothing` | pass |
| Late click before the sweeper ran → expired at the click, 409 | `test_click_after_the_deadline_is_refused_even_before_the_sweeper_runs` | pass |
| Double click → one decision; reject after approve → 409 naming the approver | `test_repeated_clicks_decide_only_once` | pass |
| 3 concurrent approvals → 1 commit, 1 claim, 1 audit entry | `test_two_dispatchers_clicking_at_once_execute_once` | pass |
| Approve and reject at the same moment → one wins, other 409 | `test_approve_and_reject_at_once_one_wins_the_other_is_refused` | pass |
| HTTP one-click approve, repeated/conflicting clicks, unknown/named dispatcher | `test_phase5_api.py` (4 tests) | pass |
| Driver WebSocket gets approval.requested and approval.decided with the delivery | `test_driver_app_gets_the_request_and_the_decision_in_real_time` | pass |

Total after Phase 5: **164 passed**. Real Gemini on Cloud Shell (typed turns): damage → reject and short payment → approve both passed end to end; see the verification log in IMPLEMENTATION_STATUS.

### Phase 6 – spoken confirmation and undo (5 Dec 2026, build workspace, measured)
| Scenario | Test | Result |
|---|---|---|
| Read-back states delivered, damaged, cash, UPI request (sandbox, not a payment), approvals, claim – nothing saved yet | `test_read_back_always_states_all_six_facts` | pass |
| Read-back names a pending approval | `test_read_back_names_pending_approvals` | pass |
| After saving: final summary + server-side seconds left (58–60) | `test_saved_result_shows_summary_and_a_server_side_timer` | pass |
| **Successful undo**: one reversal per original ledger row, originals and payment rows kept, claim withdrawn, link cancelled, both events in a valid audit chain | `test_successful_undo_uses_compensating_entries_and_keeps_the_originals` | pass |
| **Expired undo** (61 s) refused, nothing changed, refusal recorded; 59 s still allowed | `test_undo_after_the_window_is_refused_and_changes_nothing` | pass |
| Window uses the server clock only | `test_window_comes_from_the_server_clock_not_the_caller` | pass |
| **Repeated undo** → same result, one reversal set, one audit event (even after the window) | `test_repeated_undo_is_idempotent` | pass |
| 4 simultaneous undo presses → reversed once | `test_simultaneous_undo_requests_reverse_once` | pass |
| Paid UPI link / verified shop UPI → never reversed (409) | `test_settled_upi_payment_is_never_reversed`, `test_verified_shop_upi_is_never_reversed` | pass |
| HTTP: Undo button twice → one completed undo; expired → 409; dispatcher WebSocket gets `ledger.reversal` + `delivery.undone` | `test_phase6_api.py` (3 tests) | pass |

Total after Phase 6: **177 passed**.

### Phase 7 – events and analytics (5 Dec 2026, build workspace, measured)
| Scenario | Test | Result |
|---|---|---|
| Hero flow with correction + undo emits the brief's steps in order, every event has ids/ts/status, durations on create/confirm/undo | `test_the_hero_flow_emits_every_step_in_order_with_ids` | pass |
| No sensitive metadata (phones, refs, transcripts, notes) | `test_metadata_never_carries_sensitive_values` | pass |
| Approval requested → granted → resumed; timeout = failure event | `test_approval_events_and_failures` | pass |
| Dashboard numbers from the database; human intervention 0% → 50% | `test_dashboard_numbers_come_from_the_database` | pass |
| Simulated latency never counted as measured | `test_simulated_latency_is_never_reported_as_measured` | pass |
| 20 concurrent writers → unique seq, all persisted | `test_concurrent_writers_get_unique_increasing_seq` | pass |
| Pub/Sub adapter: JSON body + attributes; broker down → event still stored | `test_pubsub_adapter_*`, `test_broker_failure_*` | pass |
| **Event ordering** on the live feed | `test_live_feed_is_in_seq_order` | pass |
| **Reconnect** with after_seq replays exactly the missed events once, then live | `test_reconnect_replays_exactly_what_was_missed` | pass |
| **Missing events**: lost middle event filled before the next; lost tail caught up after 2 s quiet | `test_a_lost_event_in_the_middle_*`, `test_a_lost_tail_*` | pass |
| Duplicate deliveries skipped | `test_duplicate_live_events_are_skipped` | pass |
| Metrics endpoint explains every number | `test_metrics_endpoint_explains_every_number` | pass |

Total after Phase 7: **191 passed**. No latency number in this phase is simulated; first-reply latency appears only after real Gemini sessions.
