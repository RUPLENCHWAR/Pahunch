# Pahunch – Product Requirements

> "Bolo, aur delivery close." A voice-first agentic workflow that lets an Indian
> last-mile driver close a delivery end to end from one spoken sentence.

**Language scope (team decision, 5 Dec 2026): Hinglish, Hindi, English, Marathi, Gujarati — nothing else.**
Tamil, Tanglish and Kannada appear in the submission deck (slides 4, 5, 6, 11), an earlier brief and the
judges' feedback; they are explicitly **out of scope**. Every phase re-checks this (see the checklist in `IMPLEMENTATION_STATUS.md`).

## 1. Sources (in priority order)

| # | Source | Used for |
|---|---|---|
| S-A | Team engineering brief (5 Dec 2026) and team decisions in chat | 18 mandatory requirements, interfaces, engineering rules, language scope |
| S-B | Idea submission deck `BUG_BUSTERS_Pahunch_Idea_Submission` (12 slides) + four form answers (3 Dec 2026) | Features, architecture, process flow, wireframes, metrics |
| S-C | Shortlist feedback from the judges (4 Dec 2026) | Sub-second latency, camera damage-check accuracy in noisy truck cabs, live UPI/order sandbox |
| S-D | Hackathon brief for PS 02 | Expected demo outputs |

Conflicts are resolved in §6 (decisions), never silently.

## 2. Users and setting

| User | Device / channel | Setting | Source |
|---|---|---|---|
| Driver / delivery associate (MSME distributor, 3PL) | Low-cost Android phone (~₹6,000, 4G), React Native app; plain phone call as a later fallback | Truck cab, shop counter, busy market; noisy, hands busy | S-B slides 2, 3, 6 |
| Dispatcher / ops manager | Laptop browser (dispatcher dashboard) | Depot office | S-B slides 6, 7 |
| Finance / ops lead | Gemini Enterprise (later phase) | Office | S-B slide 9 |

## 3. Functional requirements

### 3.1 Mandatory (R1–R18, from S-A)

| ID | Requirement | Acceptance criterion | Source |
|---|---|---|---|
| R1 | Code-switched voice: **Hinglish, Hindi, English, Marathi, Gujarati** | Scripted utterances in each of the 5 languages are understood; reply is in the driver's chosen language; shop names in Devanagari/Gujarati script resolve | S-A, team decision |
| R2 | Real-time voice interaction | Streaming audio both ways via Gemini Live native audio; no record-then-upload | S-A, S-B 5, 9 |
| R3 | Interruptions and mid-sentence corrections | Barge-in stops agent speech within one audio chunk; "40… nahi, 38" results in 38 | S-A, S-B 2, 4 |
| R4 | Delivery and invoice validation | Quantity, amount and customer checked against order/invoice; mismatches flagged before anything is saved | S-A, S-B 3, 5 |
| R5 | Delivery record creation | Committed delivery + proof of delivery in the (mock) TMS | S-A |
| R6 | Cash ledger updates | Append-only ledger entry; driver cash-in-hand updated | S-A |
| R7 | UPI payment-link generation (mocked) | Sandbox link for the balance amount; status tracked to paid/cancelled | S-A, S-C |
| R8 | Damage claim creation and photo upload | Claim with quantity and value; agent asks for a photo; photo stored; AI assessment attached | S-A, S-B 2, 9 |
| R9 | Short-payment detection | Collected < amount due → dispatcher approval | S-A, S-B 2, 5 |
| R10 | Duplicate-order detection | Same order closed again, or same customer + amount + day → flagged | S-A, S-B 4, 5 |
| R11 | Human-in-the-loop dispatcher approval | Approve/reject in dashboard; rejection stops the closure | S-A, S-B 4, 6 |
| R12 | Agent pause and resume | Agent waits for the decision, then continues by voice without the driver repeating himself | S-A, S-B 4, 5 |
| R13 | Spoken read-back | Summary spoken before any money moves; driver confirms by voice or button | S-A, S-B 2, 4 |
| R14 | 60-second undo | Compensating reversal within 60 s; refused after | S-A, S-B 2, 4 |
| R15 | Policy Q&A with source references | "Cheque le sakta hoon?" answered from SOPs with document + section | S-A, S-B 4, 9 |
| R16 | Live dispatcher action timeline | Every step visible on the dashboard within ~1 s | S-A, S-B 3, 4, 11 |
| R17 | Latency and execution metrics | Time to first audio, tool time, closure time, automation rate measured and shown | S-A, S-B 6, 11 |
| R18 | Audit trail for every operation | Append-only, tamper-evident log with actor and correlation id | S-A |

### 3.2 Additional requirements from the deck and judges (X1–X12)

| ID | Requirement | Acceptance criterion | Source | Priority |
|---|---|---|---|---|
| X1 | Camera damage check with measured accuracy | Gemini vision returns damaged/intact, estimated count, confidence; accuracy reported on a labelled photo set | S-C, S-B 9 | Must (judges) |
| X2 | Noise resilience in truck-cab conditions | S1/S2 pass with recorded truck-cab and market noise at 3 levels; confidence < 0.7 → clarifying question | S-C, S-B 5, 11 | Must (judges) |
| X3 | Live UPI/order sandbox | Provider-like sandbox: own references, idempotent create, async payment callback, cancel | S-C | Must (judges) |
| X4 | Exception thresholds | Damage > ₹5,000 → approval; confidence < 0.7 → clarify | S-B 5 | Must |
| X5 | Credit-limit check | Short payment that pushes customer outstanding above credit limit is called out in the approval | S-B 3, 5 | Should |
| X6 | Re-delivery booking | Returned/refused units can be booked for re-delivery in the same spoken turn | S-B 3, 4 | Should |
| X7 | Multi-agent design | Orchestrator + sub-agents: delivery closure, cash & UPI, claims, policy Q&A | S-B 7, 9 | Should |
| X8 | Ops questions in natural language | "Aaj ka short cash kitna hai?" answered from live data (dashboard first; Gemini Enterprise later) | S-B 9 | Should |
| X9 | Gemini Enterprise registration | Same agent available to ops staff in Gemini Enterprise with grounded data stores | S-B 7, 9 | Could (licence, D6) |
| X10 | Phone-call channel (SIP) | Driver without a smartphone closes a delivery by calling | S-B 3, 6, 7 | Could (later) |
| X11 | Events to BigQuery + Looker Studio | Event export for audit and ROI analysis | S-B 5, 8 | Later (brief says later phase) |
| X12 | Guardrails | Model Armor (prompt-injection/jailbreak filtering) on agent input; DLP masking of phone numbers in logs | S-B 8 | Should |

## 4. Interface requirements

**A. Driver app** – large mic · listening/speaking indicators · live transcript · language selection (5 languages) · delivery summary · correction handling · cash and UPI breakdown · damage-claim status + camera · confirm/cancel · 60-second undo countdown · latency indicator · stop list for the day.

**B. Dispatcher dashboard** – pending approvals (short payment, damage, duplicate) with approve/reject · delivery and driver details · live event timeline · delivery history · cash reconciliation · operational metrics · sandbox controls for the demo (simulate UPI payment).

## 5. Non-functional requirements

| ID | Category | Requirement | How measured |
|---|---|---|---|
| N1 | Latency | p50 time to first agent audio < 800 ms; p95 < 1.5 s | Instrumented in voice gateway (Phase 3), live runs |
| N2 | Latency | Delivery closure (speech start → committed) < 30 s for clean cases | `agent_turns` + delivery timestamps |
| N3 | Automation | > 90% of deliveries closed without a human step (demo route and synthetic batch) | `/metrics` |
| N4 | Correctness | Money is integer paise; no float arithmetic; totals reconcile to the paisa | Unit tests, reconciliation test |
| N5 | Safety | No money moves without read-back confirmation or approval; illegal state transitions impossible | State-machine tests |
| N6 | Idempotency | Every mutation safe to retry (network drops on 4G) | Retry tests |
| N7 | Auditability | Every mutation logged, hash-chained, append-only at the database level | Chain verification + trigger tests |
| N8 | Security | Gemini credentials server-side only (Vertex AI service account); secrets in env/Secret Manager; CORS restricted; no PII in URLs | Code review, config |
| N9 | Privacy | Phone numbers masked in logs; claim photos in a private bucket with signed URLs; audio not stored by default | Review, Phase 6/7 |
| N10 | Device | Driver app usable on a low-cost Android phone over 4G; audio chunks small (~40 ms PCM16) | Device test |
| N11 | Accessibility | Large touch targets, high contrast, screen-reader labels; voice-first so literacy isn't required | Review |
| N12 | Reliability | Clear error and retry states in both apps; backend health check; graceful degradation when Gemini is unavailable (button flow still works) | Manual + tests |
| N13 | Observability | Correlation id on every request and event; structured logs; latency metrics | Phase 3, 7 |
| N14 | Cost | Prototype within the hackathon credits (~$70 estimate, deck slide 10); budget alert set | Billing console |
| N15 | Language scope | Exactly 5 languages: Hinglish, Hindi, English, Marathi, Gujarati | `test_meta_lists_languages_and_thresholds` |

## 6. Decisions and open questions

| ID | Topic | Status / default |
|---|---|---|
| D1 | Languages | ✅ **Decided by the team (5 Dec 2026):** Hinglish, Hindi, English, Marathi, Gujarati only. Tamil, Tanglish, Kannada out of scope. Demo: Hinglish + Marathi + Gujarati (Hindi, English also supported) |
| D2 | Deadline vs scope | Prototype due Sun 6 Dec 2026, 11:59 PM IST. Demo-critical path first; "Should/Could" items flagged if not finished |
| D3 | Driver app technology | ✅ React Native (Expo, TypeScript) per team; also runs in the browser (`expo start --web`), which covers the brief's "React PWA" option. Voice needs an Expo development build (native audio module) |
| D4 | UPI sandbox | High-fidelity mock provider behind an interface; a payment gateway's test mode can be added if the team supplies test keys |
| D5 | Where code runs | Code in the team's `Desktop/Pahunch` folder + GitHub repo (link pending). Live Gemini tests and deployment from Google Cloud Shell or the team's Mac (build workspace can't reach Google APIs) |
| D6 | Gemini Enterprise | Per-user licence may not be covered by credits → Could; dashboard covers X8 first |
| D7 | Authentication | Demo driver code + PIN for the prototype; Firebase Auth behind an interface later |
| D8 | Pub/Sub, BigQuery | In-process event bus with Pub/Sub adapter; BigQuery export later (brief says later phase) |
| D9 | Deck tool names vs ours | Deck names `close_delivery`, `log_cash`, `raise_claim`, `request_approval`; our tools split these into propose/confirm steps for safety. Mapping in `AGENT_WORKFLOW.md` |
| D10 | Deck example amounts | Deck shows "UPI ₹6,400"; seeded data gives ₹7,000 (40 cartons × ₹500, 38 good). Illustrative only |
