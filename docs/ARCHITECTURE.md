# Pahunch – Architecture

Language scope: Hinglish, Hindi, English, Marathi, Gujarati.

## 1. System overview

```
 ┌───────────────────────┐   WebSocket: PCM16 audio + JSON control   ┌───────────────────────────────────────────────┐
 │ A. Driver app          │ ────────────────────────────────────────▶ │ Backend – FastAPI on Cloud Run                │
 │ React Native (Expo)    │ ◀──────────────────────────────────────── │                                               │
 │ Android + web          │   agent audio, transcript, state, latency │  realtime/  voice gateway ───────────────────┼─▶ Gemini Live API (native audio, Vertex AI)
 └───────────────────────┘   REST: route, photo upload, undo         │  agent/     orchestrator + sub-agents (ADK) ─┼─▶ Gemini Flash (reasoning) / Pro (vision)
                                                                     │  api/       REST v1 + sandbox + /ws/dispatcher│
 ┌───────────────────────┐   REST + WebSocket events                 │  services/  use cases (transactions)         │
 │ B. Dispatcher dashboard│ ◀──────────────────────────────────────▶ │  domain/    pure rules + state machine       │
 │ React + TS (Vite)      │                                           │  data/      SQLAlchemy models, migrations ───┼─▶ PostgreSQL 16 (Cloud SQL)
 └───────────────────────┘                                           │  events/    audit log + event bus ───────────┼─▶ Pub/Sub → BigQuery (later)
                                                                     │  storage/   claim photos ────────────────────┼─▶ Cloud Storage (private, signed URLs)
                                                                     │  providers/ interfaces + sandbox mocks        │
                                                                     └───────────────────────────────────────────────┘
```

## 2. Layering rules (brief rule 7)

| Layer | Folder | May depend on | Must not |
|---|---|---|---|
| UI | `mobile/`, `dispatcher/` | `contracts/` | call Gemini, hold secrets, contain business rules |
| API | `backend/app/api`, `backend/app/realtime` | services, schemas | contain business rules |
| AI orchestration | `backend/app/agent` | services (through tools only) | touch the database directly |
| Use cases | `backend/app/services` | domain, data, events, providers | know about HTTP or Gemini |
| Domain | `backend/app/domain` | nothing (pure Python) | do I/O |
| Data access | `backend/app/data` | SQLAlchemy | contain business rules |
| External systems | `backend/app/providers` | – | be called from UI or agent directly |

The agent changes state **only through tools**, and each tool calls one use case. So every mutation is validated, idempotent and audited whether it comes from voice, the dashboard or a test.

## 3. Data flows

### 3.1 Clean delivery (voice → committed)

```
Driver       App              Voice gateway        Gemini Live        Agent tools / services        DB / providers      Dashboard
  │ speaks     │                    │                    │                       │                          │                │
  │──────────▶ │ PCM16 40 ms ──────▶│ ──── audio ──────▶ │                       │                          │                │
  │            │ ◀── transcript ────│ ◀── transcript ────│                       │                          │                │
  │            │                    │ ◀── tool call: find_order("Sharma ji") ───▶│ routes.find_orders ─────▶│ read           │
  │            │                    │ ◀── tool call: propose_delivery(…) ───────▶│ deliveries.propose ─────▶│ rules → draft  │──event──▶│
  │            │ ◀── delivery_draft ─│                    │                       │                          │                │
  │ ◀─ audio ──│ ◀── agent audio ───│ ◀── read-back ─────│                       │                          │                │
  │ "haan"     │──────────────────▶ │ ─────────────────▶ │                       │                          │                │
  │            │                    │ ◀── tool call: confirm_delivery ──────────▶│ deliveries.confirm ─────▶│ POD, ledger,   │──events─▶│
  │            │ ◀ delivery_committed (undo_until) ──────│                       │                          │ UPI, claim     │
  │ ◀─ audio ──│ ◀── "Ho gaya…" ────│                    │                       │                          │                │
```

### 3.2 Exception with approval (pause and resume, R11–R12)

```
propose_delivery → rules find short payment → delivery = pending_approval, approval row created
   → event approval.requested ──▶ dashboard shows card
   → agent: "Dispatcher se approval le raha hoon…" ; session = paused_for_approval (stream stays open)
Dispatcher clicks Approve → approvals.decide → delivery = pending_confirmation → event approval.decided
   → voice gateway (subscribed to the event bus) injects "approval granted" into the live session
   → agent resumes: read-back → driver "haan" → confirm_delivery → committed
```

**Phase 5 additions:** approvals carry their full context (one-click decision); a background sweeper in the
FastAPI lifespan expires undecided approvals after 10 min (nothing executed); decisions are serialised by a row lock
and recorded with the dispatcher's id and time; the driver app listens on `/ws/driver/events` (filtered by driver)
instead of polling.

### 3.3 Damage photo (R8, X1)

```
propose/confirm with damaged_qty > 0 → agent calls request_damage_photo → app opens camera
App uploads photo (REST, multipart) → storage (Cloud Storage) → vision service (Gemini Pro)
   → ai_assessment {damaged: bool, count, severity, confidence} saved on the claim
   → mismatch with spoken count or low confidence → flagged for the dispatcher
```

### 3.4 Undo (R14)

```
App countdown (undo_until) → driver taps Undo or says "undo karo" → deliveries.undo
   → reversal ledger entries, UPI link cancelled, claim withdrawn, POD voided, order reopened → events
```

## 4. External services that are mocked

| Real-world system | Mock | Interface | Behaviour imitated | Real replacement later |
|---|---|---|---|---|
| UPI payment gateway | `providers/sandbox.SandboxUpi` + `sandbox_upi_payments` table | `UpiProvider` | Own `plink_…` references, idempotent create, cancel, paid callback (`/sandbox/upi/.../simulate-payment`), 24 h expiry | Payment gateway test mode (needs team's test keys, D4) |
| Transport management system (orders, POD) | `SandboxTms` + `sandbox_tms_pods` | `TmsProvider` | POD reference, idempotent record, void on undo | Company TMS API |
| Claims / insurance system | `SandboxClaims` + `sandbox_claims` | `ClaimsProvider` | Claim reference, open/withdraw | Insurer or ERP claims API |
| Order master data | Seeded `orders`, `invoices` (mirror of TMS) | – | Today's route per driver | TMS sync |
| Re-delivery scheduling (X6) | Planned `SandboxTms.book_redelivery` | `TmsProvider` | Slot + reference | TMS API |
| Telephony (X10) | Not mocked yet | – | – | SIP provider (later) |
| Authentication | Demo driver code + PIN | `AuthProvider` (Phase 4) | Session token | Firebase Auth (D7) |

Rule: the UI and docs always label these as **sandbox** — no screen claims a real payment or TMS transaction happened.

## 5. Folder structure

```
Pahunch/
├── README.md, .env.example, .gitignore
├── docs/                         the 7 mandatory documents
├── contracts/src/api.ts          shared TypeScript types for both apps (mirror of backend schemas)
├── infra/
│   ├── docker-compose.yml        local PostgreSQL 16
│   └── (Phase 7) cloudrun/, scripts/deploy.sh
├── backend/                      Python 3.12+, FastAPI
│   ├── pyproject.toml, alembic.ini
│   ├── migrations/versions/      Alembic migrations (schema + append-only triggers)
│   ├── app/
│   │   ├── main.py               app factory
│   │   ├── config.py             settings from environment
│   │   ├── core/                 errors (envelope), middleware (correlation id)
│   │   ├── api/                  system.py, v1.py (REST + sandbox + /ws/dispatcher), schemas.py
│   │   ├── realtime/             (Phase 3) voice gateway ↔ Gemini Live
│   │   ├── agent/                (Phase 2) orchestrator, sub-agents, tools, prompts per language, fake LLM
│   │   ├── services/             deliveries (Delivery), ledger (Ledger), payments (UPI), claims (Claims + photos),
│   │   │                         approvals (Approval), policies (Policy), agent_sessions, routes, idempotency, schemas
│   │   ├── domain/               rules, state_machine, money, constants (languages)
│   │   ├── data/                 db, models, seed  (Phase 2) policy documents
│   │   ├── events/               audit (hash chain) + event bus
│   │   ├── providers/            base (interfaces), sandbox (mocks)  (Phase 6) storage
│   │   └── (Phase 6) storage/
│   └── tests/                    pytest: unit, service+DB, API, agent (fake LLM)
├── mobile/                       React Native (Expo, TypeScript) – driver app
│   ├── App.tsx, app.json, metro.config.js
│   └── src/  config.ts, theme.ts, hooks/, screens/  (Phase 4) app/ (Expo Router), components/, audio/, i18n/
└── dispatcher/                   React + TypeScript (Vite) – dashboard
    └── src/  App.tsx, index.css  (Phase 5) components/, hooks/, pages/
```

Database structure lives in `backend/app/data/models.py` and `backend/migrations/`; see `DATABASE_SCHEMA.md`.

## 6. Key design decisions

1. **Voice goes through our backend gateway**, which holds the Gemini Live session, so tools run server-side next to the database and credentials never reach the phone (rule 9). Fallback if latency misses target: Live API ephemeral tokens with tool calls relayed to the backend. Measure first.
2. **Realtime loop on the GenAI SDK; ADK wraps the same tools** (decided in Phase 3 after reading the installed google-genai 3.7.0 and google-adk 2.16.0 sources and the official Live API docs). The driver voice loop (`app/agent/gateway.py` + `app/agent/live.py`) calls `client.aio.live.connect` directly, because it needs per-call control that ADK's live runner does not give cleanly: the 0.7 confidence gate and the read-back check run *before* any tool executes; BLOCKING for money tools and NON_BLOCKING + `WHEN_IDLE` for lookups; a tool cancellation never kills a half-finished money write; resumption handles and `go_away` reconnects; and an honest latency clock. `app/agent/adk_agent.py` exposes the identical 11 tools as ADK `BaseTool`s (one implementation, `app/agent/tools.py`) so the agent can run under ADK tooling / Agent Engine later.
3. **Two-step commit**: propose (draft) → read-back → confirm. Exceptions → `pending_approval`. Commit opens a 60 s undo window.
4. **Compensating undo**: nothing is deleted; reversals + cancellations in one transaction.
5. **Idempotency** at three levels: delivery idempotency key, ledger entry keys, HTTP `Idempotency-Key` table.
6. **Integer paise** for all money.
7. **Hash-chained, append-only audit log**, enforced by database triggers; also the live timeline source.
8. **Providers behind interfaces**; sandbox implementations by default.
9. **Gemini behind a `LiveConnector` interface** (`GeminiLiveConnector` for Vertex AI or an API key, `FakeLiveConnector` for tests/offline) because the build workspace can't reach Google APIs.
10. **Live model**: measured on 5 Dec 2026 in project `pahunch-ai`: on Vertex AI `gemini-4-live` returns "publisher model not found" in us-central1 and global; `gemini-3.8-live` works in us-central1 (connect 1,626 ms, first reply audio 777 ms after a typed prompt, Hinglish reply). Default is per backend and overridable with `PAHUNCH_LIVE_MODEL`.
11. **Wire protocol `/ws/driver`**: binary frames = PCM16 mono (16 kHz up, 24 kHz down); JSON frames = start / text / audio_end / stop up, and ready / transcript / tool_call / tool_result / delivery / interrupted / turn_complete / latency / reconnecting / resumed / error / closed down. Documented in `gateway.py`.

## 7. Deployment (Phase 7)

| Component | Google Cloud service |
|---|---|
| Backend API + voice gateway | Cloud Run (WebSockets, min instances = 1 during the demo) |
| Database | Cloud SQL for PostgreSQL 16 |
| Photos | Cloud Storage (private bucket, signed URLs) |
| Events | Pub/Sub topic `pahunch-events` (BigQuery subscription later) |
| Secrets | Secret Manager; Vertex AI via service account |
| Dispatcher | Cloud Run (static) or Firebase Hosting |
| Driver app | Expo development build (Android APK) + web build |
| Observability | Cloud Logging and Trace |

## 8. Technical risks, ambiguities and dependencies

| # | Risk / dependency | Impact | Mitigation |
|---|---|---|---|
| T1 | **Deadline: Sun 6 Dec 2026, 11:59 PM IST** | Not everything ships | Demo-critical path first; honest gap list |
| T2 | Build workspace cannot reach Google APIs | Can't test Gemini or deploy from here | Fake LLM in tests; live tests + deploy from Cloud Shell / team Mac |
| T3 | Real-time audio on React Native needs a native module (not in Expo Go) | Voice won't run in Expo Go | Expo development build (needs Expo account or Android Studio); web build as fallback for the demo |
| T4 | Gemini Live model names/availability change; quotas on new projects | Wrong model id, rate limits | Configurable model ids; verified in the project (gemini-4-live not on Vertex yet → gemini-3.8-live) |
| T5 | ADK live (bidirectional) API surface changes between versions | Integration breakage | Pin version; inspect installed source; thin adapter |
| T6 | Latency target (< 800 ms) with server-side proxy + tool calls | Miss judges' "sub-second" ask | Region `asia-south1` if Live is available there, min instances, measure; ephemeral-token fallback |
| T7 | Noisy audio → wrong numbers | Wrong money | Rules re-check every number; read-back before commit; confidence threshold |
| T8 | Damage-photo accuracy claim needs evidence | Judges asked to "prove" it | Small labelled photo set, report accuracy honestly |
| T9 | Gemini Enterprise licence not covered by credits | X9 slips | Treat as Could; dashboard handles X8 |
| T10 | GitHub repo not yet linked to the folder | Submission logistics | Team to provide link / run `git remote add` |
| T11 | Cost must stay inside free credits | Unexpected charges | Project `pahunch-ai`: budget `pahunch-credits-guard` ₹9,000 measured before credits (alerts 50/90/100 %) + Cloud Function `pahunch-billing-guard` that disables billing at 100 %. Google has no hard cap; this is the documented cut-off pattern |
| T12 | Sandbox providers share our DB transaction | Not how real providers behave | Documented; outbox pattern for real providers |

## Phase 6 note – undo
Undo never deletes: it writes compensating `reversal` ledger rows (`reverses_id` → original), flips payment/claim/POD
statuses through the sandbox providers, records an `undo_transactions` row and audit events. The window check, the
settled-payment check and the row lock all run inside the same database transaction on the server.

## Phase 7 – event stream
`audit.commit()` writes audit rows and `ops_events` rows in one transaction under one advisory lock, then publishes
through `EventPublisher` (local bus → `/ws/ops`; optionally Pub/Sub topic `pahunch-ops-events` for other services such
as BigQuery analytics on Cloud Run). WebSocket clients are made gap-free by replay (`after_seq`), seq-jump fill and a
quiet-time catch-up, all from the database, so a lost or duplicated broker message never changes what a dashboard shows.

## Phase 9 – final deployed architecture

```mermaid
flowchart LR
  subgraph Phone["Driver phone (browser)"]
    APP["Driver app /app/<br/>(Expo web)"]
    VL["Voice Lab /voice-lab<br/>(mic, 16 kHz PCM)"]
  end
  subgraph Laptop["Dispatcher (browser)"]
    DC["Dispatcher console /dispatcher/<br/>(React)"]
  end
  subgraph CR["Cloud Run: pahunch (us-central1)"]
    API["FastAPI REST /api/v1"]
    GW["Agent gateway /ws/driver<br/>tools · read-back · undo"]
    WS["/ws/ops · /ws/driver/events<br/>replay + gap fill"]
    SVC["Services: deliveries · approvals ·<br/>ledger · payments · claims · policies"]
    AUD["Audit log (hash chain)<br/>+ ops events"]
  end
  GL["Vertex AI<br/>gemini-3.8-live"]
  GV["Vertex AI (global)<br/>gemini-3.8-flash vision"]
  SQL[("Cloud SQL<br/>PostgreSQL 16")]
  GCS[("Cloud Storage<br/>private photo bucket")]
  SM["Secret Manager<br/>DB URL"]
  SB["UPI / order sandbox<br/>(Razorpay test mode optional)"]
  LOG["Cloud Logging"]

  VL <-->|audio + events| GW
  APP -->|REST| API
  APP <-->|approval updates| WS
  DC -->|approve / reject| API
  DC <-->|live timeline| WS
  GW <-->|bidirectional audio,<br/>function calls| GL
  GW --> SVC
  API --> SVC
  SVC --> SQL
  SVC --> AUD --> SQL
  AUD --> WS
  SVC -->|claim photos| GCS
  SVC -->|damage check| GV
  SVC --> SB
  CR -.-> SM
  CR -.-> LOG
```

Service account `pahunch-run`: `aiplatform.user`, `cloudsql.client` and `secretmanager.secretAccessor` on the project, plus `storage.objectAdmin` on the photo bucket only. Deployment steps and environment variables are in `DEPLOYMENT.md`.
