# Pahunch – "Bolo, aur delivery close."

**A voice agent that lets delivery drivers close an order by speaking one sentence.** Built by team **BUG BUSTERS** (team leader: Rohan Uplenchwar) for **Build with Google Gemini**, in the *Voice-Driven Agentic Workflow Automation* track.

The driver speaks in **Hinglish, Hindi, English, Marathi or Gujarati**:

> "Sharma Traders ka order deliver ho gaya, chaalis carton… nahi nahi, adtees, do damage the. Baarah hazaar cash liya, paanch hazaar UPI pe bhejo, baaki do hazaar kal denge."

**Gemini Live** understands the sentence, including the correction from 40 to 38 cartons. The agent then:
- checks the invoice
- records the delivery
- updates the cash ledger
- creates the UPI link
- files the damage claim
- sends the ₹2,000 short payment to the dispatcher for one-click approval

It then confirms by voice and offers a **60-second undo**. Every step appears live on the dispatcher's timeline.

## Live prototype

| What | Link |
|---|---|
| Driver app (web, works on any phone) | https://pahunch-htbsymumdq-uc.a.run.app/app/ |
| Android app (APK, Android 7.0+) | Built with Expo (`android-app/`). The link is in the submission |
| Dispatcher dashboard | https://pahunch-htbsymumdq-uc.a.run.app/dispatcher/ |
| Orders, shops and delivery partners | https://pahunch-htbsymumdq-uc.a.run.app/dispatcher/#/orders/new |
| Live voice console | https://pahunch-htbsymumdq-uc.a.run.app/voice-lab |
| API docs | https://pahunch-htbsymumdq-uc.a.run.app/docs |

On iPhone, open the driver app in Safari, then tap **Share → Add to Home Screen**.

## Features

- **Live voice in 5 languages.** Gemini Live native audio streams both ways. The driver can interrupt and correct himself mid-sentence. The whole app, including names and labels, switches to the chosen language.
- **Agentic workflow.** The agent calls tools to find the order, check the invoice, draft the closure, read it back and save it. The backend enforces all money rules.
- **Safe with money.**
  - The agent reads six facts back before saving.
  - Every saved closure can be undone within 60 seconds, using compensating entries.
  - Amounts are stored as whole paise.
  - Every write is idempotent and recorded in a hash-chained audit log.
- **Human in the loop.** Short payments, damage above ₹5,000, possible duplicates and unclear audio go to the dispatcher. The agent pauses and then resumes by itself, without the driver repeating anything.
- **UPI.** The agent either sends a payment link (sandbox, or Razorpay test mode) or records UPI already paid at the shop. The dispatcher can mark a link as paid.
- **Live operations.**
  - Dispatchers add shops, products, orders and delivery partners, and reassign orders. The driver app updates within seconds.
  - The timeline, metrics and same-day cash reconciliation update live.
- **Damage photo check.** Gemini Flash vision checks claim photos. Its result is advice only and never blocks a delivery.

## Measured results (live system, real Gemini)

| Check | Result |
|---|---|
| Mandatory QA scenarios (`docs/QA_REPORT.md`) | **15 / 15 pass**; 3 of them passed after fixes |
| Judges' 14-step demo (`backend/scripts/demo_check.py`) | **14 / 14 pass** |
| Live order and voice check (`backend/scripts/order_check.py`) | **6 / 6 pass** |
| Time to close a delivery | **median 18 s** (target under 30 s) |
| Noise robustness (synthetic truck-cab noise, 0–15 dB) | **24 / 24 correct** |
| Damage photo check (22 real photos) | **95 % specificity, 100 % recall** |
| Automated tests | **232 pass** |
| First agent reply | **median about 1.3 s**; target 0.8 s, not met yet |

## Architecture

```
Driver phone (Android app / browser) ──audio + events──► Cloud Run: FastAPI
Dispatcher console (React)  ──────REST + live WS──────►   ├─ Agent gateway (/ws/driver): tools, read-back, undo
                                                          ├─ Services: deliveries, approvals, ledger, payments, claims, orders, policies
                                                          └─ Audit log (hash chain) + ops events → /ws/ops timeline
        Vertex AI: Gemini Live (voice + function calling) · Gemini Flash (photo check)
        Cloud SQL PostgreSQL 16 · Cloud Storage (claim photos) · Secret Manager · Cloud Logging
```

More detail is in `docs/ARCHITECTURE.md`, `docs/AGENT_WORKFLOW.md`, `docs/DATABASE_SCHEMA.md` and `docs/API_CONTRACTS.md`.

## Repository

| Folder | What | Stack |
|---|---|---|
| `backend/` | API, agent, voice gateway, tests, QA scripts | Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Google GenAI / ADK |
| `mobile/` | Driver app (web build served at `/app/`) | React Native (Expo), TypeScript |
| `android-app/` | Android app (APK) that hosts the driver app, with microphone permission | Expo, react-native-webview |
| `dispatcher/` | Dispatcher dashboard | React, TypeScript, Vite |
| `contracts/` | Shared API types and design tokens | TypeScript |
| `docs/` | Requirements, architecture, QA report, deployment, demo script, coverage, deck | Markdown, PDF |

## Run locally

```bash
# Database: any PostgreSQL 16 (or: docker compose -f infra/docker-compose.yml up -d)
cd backend
pip install -e ".[dev]"
cp ../.env.example .env              # set PAHUNCH_DATABASE_URL; PAHUNCH_GEMINI_BACKEND=fake works offline
alembic upgrade head && python -m app.data.seed
uvicorn app.main:app --reload --port 8000      # API docs at http://localhost:8000/docs
pytest -q

cd ../dispatcher && npm install && npm run dev                 # http://localhost:5173
cd ../mobile && npm install && npx expo start --web            # http://localhost:8081
```

To use real Gemini, set `PAHUNCH_GEMINI_BACKEND=vertex` and `PAHUNCH_GCP_PROJECT=<project>`, with Vertex AI access. Deploying to Cloud Run is one script: see `docs/DEPLOYMENT.md`.

## Known limitations

- There's no login yet. The app uses demo identities: driver Ravi Kumar and dispatcher Meera Joshi.
- UPI and the order system are sandboxes, so no real money moves.
- Test speech was Text-to-Speech audio with synthetic noise, not field recordings.
- The first agent reply takes about 1.3 s. We're still working towards 0.8 s.

## Team

**BUG BUSTERS**: Rohan Uplenchwar (team leader), Kaushal.
