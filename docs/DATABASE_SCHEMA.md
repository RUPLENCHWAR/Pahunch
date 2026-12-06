# Pahunch – Database schema (PostgreSQL 16)

Implemented in Phase 2 as one migration: `backend/migrations/versions/20261205_291ac75c7534_pahunch_schema.py`
(the earlier two migrations were squashed into it before any deployment). Models: `backend/app/data/models.py`.

Conventions: money is `BIGINT` **paise** · times are `TIMESTAMPTZ` (UTC) · ids are UUIDs · every table that changes has
`created_at` and `updated_at` · language columns only accept `hinglish`, `hi-IN`, `en-IN`, `mr-IN`, `gu-IN` (CHECK constraint).

## The 15 requested entities

| # | Table | Purpose | Key columns | Relationships |
|---|---|---|---|---|
| 1 | `distributors` | The MSME distributor running the depot | name, depot_name, city, gstin | 1–* drivers, dispatchers, customers, orders, company_policies |
| 2 | `drivers` | Drivers | code (D-101), name, phone, preferred_language, vehicle_number, vehicle_type, pin_hash, cash_in_hand_paise, active | *–1 distributor |
| 3 | `customers` | Shops | name, aliases[], city, credit_limit_paise, outstanding_paise, cheque_allowed | *–1 distributor |
| 4 | `orders` | Today's stops (TMS mirror) | code, route_date, stop_seq, status | *–1 customer, driver, distributor; 1–* order_lines; 1–1 invoice |
| 5 | `invoices` | One per order | number, amount_paise, status | 1–1 order |
| 6 | `delivery_attempts` | One attempt to close an order | delivered/damaged/returned_qty, due/cash/upi/short/damage_value_paise, confidence, issues (jsonb), status, pod_ref, idempotency_key, committed_at, undo_until | *–1 order, driver, agent_session; 1–* delivery_items, payments, approvals, damage_claims, ledger_entries, undo_transactions |
| 7 | `delivery_items` | Per order line in an attempt | sku, ordered_qty, delivered_qty, damaged_qty, returned_qty, unit_price_paise | *–1 delivery_attempt, order_line, product |
| 8 | `payments` | Cash received or (sandbox) UPI link | method (cash/upi), amount_paise, status (received/link_sent/paid/cancelled/expired/reversed), provider, provider_ref, short_url, expires_at, paid_at, idempotency_key | *–1 delivery_attempt, customer |
| 9 | `damage_claims` | Damage claims + photo | damaged_qty, amount_paise, photo_uri, photo_sha256, photo_content_type, photo_uploaded_at, ai_assessment, ai_confidence, provider_ref, status | *–1 delivery_attempt |
| 10 | `approvals` | Human-in-the-loop queue | kind, reason, payload (jsonb), status, requested_at, decided_by, decided_at, decision_note | *–1 delivery_attempt, dispatcher |
| 11 | `agent_sessions` | One driver ↔ agent conversation | language, channel (app/phone/demo), status (active/suspended/ended), suspended_reason, started_at, ended_at | *–1 driver, order; 1–* agent_actions, delivery_attempts |
| 12 | `agent_actions` | Each agent step with timing | action, input, output, status (ok/error/paused/resumed), duration_ms | *–1 agent_session, delivery_attempt |
| 13 | `audit_logs` | Append-only, hash-chained audit trail + live timeline | ts, actor_type, actor_id, action, entity_type, entity_id, correlation_id, payload, prev_hash, hash | references any entity by (entity_type, entity_id) |
| 14 | `undo_transactions` | Every undo (completed or refused) | status, reason, seconds_left, reversed_ledger_ids, cancelled_payment_ids, withdrawn_claim_ids, voided_pod_ref | *–1 delivery_attempt |
| 15 | `company_policies` | Company rules with sources | code, category, title, rule_text, summaries (5 languages), conditions (jsonb), keywords[], source_document, source_section, version, effective_from, active | *–1 distributor |

## Supporting tables

| Table | Purpose |
|---|---|
| `dispatchers` | Ops staff who decide approvals |
| `products`, `order_lines` | What each order contains, with unit prices |
| `ledger_entries` | Append-only cash book: cash_collected, upi_requested, upi_received, short_payment, reversal |
| `reconciliation_records` | A driver's day frozen by the dispatcher (unique per driver + day) |
| `idempotency_keys` | Stored first responses for safe HTTP retries |
| `sandbox_upi_payments`, `sandbox_tms_pods`, `sandbox_claims` | State of the mock external systems |

| `workflow_steps` (Phase 4) | One row per delivery per workflow step (15 steps, `seq`, `status` pending/done/waiting/blocked/skipped/failed/reversed, `detail` JSONB); unique (delivery_id, step) |

Phase 4 also added `delivery_attempts.driver_confirmed_at` (the driver's yes, kept while waiting for a dispatcher) and the partial unique index `uq_delivery_one_committed_per_order` (one saved closure per order). Migration `20261205_17231d160b21_phase4_workflow_steps`.

## Indexes (beyond primary and unique keys)

`orders(driver_id, route_date, stop_seq)` · `delivery_attempts(order_id)`, `(driver_id, created_at)`, `(status)`, `(session_id)` ·
partial unique `delivery_attempts(order_id) WHERE status in (needs_clarification, pending_approval, pending_confirmation)` ·
`delivery_items(delivery_id)` · `payments(delivery_id)` · `ledger_entries(delivery_id)`, `(customer_id)`, `(driver_id, created_at)` ·
`approvals(delivery_id)`, `(status, requested_at)` · `damage_claims(delivery_id)` · `agent_sessions(driver_id, started_at)` ·
`agent_actions(session_id, created_at)` · `audit_logs(entity_type, entity_id)`, `(correlation_id)` · `undo_transactions(delivery_id)` ·
foreign-key indexes on `drivers`, `dispatchers`, `customers`, `company_policies` (distributor_id), `order_lines(order_id)`.

## Constraints enforced by the database

- `ledger_entries` and `audit_logs`: UPDATE/DELETE blocked by trigger `pahunch_forbid_change()` (tested).
- Status/kind/method/channel/language columns limited by CHECK constraints (values listed in the models).
- Non-negative money and quantities; payments > 0; a UPI payment must have a provider reference and link.
- A ledger reversal must point at the entry it reverses (`ck_ledger_reversal_ref`).
- Unique: driver code, order code, invoice number, idempotency keys, provider references, policy code,
  (delivery_id, order_line_id) in delivery_items, (driver_id, route_date) in reconciliation_records.

## Seed data (Sharma Traders scenario)

`python -m app.data.seed --reset`: Indore Central Distributors; dispatcher Meera Joshi; 5 drivers, one per language
(Ravi – Hinglish, Arjun – Hindi, Sana – Marathi, Kiran – Gujarati, Neha – English); 8 shops with aliases, credit limits and
opening balances; 6 company policies; Ravi's route: ORD-1041 Gupta (clean), **ORD-1042 Sharma Traders (40 × atta, ₹20,000)**,
ORD-1043 Patel (damage > ₹5,000), ORD-1044 Joshi (short payment that breaches its credit limit), ORD-1045 Mehta (duplicate demo).

## Phase 5
No new tables or columns. `approvals.decided_by` (FK → dispatchers) and `decided_at` are now always filled for
approve/reject; timeouts set `status='expired'`, `decided_at`, `decision_note` ("No dispatcher decision within 10 min – timed out")
and leave `decided_by` empty (the system expired it). Expiry time = `requested_at + PAHUNCH_APPROVAL_TIMEOUT_SECONDS`.

## Phase 7 – `ops_events` (migration 4829eb7a1d3c)
`seq` BIGSERIAL PK (order; gaps possible after aborted transactions), `event_id` UUID unique, `ts`, `type` (check list),
`session_id`, `driver_id`, `order_id`, `delivery_id` (UUID, nullable – no FKs so analytics never blocks deletes of demo data),
`duration_ms`, `status` ok|error, `source` backend|live, `audit_id` (source audit row), `metadata` JSONB (filtered).
Indexes: ts, (type, ts), delivery_id.
