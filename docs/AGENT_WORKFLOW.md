# Pahunch – Agent workflow and delivery lifecycle

Language scope: the agent speaks and understands **Hinglish, Hindi, English, Marathi, Gujarati** only. If a driver speaks another
language, the agent replies in the driver's chosen language (from the app) and asks them to continue in one of the five.

## 1. Critical path (brief)

Driver speaks → Gemini Live → intent extraction → entity extraction → validation → policy checks → exception detection →
backend tool execution → human approval if required → final confirmation → 60-second undo.

## 2. Agent design (deck slides 7 and 9, X7)

```
                         ┌──────────────────────────────────────────┐
  driver audio ────────▶ │ pahunch_orchestrator (Gemini Live model)  │ ──▶ spoken reply in driver's language
                         │ listens, understands, plans, confirms     │
                         └──────┬───────────┬───────────┬──────────┬┘
                                │           │           │          │
                 ┌──────────────▼──┐ ┌──────▼──────┐ ┌──▼───────┐ ┌▼───────────────┐
                 │ delivery_closure│ │ cash_and_upi│ │ claims    │ │ policy_qa      │
                 │ find/propose/   │ │ amounts,    │ │ damage,   │ │ SOP answers    │
                 │ revise/confirm/ │ │ UPI balance,│ │ photo,    │ │ with citations │
                 │ cancel/undo     │ │ short pay   │ │ assessment│ │                │
                 └─────────────────┘ └─────────────┘ └──────────┘ └────────────────┘
```

For latency the voice turn uses **one** live model with all tools attached; "sub-agents" are tool groups with their own
instructions (ADK agents used as tools where it doesn't add a model round-trip). This is verified against the installed ADK in Phase 2.

Agent loop (deck slide 9): **Listen → Understand → Plan → Check → Act → Confirm**.

System instruction (summary): speak the driver's chosen language (one of the five); ≤ 2 short sentences per turn; never invent
quantities or amounts; always read back before money moves; ask one clarifying question when anything is missing or
confidence < 0.7; say clearly when the dispatcher must approve; never claim a real payment happened (sandbox).

## 3. Agent tools

| Tool | Sub-agent | Purpose | Calls | Mutates | Deck name (D9) |
|---|---|---|---|---|---|
| `get_route_context()` | delivery_closure | Today's stops, invoices, customer aliases | `routes.route` | No | – |
| `find_order(customer_hint)` | delivery_closure | "Sharma ji" / "शर्मा जी" → ORD-1042 | `routes.find_orders` | No | – |
| `propose_delivery(order_id, delivered_qty, damaged_qty, returned_qty, cash_rupees, upi_rupees?, upi_for_balance, confidence, notes)` | delivery_closure + cash_and_upi | Validate, run rules, create draft or approval | `deliveries.propose` | Draft only | `close_delivery` (step 1) |
| `revise_delivery(delivery_id, …changes)` | delivery_closure | Apply spoken correction, re-run rules | `deliveries.revise` | Draft only | – |
| `confirm_delivery(delivery_id)` | delivery_closure | After spoken "haan": POD, ledger, UPI link, claim | `deliveries.confirm` | **Yes** | `close_delivery` (step 2), `log_cash` |
| `cancel_delivery(delivery_id)` | delivery_closure | Driver says no | `deliveries.cancel` | Draft only | – |
| `undo_delivery(delivery_id)` | delivery_closure | Within 60 s | `deliveries.undo` | **Yes** (compensating) | – |
| `request_damage_photo(delivery_id)` | claims | Ask the app to open the camera | event to app | No | `raise_claim` (photo) |
| `get_claim_assessment(claim_id)` | claims | Read the vision result | `claims.get` | No | – |
| `book_redelivery(order_id, qty, preferred_slot)` | delivery_closure | Returned units (X6) | `tms.book_redelivery` | Yes | – |
| `get_approval_status(delivery_id)` | delivery_closure | Normally pushed; poll fallback | `deliveries.get` | No | `request_approval` (status) |
| `ask_policy(question)` | policy_qa | Grounded SOP answer + citations | `policy.ask` | No | – |
| `ops_summary(question)` | (dashboard / Enterprise, X8) | "Aaj ka short cash kitna hai?" | `routes.reconciliation`, metrics | No | – |

`request_approval` from the deck is **not** a tool the model can call freely: approvals are created only by the deterministic
rules inside `propose_delivery`/`revise_delivery`. That keeps the model from skipping or inventing approvals.

## 4. Delivery lifecycle (implemented in Phase 1)

```
                         propose_delivery
          (no delivery) ───────────────────▶ [rules run on the facts]
                                               │
           ┌───────────────────────────────────┼────────────────────────────────────┐
           │ any CLARIFY issue                 │ only APPROVAL issues               │ no issues
           ▼                                   ▼                                    ▼
   needs_clarification ──revise──▶ (re-run)  pending_approval                pending_confirmation
           │                                   │  │  dispatcher                     │   ▲
           │ cancel                            │  │  approves all                   │   │ revise (re-run rules;
           ▼                                   │  └────────────────────────────────▶│   │ may go back to
       cancelled ◀──────── cancel ─────────────┤                                    │   │ clarification/approval)
                                               │ dispatcher rejects any             │
                                               ▼                                    │ driver confirms ("haan")
                                           rejected                                 ▼
                                    (driver may propose again)                  committed ──undo ≤ 60 s──▶ undone
                                                                                    │                (order reopened)
                                                                                    │ after 60 s
                                                                                    ▼
                                                                          final (implicit: undo refused)
```

Legal transitions are enforced in `domain/state_machine.py`; anything else raises `ILLEGAL_DELIVERY_TRANSITION`.
Approval states: `pending → approved | rejected | expired` (expired when superseded by a correction or cancellation).

## 5. Exception catalogue

### 5.1 Business exceptions (deterministic rules, `domain/rules.py`)

| Code | Trigger | Severity | Outcome | Req |
|---|---|---|---|---|
| `qty_mismatch` | delivered + damaged + returned ≠ ordered | clarify | Agent asks "Kitne return hue?" | R4 |
| `overpayment` | cash + UPI > amount due | clarify | Agent re-checks amounts | R4 |
| `low_confidence` | understanding confidence < 0.7 | clarify | Agent asks to repeat; second failure → button flow / dispatcher | X2, X4 |
| `short_payment` | cash + UPI < amount due | approval | Dispatcher decides; ledger records short amount; outstanding increases | R9 |
| `high_value_damage` | damaged value > ₹5,000 | approval | Dispatcher decides; claim auto-approved if approved | X4 |
| `duplicate_order` | order already committed, or same customer + amount + day | approval | Dispatcher decides | R10 |
| `credit_limit_exceeded` (planned) | short payment pushes outstanding above credit limit | approval (detail on short_payment) | Shown on the approval card | X5 |
| `policy_exception` (planned) | e.g. cheque from a customer with `cheque_allowed = false` | approval or refuse | Agent cites the SOP | R15 |

### 5.2 Operational exceptions (errors the system must handle gracefully)

| Code | Situation | Handling |
|---|---|---|
| `DELIVERY_IN_PROGRESS` | A draft already exists for the order | Agent revises the existing draft instead |
| `ORDER_NOT_ASSIGNED_TO_DRIVER` | Driver names another driver's order | Agent says it's not on his route |
| `UNDO_WINDOW_EXPIRED` | Undo after 60 s | Agent explains; dispatcher can correct |
| `UNDO_BLOCKED_UPI_PAID` | Customer already paid the UPI link | Refund path via dispatcher |
| `IDEMPOTENCY_KEY_REUSED` | Same key, different request | Client bug; request refused |
| `ILLEGAL_*_TRANSITION` | Any out-of-order action | Refused, logged |
| Network drop (4G) | App loses socket mid-turn | App reconnects; retries are idempotent; draft survives |
| Gemini unavailable / timeout | Live session fails | App falls back to the button flow (same REST endpoints) |
| Provider failure (UPI/TMS) | Sandbox/real provider error | Whole commit rolls back; agent says "try again"; nothing half-saved |
| Photo upload fails | Bad network / camera denied | Claim stays `submitted` without photo; agent asks again later |

## 6. Pause and resume (R12)

1. `propose_delivery` returns `pending_approval` with approval ids.
2. Agent tells the driver; session status `paused_for_approval`; audio stream stays open, other questions allowed.
3. Dispatcher decides → `approval.decided` event (contains `session_id`).
4. Voice gateway injects the decision into the live session; agent resumes with read-back (approved) or explanation (rejected).

## 7. Undo (R14)

- Commit sets `undo_until = committed_at + 60 s`; the app shows a countdown.
- Undo in one transaction: reversal ledger entries · cancel UPI link · withdraw claim · void POD · order back to `assigned` ·
  invoice `open` · driver cash and customer outstanding restored · `delivery.undone` event.
- After 60 s, or if the customer already paid by UPI, undo is refused with a clear reason.

## 8. Phase 4 – end-to-end workflow (implemented)

Driver: *"Sharma Traders ka order deliver ho gaya, 40 cartons… nahi nahi, 38, do damage the. ₹12,000 cash liya, baaki UPI pe bhejo."*

Interpretation (read back before anything is saved): 38 accepted in good condition + 2 damaged = 40 = invoice quantity. Damaged cartons are not delivered and not billed.

| # | Brief step | Where it happens | Persisted as |
|---|---|---|---|
| 1 | Identify driver + active order | gateway session (driver) + `get_order_details` (route-scoped lookup) | `identify_driver` |
| 2 | Retrieve order and invoice | `get_order_details`, `get_invoice_details` | `retrieve_order`, `retrieve_invoice` |
| 3–5 | Corrected quantity 38, 2 damaged, accepted vs damaged | model passes the LAST value; `close_delivery(driver_confirmed=false)` creates/revises ONE draft | `capture_quantities` |
| 6 | Validate against invoice | rules (`domain/rules.py`) | `validate_quantities` |
| 7–8 | Cash; balance from invoice + payment data | rules: due = accepted × invoice unit price; balance = due − cash | `compute_balance` (+ `settlement.basis` text) |
| 9–10 | UPI link, damage claim | prepared in the draft, executed at commit | `upi_link`, `damage_claim` |
| 11–12 | Policy; short payment / approval | rules + policy ids (PAY-SHORT-01, DMG-CLAIM-01, CASH-LIMIT-01) | `policy_check`, `approval` |
| 13 | Execute eligible operations | driver's yes → `driver_confirm` → `confirm`: POD, ledger, payments, claim in ONE transaction | `driver_confirmation`, `record_cash`, `upi_link`, `damage_claim`, `execute` |
| 14 | Suspend if approval needed | the yes is stored (`driver_confirmed_at`), agent session suspended, nothing executed | `approval = waiting` |
| 15 | Resume after approval | `approvals.decide` → closure executes once automatically; gateway tells Gemini | `approval = done`, `execute = done` |
| 16 | Final summary | `final_summary` (delivery / claim / payment kept separate) | `final_summary` |

Rules enforced in code: damaged ≠ delivered (order becomes `partially_delivered`); never close twice (refusal + unique index); balances only from invoice values; a UPI link is `link_sent` until the sandbox webhook marks it paid; `reconciled` only when completed and fully paid; every step change is an audit event. If the driver changes a number after saying yes, the yes is cleared and must be given again. If the dispatcher approves before the yes, the agent still asks for the yes.

### UPI: link vs. paid at the shop (added after the team's real-mic test)
- "Baaki UPI pe bhejo" → a payment **link** is sent at commit; payment `link_sent` = pending until the gateway says paid.
- "Baaki UPI se mil gaya / QR se de diya" → `upi_paid_at_shop`: payment `reported` (provider `driver_reported`, ledger `upi_reported`), settlement `pending_verification`. It counts as received only after `POST /api/v1/payments/{id}/verify` (`received` → `paid`, reconciled) or becomes money owed by the shop (`not_received`).
- Undo wording: an undo reverses the saved closure; the order is open again – the agent must not say "cancelled".

## 9. Phase 5 – human in the loop (implemented)

| Trigger | Rule | What the driver hears | Approve | Reject / timeout |
|---|---|---|---|---|
| Short payment | collected < due | "Dispatcher se pooch raha hoon, ek minute" | closure runs once, short added to the shop's outstanding | nothing executed |
| Damage above ₹5,000 | damaged qty × unit price > ₹5,000 | same | closure + damage claim run once | nothing executed |
| Duplicate order | same shop + same amount closed today | same | continues to the driver's yes | nothing executed |
| Unclear audio | confidence < 0.7 on the **second** attempt (first time: "phir se boliye") | same | agent's understanding is read back; the yes is accepted even if the audio is still unclear | nothing executed |
| Same order closed twice | already committed | "Ye order pehle hi close ho chuka hai" | – (not overridable) | – |

Flow: rules create the approval → agent session `suspended` → dispatcher sees one card with all details (WebSocket) →
one click → `approval.decided` event → (a) dispatcher screens refresh, (b) driver app updates over `/ws/driver/events`,
(c) live voice session gets "[SYSTEM UPDATE]" and speaks → agent `active` again at the step where it stopped
(if the driver had already said yes, the closure executes immediately, once).

Timeout: 10 minutes (config). A background sweeper (every 15 s) and any late click expire it; the delivery becomes
`rejected` with the workflow step `approval = failed (timeout)`; no money, claim or ledger moves.
Decide once: identical repeat = no-op, conflicting decision = 409, concurrent clicks serialised by `SELECT … FOR UPDATE`.

## 10. Phase 6 – spoken confirmation and undo (implemented)
Before saving the agent reads `confirm_summary` (six facts) in the driver's language and waits for a clear yes; the save
call must repeat exactly the numbers that were read back (else `NUMBERS_CHANGED`). After saving it reads `final_summary`
and mentions the 60 s undo. Undo by voice ("undo", "galti ho gayi, wapas karo") → `undo_delivery_transaction`, or by the
app button → `POST /deliveries/{id}/undo`; either way the agent reads `undo_summary`. The server alone decides whether
the window is open. A UPI payment that has actually settled is never reversed – the driver is sent to the dispatcher.

## 11. Phase 7 – what the timeline shows for one voice delivery
session_started → audio_received → intent_understood (tool) → order_retrieved → invoice_validated → delivery_record_created
→ (correction_detected) → (approval_requested → approval_granted/rejected/expired → workflow_resumed) → cash_logged →
upi_link_generated → damage_claim_created → delivery_confirmed → (undo_requested → undo_completed); first_reply per turn.
