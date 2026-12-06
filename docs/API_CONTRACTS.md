# Pahunch – API and event contracts

Base path `/api/v1`. JSON, `snake_case`. Money in **integer paise**. Times ISO 8601 UTC.
Every mutating request must send `Idempotency-Key` (8–120 chars). Every response carries `X-Correlation-Id`.
Source of truth: FastAPI OpenAPI (`/openapi.json`, browsable at `/docs`). TypeScript mirror: `contracts/src/api.ts`.
Language codes accepted anywhere: `hinglish`, `hi-IN`, `en-IN`, `mr-IN`, `gu-IN`.

## 1. Error envelope

```json
{ "error": { "code": "UNDO_WINDOW_EXPIRED", "message": "The 60-second undo window has closed", "details": {} },
  "correlation_id": "6f1c…" }
```
Status codes: 400 business error · 403 not allowed · 404 not found · 409 conflict / illegal transition · 422 validation or key reuse · 503 degraded.

## 2. REST endpoints (Phase 2 – all implemented unless marked)

Full machine-readable spec: `docs/openapi.json` (see file), browsable at `/docs` and `/redoc` on a running backend.

| Service | Method | Path | Purpose |
|---|---|---|---|
| system | GET | `/health`, `/api/v1/meta` | Health + database; languages (5), undo window, thresholds |
| drivers | GET | `/api/v1/drivers` | Drivers with language and vehicle |
| drivers | GET | `/api/v1/drivers/{id}/route?date=` | A driver's stops for a day |
| drivers | GET | `/api/v1/drivers/{id}/orders/search?q=` | Spoken shop name → orders |
| **Delivery** | GET | `/api/v1/orders/{id}` · `/api/v1/orders/{id}/invoice` | Get order · get invoice |
| Delivery | POST | `/api/v1/deliveries/validate` | Validate quantities and run all rules – saves nothing |
| Delivery | POST | `/api/v1/deliveries/propose` | Create a delivery attempt (optional `items` per product, `session_id`) |
| Delivery | PATCH | `/api/v1/deliveries/{id}` | Correction |
| Delivery | POST | `/api/v1/deliveries/{id}/confirm` · `/cancel` · `/undo` | Close · cancel · undo ≤ 60 s |
| Delivery | GET | `/api/v1/deliveries/{id}` · `/api/v1/deliveries?date=&driver_id=` · `/api/v1/deliveries/{id}/undo-transactions` | Attempt · history · undo records |
| **Ledger** | GET | `/api/v1/ledger?delivery_id=&driver_id=` | Cash book entries |
| Ledger | GET | `/api/v1/customers/{id}/balance` | Outstanding, pending UPI, available credit |
| Ledger | GET | `/api/v1/reconciliation?date=` | Live reconciliation per driver |
| Ledger | POST | `/api/v1/reconciliation/close-day` | Freeze a driver's day (idempotent per driver + day) |
| Ledger | GET | `/api/v1/reconciliation/records?date=` | Frozen records |
| **UPI** | GET | `/api/v1/payments/{id}` · `/api/v1/payments/by-reference/{ref}` | Payment / link status |
| UPI (sandbox) | POST | `/sandbox/upi/payment-links/{ref}/simulate-payment` | Demo: the shop pays (stands in for the gateway webhook) |
| **Claims** | GET | `/api/v1/claims?status=` · `/api/v1/claims/{id}` | Claims · claim with its approval |
| Claims | POST | `/api/v1/claims/{id}/photo` (multipart `photo`) | Upload JPEG/PNG/WebP ≤ 8 MB, content-checked, same photo = no-op |
| Claims | GET | `/api/v1/claims/{id}/photo` | Download the photo |
| **Approval** | GET | `/api/v1/approvals?status=pending\|all` | Queue |
| Approval | POST | `/api/v1/approvals/{id}/decision` | Approve/reject; resumes the suspended agent session |
| **Policy** | GET | `/api/v1/policies?category=` · `/api/v1/policies/{code}` | Rules with source and conditions |
| Policy | POST | `/api/v1/policies/ask` | Question (any of the 5 languages) → summary + citation |
| Policy | POST | `/api/v1/policies/{code}/check` | Evaluate conditions for a concrete case |
| agent | POST | `/api/v1/agent/sessions` · `/api/v1/agent/sessions/{id}/end` | Start · end a session |
| agent | GET | `/api/v1/agent/sessions/{id}` | Status (active/suspended/ended) and actions with timings |
| ops | GET | `/api/v1/timeline` · `/api/v1/audit/verify` | Audit log · hash-chain check |
| demo | POST | `/api/v1/demo/reset` | Reset demo data (refused in the cloud unless `PAHUNCH_ALLOW_RESET=1`) |
| planned | POST | `/api/v1/auth/driver-login`, `/api/v1/ops/ask`, `/api/v1/deliveries/{id}/redelivery`, `/api/v1/metrics` | Later phases |

All writes require `Idempotency-Key`. Shapes are in `backend/app/services/schemas.py` and mirrored in `contracts/src/api.ts`.

## 3. WebSocket contracts

### 3.1 `/ws/driver/{session_id}` – voice (Phase 3)

Client → server

| Frame | Shape |
|---|---|
| binary | PCM16 mono 16 kHz, ~40 ms chunks |
| `start` | `{type:"start", driver_id, language: "hinglish"\|"hi-IN"\|"en-IN"\|"mr-IN"\|"gu-IN", token}` |
| `interrupt` | `{type:"interrupt"}` (barge-in from the UI) |
| `confirm` / `cancel` / `undo` | `{type, delivery_id}` (button fallback) |
| `photo_uploaded` | `{type:"photo_uploaded", claim_id}` |
| `stop` | `{type:"stop"}` |

Server → client

| Frame | Shape |
|---|---|
| binary | PCM16 mono 24 kHz agent audio |
| `transcript` | `{type, role:"driver"\|"agent", text, final: bool, language}` |
| `agent_state` | `{type, state:"listening"\|"thinking"\|"speaking"\|"paused_for_approval"}` |
| `delivery_draft` | `{type, delivery: Delivery}` |
| `approval_pending` | `{type, delivery_id, approvals: Approval[]}` |
| `approval_decided` | `{type, delivery_id, decision, delivery_status}` |
| `delivery_committed` | `{type, delivery: Delivery}` (includes `undo_until`) |
| `delivery_undone` | `{type, delivery: Delivery}` |
| `request_photo` | `{type, delivery_id, claim_id}` |
| `latency` | `{type, first_audio_ms, tool_ms, turn_id}` |
| `error` | `{type, code, message}` |

### 3.2 `/ws/dispatcher` – live timeline (✅ implemented)

Server → client: first `{type:"history", events: AuditEvent[]}` (last 50), then `{type:"event", event: AuditEvent}` per committed event.
Planned additions (Phase 5): `{type:"metrics_tick", …}`.

## 4. Event contract (audit log = timeline = Pub/Sub message)

Every event has: `id, ts, actor_type (driver|agent|dispatcher|system|provider), actor_id, action, entity_type, entity_id,
correlation_id, payload, hash` (plus `prev_hash` in the database). Published only **after** the database commit.

| Action | Entity | Payload (main fields) | Emitted by | Status |
|---|---|---|---|---|
| `delivery.proposed` | delivery | order_code, status, delivered, damaged, cash_paise, upi_paise, short_paise, issues[] | deliveries.propose | ✅ |
| `delivery.revised` | delivery | order_code, changed{field:[before,after]}, status, issues[] | deliveries.revise | ✅ |
| `delivery.committed` | delivery | order_code, cash_paise, upi_paise, short_paise, damaged, undo_until | deliveries.confirm | ✅ |
| `delivery.cancelled` | delivery | order_code, reason | deliveries.cancel | ✅ |
| `delivery.undone` | delivery | order_code, seconds_left | deliveries.undo | ✅ |
| `approval.requested` | approval | delivery_id, kind, reason, order_code | rules via services | ✅ |
| `approval.approved` / `approval.rejected` | approval | delivery_id, kind, note | approvals.decide | ✅ |
| `approval.decided` | delivery | approval_id, kind, decision, delivery_status, session_id | approvals.decide (agent resume) | ✅ |
| `approval.expired` | approval | note | corrections / cancel | ✅ |
| `ledger.cash_collected` / `ledger.short_payment` / `ledger.upi_requested` / `ledger.reversal` | delivery | amount_paise, order_code | deliveries | ✅ |
| `tms.pod_recorded` / `tms.pod_voided` | order | order_code, pod_ref | sandbox TMS | ✅ |
| `upi.link_created` / `upi.link_cancelled` / `upi.payment_received` | delivery | ref, amount_paise | sandbox UPI | ✅ |
| `claim.opened` / `claim.withdrawn` | claim | damaged_qty, amount_paise, provider_ref, status | deliveries | ✅ |
| `claim.photo_uploaded` | claim | delivery_id, sha256, bytes, content_type | claims service | ✅ |
| `claim.assessed` | claim | assessment, confidence | Phase 6 | planned |
| `delivery.undo_refused` | delivery | code, reason | delivery service | ✅ |
| `reconciliation.closed` | driver | route_date, status, expected_paise | ledger service | ✅ |
| `redelivery.booked` | order | qty, slot, ref | Phase 2 | planned |
| `agent.session_started` / `agent.session_ended` / `agent.paused` / `agent.resumed` | session | language, channel, delivery_id, decision | agent sessions | ✅ |
| `agent.turn` | session | transcript, first_audio_ms, tool_ms | Phase 3 | planned |
| `policy.answered` | session | question, citations | Phase 2 | planned |

## Phase 4 changes
- `POST /api/v1/deliveries/{id}/confirm` now means "the driver said yes": executes immediately when ready; while a dispatcher approval is pending it stores the yes and the closure executes automatically, once, on approval; on an already-closed order it returns the saved closure.
- `POST /api/v1/deliveries/propose` on an order that already has a saved closure → `409 ORDER_ALREADY_CLOSED` (audited as `delivery.duplicate_blocked`).
- `DeliveryOut` gains `driver_confirmed_at`, `settlement` (delivery / claim / payment, `reconciled`, `basis`), `workflow` (15 steps) and `final_summary`.
- `/ws/driver` sends `{"type":"workflow_update","status","order","by"}` when a dispatcher decision changes a delivery of the session.
- `GET /` redirects to `/voice-lab`.

## Phase 5 changes
* `GET /api/v1/approvals` and new `GET /api/v1/approvals/{id}` return `context` (driver, customer, order, invoice, quantities,
  due/cash/UPI/short/damage in paise, shop outstanding, `driver_confirmed`, `read_back`, `requested_action`, `on_approve`,
  `on_reject`), `expires_at`, `decided_by`, `decided_by_name`.
* `POST /api/v1/approvals/{id}/decision` – body `{decision: "approve"|"reject", note?, dispatcher_id?}` (no delivery data needed).
  Same decision again → 200 with the original decision. Different decision after one was made → **409 `APPROVAL_ALREADY_DECIDED`**
  (`details.decided_by`, `details.decided_at`). After the timeout → **409 `APPROVAL_EXPIRED`**. Unknown dispatcher → **422 `DISPATCHER_NOT_FOUND`**.
  No `dispatcher_id` → the dispatcher on duty (demo: Meera Joshi) is recorded.
* New WebSocket **`/ws/driver/events?driver_id=<uuid>`**: `{"type":"hello"}` then, for every change to one of that driver's deliveries,
  `{"type":"event","action":"approval.requested|approval.decided|approval.expired|delivery.committed|…","payload":{…},"delivery":DeliveryOut}`.
* Event `approval.decided` payload now has `decision` = `approved|rejected|expired`, `driver_id`, `order_code`, `note`.
* Settings: `PAHUNCH_APPROVAL_TIMEOUT_SECONDS` (600), `PAHUNCH_APPROVAL_SWEEP_SECONDS` (15; off in tests).

## Phase 6 changes
* `DeliveryOut.confirmation` = `{delivered_qty, damaged_qty, unit, cash_paise, upi_requested_paise, upi_kind: none|sandbox_link|paid_at_shop,
  pending_approvals[], approval_status, claim_status, spoken}`; `read_back` now ends with "Approval: … Claim: …".
* `DeliveryOut.undo_seconds_left` (server clock, `0` = closed, `null` unless committed), `undo_summary` (when undone), `server_time`.
* `POST /deliveries/{id}/undo`: repeat → 200 with the same undone delivery; after the window → 409 `UNDO_WINDOW_EXPIRED`;
  settled UPI → 409 `UNDO_BLOCKED_UPI_PAID`. Every request (completed or refused) is in `GET /deliveries/{id}/undo-transactions`.

## Phase 7 changes
* `GET /api/v1/ops/events?after_seq&before_seq&limit&delivery_id&newest_first` → `[{seq, event_id, ts, type, session_id, driver_id,
  order_id, delivery_id, duration_ms, status: ok|error, source: backend|live, metadata}]`.
* `GET /api/v1/ops/metrics?day=` → the 10 dashboard numbers + `definitions`; `first_reply_latency` has `measured_count`,
  `p50_ms`, `p90_ms`, `avg_ms`, `simulated_count`, `note` (null values when nothing was measured).
* WebSocket `/ws/ops?after_seq=<n>` → `{"type":"hello","last_seq","replayed"}` then `{"type":"event","event":{…},"filled"?:true}` in seq order.
* Event types: session_started, audio_received, intent_understood, correction_detected, order_retrieved, invoice_validated,
  delivery_record_created, cash_logged, upi_link_generated, damage_claim_created, approval_requested, approval_granted,
  approval_rejected, approval_expired, workflow_resumed, delivery_confirmed, undo_requested, undo_completed, first_reply.
* Settings: `PAHUNCH_EVENT_BROKER=local|pubsub`, `PAHUNCH_PUBSUB_TOPIC`.
