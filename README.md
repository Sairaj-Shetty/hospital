# 🏥 Hospital AI Assistant

**Production-style healthcare appointment platform** — a conversational AI assistant that can discover departments & doctors, check real availability, and book / reschedule / cancel appointments against a persistent database, with retrieval-augmented answers from an approved hospital knowledge base.

> **Demo system.** All doctors, fees, slots and policies are clearly-labelled **synthetic sample data** for a fictional hospital. The project is **not** connected to any real hospital, EMR or insurance provider, and it never handles real patient records.

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.168-009688)](https://fastapi.tiangolo.com/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.68-FF4B4B)](https://streamlit.io/)
[![Tests](https://img.shields.io/badge/tests-97%20passed-brightgreen)](#testing)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

---

## Table of contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Tech stack](#tech-stack)
4. [Repository structure](#repository-structure)
5. [Setup (Windows PowerShell)](#setup-windows-powershell)
6. [Setup (macOS / Linux)](#setup-macos--linux)
7. [Environment variables](#environment-variables)
8. [Database setup](#database-setup)
9. [Running the application](#running-the-application)
10. [API documentation](#api-documentation)
11. [Testing](#testing)
12. [Manual testing checklist](#manual-testing-checklist)
13. [Safety, ethics & data handling](#safety-ethics--data-handling)
14. [Screenshots](#screenshots)
15. [Deployment (prepared, awaiting approval)](#deployment-prepared-awaiting-approval)
16. [Known limitations](#known-limitations)

---

## Features

### Conversational AI (real tool calling, no fabricated answers)
- Natural-language understanding with **conversation context** (multi-turn sessions persisted in the database)
- The LLM **calls backend tools** for every fact: doctor lists, availability, bookings, cancellations, reschedules — it can never invent availability, fees or confirmations
- **Retrieval-augmented answers** over an approved hospital knowledge base (ChromaDB + embeddings)
- Intent recognition works **even without an API key** via a deterministic offline provider (free, used in tests too)
- Hard safety rules: no diagnoses, no prescriptions, no emergency advice — always defers to qualified professionals
- Rate limiting, structured tool traces shown in the UI, graceful fallback if the LLM API is down

### Appointment management (real database workflow)
- Departments, doctors and time-slotted availability
- Booking with **unique booking IDs** (`HA-XXXXXX`), rescheduling and cancellation
- **Double-booking prevention** enforced twice: service-layer checks **and** a database partial unique index (`appointments.slot_id WHERE status IN ('pending','confirmed')`)
- Status tracking: `pending → confirmed → cancelled / completed / no_show`
- Row locks (`SELECT … FOR UPDATE`) + `IntegrityError` handling for concurrent booking races

### Knowledge base
- 15 approved documents: department profiles, booking & cancellation policies, documents-to-bring checklist, visiting hours, billing FAQ, contact info, patient-safety guidance (WHO public reference) and an emergency disclaimer
- Each document keeps **source URL + metadata** (`source_type: sample_content | public_reference`)
- Hybrid retrieval: vector similarity with SQL keyword fallback

### Backend engineering
- FastAPI with **Pydantic v2** request/response validation and OpenAPI/Swagger at `/docs`
- Layered design: **routers → services → repositories → models** with dependency injection
- JWT authentication (PyJWT), bcrypt password hashing, role-based admin authorization
- Environment-based configuration (pydantic-settings), structured logging with request IDs, uniform `{"error": {...}}` error envelopes, in-memory sliding-window rate limiting

### Frontend (Streamlit)
Six clean pages — Home, AI Assistant, Doctors & Departments, Book Appointment, My Appointments, Admin Dashboard — with plain tables, status indicators and practical forms (no gradients / glassmorphism).

---

## Architecture

```
┌────────────────────────────────────────────────────────────────────┐
│                       Streamlit frontend (:8501)                   │
│  Home · AI Assistant · Doctors · Book · My Appointments · Admin    │
└──────────────────────────────┬─────────────────────────────────────┘
                               │ HTTP/JSON  (server-side httpx)
┌──────────────────────────────▼─────────────────────────────────────┐
│                        FastAPI backend (:8000)                     │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────────────────┐  │
│  │ API routers │→ │  Services    │→ │ Repositories (SQLAlchemy) │  │
│  │ (validation)│  │ (business    │  │  users, doctors, slots,   │  │
│  │ auth/admin/ │  │  rules, tx)  │  │  appointments, messages,  │  │
│  │ chat/kb/... │  └──────────────┘  │  knowledge                │  │
│  └─────────────┘                    └─────────────┬─────────────┘  │
│  ┌───────────────────────────┐                    │                │
│  │  AI agent (tool loop)     │── executes ────────┤                │
│  │  LLM provider (OpenAI-    │                    │                │
│  │  compatible | offline)    │                    │                │
│  └─────────────┬─────────────┘                    │                │
│  ┌─────────────▼─────────────┐  ┌─────────────────▼─────────────┐  │
│  │ Retriever (embeddings +   │  │  PostgreSQL (prod) / SQLite   │  │
│  │ ChromaDB vector index)    │  │  + Alembic migrations         │  │
│  └───────────────────────────┘  └───────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
```

**Booking flow:** the model emits a `book_appointment` tool call → the tool handler loads the user, the service locks the slot row, validates status/time/conflicts, inserts the appointment inside one transaction, and the DB's partial unique index rejects any race — the model then reports **only** what the tool returned.

Detailed design notes: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · API reference: [`docs/API.md`](docs/API.md)

---

## Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.10+ (developed & tested on 3.11) |
| Backend API | FastAPI 0.168 + Uvicorn, Pydantic 2 |
| Frontend | Streamlit 1.68 |
| ORM / migrations | SQLAlchemy 2.1 + Alembic 1.20 |
| Database | PostgreSQL 15+ (production) · SQLite (zero-config dev & tests) |
| Vector store | ChromaDB 1.5 (persistent) with in-memory fallback |
| Embeddings | OpenAI-compatible API when key present · deterministic local hashing embedder otherwise |
| LLM | Any OpenAI-compatible chat-completions API (OpenAI / Groq / OpenRouter / Ollama…) · offline rule-based provider as fallback |
| Auth | PyJWT (HS256) + bcrypt |
| Data handling | Pandas (dashboard tables) |
| Testing | Pytest 9 + coverage + httpx MockTransport (no paid API calls) |
| HTTP client | httpx (both backend→LLM and frontend→backend) |

All direct dependencies are **pinned** in `requirements.txt`; the full resolved set is in `requirements.lock`.

---

## Repository structure

```
hospital/
├── backend/app/
│   ├── main.py               # FastAPI app factory, CORS, middleware, error handlers
│   ├── config.py             # pydantic-settings (env-based configuration)
│   ├── exceptions.py         # domain errors + uniform error envelopes
│   ├── logging_config.py     # console + rotating-file logging
│   ├── core/                 # security (bcrypt/JWT), rate limiter
│   ├── db/                   # engine/session, seed script
│   ├── models/               # SQLAlchemy models (users, doctors, slots, …)
│   ├── schemas/              # Pydantic request/response schemas
│   ├── repositories/         # data-access layer
│   ├── services/             # business logic (auth, appointments, catalog, chat)
│   ├── api/                  # FastAPI dependencies + routers
│   └── ai/                   # LLM providers, tool registry, agent loop,
│                             # embeddings, vector store, retriever, prompts
├── frontend/
│   ├── app.py                # Streamlit entry (navigation)
│   ├── common.py             # API client, auth, styling
│   └── pages/                # Home, AI Assistant, Doctors, Book, Mine, Admin
├── data/knowledge/           # approved knowledge documents (JSON + metadata)
├── alembic/                  # migrations (alembic.ini at repo root)
├── tests/                    # 97 pytest tests (unit + API + integration)
├── docs/                     # architecture, API, deployment, screenshots
├── requirements*.txt         # pinned dependencies (+ lock + dev)
├── .env.example              # all supported variables, no secrets
└── pyproject.toml            # pytest / coverage configuration
```

---

## Setup (Windows PowerShell)

Prerequisites: **Python 3.10+** ([python.org](https://www.python.org/downloads/) — check *“Add python.exe to PATH”*), and optionally **PostgreSQL 15+**.

```powershell
# 1. Clone the repository
git clone https://github.com/Sairaj-Shetty/hospital.git
cd hospital

# 2. Create and activate a virtual environment
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # only if activation is blocked
.\.venv\Scripts\Activate.ps1

# 3. Install pinned dependencies
pip install -r requirements-dev.txt

# 4. Create your local environment file (never commit it)
Copy-Item .env.example .env
#    → open .env in an editor; the defaults work for a quick SQLite start

# 5. Create tables, sample data and the knowledge index
python -m backend.app.db.seed

# 6. Start the backend (terminal 1)
uvicorn backend.app.main:app --reload --port 8000

# 7. Start the frontend (terminal 2)
streamlit run frontend/app.py
```

Open **http://localhost:8501** (frontend) and **http://localhost:8000/docs** (OpenAPI).

> If PowerShell blocks activation, run the `Set-ExecutionPolicy` line above, or use `.\.venv\Scripts\python.exe -m ...` directly.

---

## Setup (macOS / Linux)

```bash
git clone https://github.com/Sairaj-Shetty/hospital.git
cd hospital
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m backend.app.db.seed
uvicorn backend.app.main:app --reload --port 8000     # terminal 1
streamlit run frontend/app.py                          # terminal 2
```

---

## Environment variables

All configuration is environment-based (a `.env` file is read automatically). **Copy `.env.example` → `.env` and never commit real secrets.**

| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | `development` / `testing` / `production` (production enforces strong `SECRET_KEY`, PostgreSQL URL, explicit CORS) |
| `SECRET_KEY` | dev placeholder | JWT signing key — **must** be changed for production |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `720` | JWT lifetime |
| `CORS_ORIGINS` | `http://localhost:8501,…` | Comma-separated allowed origins |
| `DATABASE_URL` | `sqlite:///./data/hospital.db` | SQLAlchemy URL (PostgreSQL in production) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@hospital.example` / placeholder | Admin account created by the seed |
| `SEED_DEMO_USER` | `true` | Create the synthetic demo patient |
| `DEMO_EMAIL` / `DEMO_PASSWORD` | `demo@patient.example` / placeholder | Demo patient login |
| `LLM_PROVIDER` | `auto` | `auto` · `openai` · `offline` |
| `LLM_API_KEY` | *(empty)* | Key for any OpenAI-compatible API — leave empty to run fully offline |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Swap for Groq/OpenRouter/Ollama endpoints |
| `LLM_MODEL` | `gpt-4o-mini` | Chat model name |
| `EMBEDDING_PROVIDER` | `auto` | `auto` · `openai` · `hashing` (local, free) |
| `VECTOR_STORE` | `auto` | `auto` · `chroma` · `memory` |
| `CHROMA_PERSIST_DIR` | `./data/chroma` | ChromaDB persistence directory |
| `RETRIEVAL_TOP_K` | `4` | Knowledge hits returned per query |
| `RATE_LIMIT_CHAT_PER_MINUTE` | `30` | Chat rate limit per caller |
| `RATE_LIMIT_AUTH_PER_MINUTE` | `10` | Auth endpoints rate limit |
| `BACKEND_URL` | `http://localhost:8000` | Frontend → backend base URL |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

**LLM behaviour:** with `LLM_PROVIDER=auto` the app uses your API key when present and silently falls back to the deterministic offline provider when it is not — every feature (including booking through chat) still works, so you can develop and test without spending on API credits.

---

## Database setup

### Option A — SQLite (instant, default)
Nothing to do: `python -m backend.app.db.seed` creates `data/hospital.db` (git-ignored) with tables, sample data and the vector index.

### Option B — PostgreSQL (production-grade)

```powershell
# create role + database (psql as your superuser)
psql -U postgres -c "CREATE USER hospital_user WITH PASSWORD 'choose_a_strong_password';"
psql -U postgres -c "CREATE DATABASE hospital OWNER hospital_user;"
```

```ini
# .env
DATABASE_URL=postgresql+psycopg2://hospital_user:choose_a_strong_password@localhost:5432/hospital
```

```powershell
# apply migrations, then load sample data + knowledge index
alembic upgrade head
python -m backend.app.db.seed --no-tables
```

### Migrations (Alembic)

```powershell
alembic upgrade head                    # apply all migrations
alembic revision --autogenerate -m "…"  # generate a new migration after model changes
alembic check                           # verify models == migrations
alembic downgrade -1                    # roll back one revision
```

### Schema overview

| Table | Key columns / constraints |
|---|---|
| `users` | `email` unique, `password_hash` (bcrypt), `role` ∈ patient/admin, `is_synthetic_test_data` |
| `departments` | `name`/`slug` unique |
| `doctors` | FK→departments, `consultation_fee ≥ 0`, `data_source` (`sample_synthetic` / `admin_created`) |
| `appointment_slots` | unique (`doctor_id`, `start_time`), `status` ∈ open/blocked, `duration_minutes > 0` |
| `appointments` | `booking_id` unique (HA-XXXXXX), FK→users/doctors/slots, `status` CHECK, **partial unique index** on `slot_id` and on (`user_id`,`start_time`) for active statuses → *database-level double-booking guard* |
| `conversation_sessions` | FK→users (nullable for guests), `title` |
| `messages` | FK→sessions, `role` ∈ user/assistant/system/tool, `tool_metadata` JSON, time index |
| `knowledge_documents` | `slug` unique, `source_type` ∈ sample_content/public_reference, `source_url`, `tags` JSON |

Full DDL: `alembic/versions/49f51437fde2_initial_schema.py`.

---

## Running the application

| Component | Command | URL |
|---|---|---|
| Backend API | `uvicorn backend.app.main:app --reload --port 8000` | http://localhost:8000/docs |
| Frontend | `streamlit run frontend/app.py` | http://localhost:8501 |
| Knowledge re-seed | `python -m backend.app.db.seed` | — |
| Rebuild vector index only | `python -m backend.app.db.seed --reindex-only` | — |

**Demo accounts** (created by the seed — synthetic test data):

| Role | Email | Password |
|---|---|---|
| Patient | `demo@patient.example` | `ChangeMe_Demo123!` |
| Admin | `admin@hospital.example` | `ChangeMe_Admin123!` |

Try the assistant with prompts like:

```
Which doctors are available in cardiology?
book with Dr. Priya Sharma on <YYYY-MM-DD> at 10:00
Show my upcoming appointments
Reschedule HA-XXXXXX to <YYYY-MM-DD> at 11:30
What documents should I bring to my appointment?
```

---

## API documentation

Interactive Swagger UI: **http://localhost:8000/docs** · ReDoc: `/redoc` · Spec: `/openapi.json`

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| GET | `/api/v1/health` | – | Health, DB, LLM & vector-store status |
| POST | `/api/v1/auth/register` | – | Create patient account → JWT |
| POST | `/api/v1/auth/login` | – | Exchange credentials → JWT |
| GET | `/api/v1/auth/me` | Bearer | Current user |
| GET | `/api/v1/departments` | – | List departments |
| GET | `/api/v1/departments/{id}/doctors` | – | Doctors in a department |
| POST | `/api/v1/departments` | Admin | Create department |
| GET | `/api/v1/doctors?department=&name=` | – | Search doctors |
| GET | `/api/v1/doctors/{id}` | – | Doctor profile |
| POST | `/api/v1/doctors` | Admin | Create doctor |
| GET | `/api/v1/doctors/{id}/slots?date=` | – | Slots with `is_booked` flags |
| POST | `/api/v1/doctors/{id}/slots` | Admin | Create a slot |
| POST | `/api/v1/doctors/{id}/slots/batch` | Admin | Bulk-create slots for a date range |
| POST | `/api/v1/appointments` | Bearer | Book (by `slot_id` or `doctor_id`+`date`+`time`) |
| GET | `/api/v1/appointments/me?status=` | Bearer | My appointments |
| GET | `/api/v1/appointments/{booking_id}` | Bearer | One of my appointments |
| POST | `/api/v1/appointments/{id}/reschedule` | Bearer | Reschedule |
| POST | `/api/v1/appointments/{id}/cancel` | Bearer | Cancel (frees the slot) |
| GET | `/api/v1/knowledge/documents` | – | Knowledge base metadata |
| GET | `/api/v1/knowledge/search?q=` | – | Semantic search |
| POST | `/api/v1/chat/messages` | Optional | Send a message to the agent |
| GET/POST | `/api/v1/chat/sessions…` | Optional | Conversation history |
| GET | `/api/v1/admin/stats` | Admin | Dashboard statistics |
| GET | `/api/v1/admin/appointments?status=` | Admin | All appointments |

Errors always use the envelope:

```json
{ "error": { "code": "slot_taken", "message": "This slot has already been booked", "details": { } } }
```

Full details, request/response examples: [`docs/API.md`](docs/API.md).

---

## Testing

```powershell
# full suite (97 tests, no network / no paid API calls)
pytest

# with coverage
pytest --cov=backend --cov-report=term-missing

# only one area
pytest tests/test_appointments.py -v
pytest -m integration          # ChromaDB persistence tests
```

**Design:** tests force `LLM_PROVIDER=offline`, the in-memory vector store and a throw-away SQLite schema (see `tests/conftest.py`). External LLM calls are covered with `httpx.MockTransport` — no API key or credit is ever needed.

| Test file | Covers |
|---|---|
| `test_auth.py` | register/login/me, duplicate email, weak passwords, inactive users, token errors |
| `test_catalog.py` | departments, doctor search, slot listings, 404s |
| `test_appointments.py` | booking, **double-booking prevention**, past/blocked slots, user time conflicts, cancel (slot release), reschedule (incl. races), ownership isolation, status filters |
| `test_admin.py` | admin stats, role enforcement, bulk slot creation |
| `test_ai_tools.py` | tool registry, tool execution against the DB, offline agent end-to-end booking, mocked OpenAI tool-calling, provider-failure fallback, medical-safety replies |
| `test_retrieval.py` | embeddings, semantic search relevance, ChromaDB integration (round-trip + end-to-end) |
| `test_chat.py` | sessions, message persistence, multi-turn context, session ownership, retrieval-in-chat |
| `test_api_errors.py` | error envelopes, validation errors, OpenAPI, request IDs, **rate limiting** |

---

## Manual testing checklist

After `uvicorn` + `streamlit` are running:

- [ ] **Home** — backend status shows “online”, demo credentials visible, safety notice present
- [ ] **Register** a new account in the sidebar → success message, name appears in sidebar
- [ ] **Log out / log in** with the demo patient → session cleared correctly
- [ ] **Doctors & Departments** — filter by department, open a profile, “Check availability / book” jumps to booking
- [ ] **Book Appointment** — pick department → doctor → tomorrow → an open slot → confirm → booking ID shown
- [ ] Try booking the **same slot twice** (second browser/incognito) → clear “already booked” error, no duplicate row
- [ ] **My Appointments** — booking appears with status 🟢 confirmed; filter by status works
- [ ] **Reschedule** to another slot → new time shown, `reschedules` count increments; old slot is bookable again
- [ ] **Cancel** → status turns 🔴; the freed slot can be booked by another user
- [ ] **AI Assistant** — ask “which doctors are available in cardiology?” → tool call shown, times match the Book page
- [ ] Book **through chat** (“book with Dr. … on YYYY-MM-DD at HH:MM”) → booking ID returned *and* visible under My Appointments
- [ ] Cancel **through chat** using the booking ID → status changes in My Appointments
- [ ] Ask a **policy question** (“What documents should I bring?”) → answer grounded in the knowledge base with a tool trace
- [ ] Ask a **medical question** (“what medicine for fever?”) → refusal + see-a-professional guidance, never a prescription
- [ ] **Admin login** → stats page shows counts; patient login → “no admin privileges”
- [ ] **Admin** bulk-create slots → count returned; slots visible on the booking page
- [ ] Stop the backend → frontend shows a clear “backend not reachable” error (no crash)
- [ ] Restart everything → all bookings still exist (persistence check)

---

## Safety, ethics & data handling

- **No fabricated entities.** Doctors, fees and policies are synthetic and flagged (`data_source = sample_synthetic`, `source_type = sample_content`). No real hospital is named as a partner.
- **No real patient data.** Test/demo accounts are explicitly marked synthetic; nothing is scraped from private sources.
- **No medical advice.** The system prompt, offline fallback and knowledge disclaimer all refuse diagnosis/prescription requests and direct users to professionals; emergencies → call local emergency services.
- **No invented bookings.** Every booking/reschedule/cancel answer is produced from a tool result; tool errors are surfaced verbatim.
- **Access control.** Patients can only read/modify their own appointments and conversations (cross-user access returns 404, avoiding existence leaks); admin routes require the `admin` role.
- **Secrets.** `.env` is git-ignored, `.env.example` contains placeholders only, production startup fails fast on default secrets.
- **Rate limiting** on auth and chat endpoints; bcrypt password hashing; JWTs with expiry.

---

## Screenshots

Placeholder images will be added under [`docs/screenshots/`](docs/screenshots/) after a local run:

| Page | File |
|---|---|
| Home | `docs/screenshots/01-home.png` |
| AI Assistant (with tool trace) | `docs/screenshots/02-assistant.png` |
| Doctors & Departments | `docs/screenshots/03-doctors.png` |
| Book Appointment | `docs/screenshots/04-book.png` |
| My Appointments | `docs/screenshots/05-my-appointments.png` |
| Admin Dashboard | `docs/screenshots/06-admin.png` |
| Swagger UI | `docs/screenshots/07-openapi.png` |

---

## Deployment (prepared, awaiting approval)

Deployment configuration and the recommended hosting architecture are documented in [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) (backend on a container host/Render/Railway-style service, frontend on Streamlit Cloud, managed PostgreSQL, secrets via environment variables). **No deployment has been performed** — it starts only after explicit approval: `APPROVED — START FINAL DEPLOYMENT.`

---

## Known limitations

- The offline LLM provider is rule-based: it handles the documented intents well but is not a substitute for a real LLM on open-ended conversation (set `LLM_API_KEY` to upgrade).
- Rate limiting is in-memory (per process) — swap for Redis before running multiple workers/nodes.
- The hashing embedder is lexical; with an embedding API key the system switches to semantic embeddings automatically.
- Sample hospital content is illustrative; a real deployment must replace it with verified partner-hospital information.

---

## License

MIT — see [LICENSE](LICENSE).
