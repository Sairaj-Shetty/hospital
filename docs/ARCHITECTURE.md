# Architecture — Hospital AI Assistant

## 1. Design goals

1. **Truthful AI** — the model may only state facts returned by tools; availability, fees and confirmations are database reads, never model text.
2. **Real workflow** — bookings are transactional database writes protected by constraints, not chat messages.
3. **Layered, testable code** — routers validate, services decide, repositories persist; every layer is unit-testable with a swapped DB session.
4. **Runs everywhere** — zero-config SQLite for development/CI, PostgreSQL for production, offline LLM/embeddings when no key is configured.

## 2. Component map

```
backend/app
├── main.py            app factory: CORS, request-ID logging, exception handlers, routers
├── config.py          Settings (pydantic-settings); production guard-rails
├── exceptions.py      DomainError tree → {"error": {code, message, details}} envelopes
├── core/
│   ├── security.py    bcrypt hashing, JWT create/decode (HS256)
│   └── rate_limit.py  SlidingWindowRateLimiter (per key+route, in-memory)
├── db/
│   ├── session.py     engine factory, SessionLocal, get_db, session_scope, utcnow()
│   └── seed.py        idempotent seeding: depts, doctors, slots, knowledge, accounts, index
├── models/            SQLAlchemy 2.0 typed models + CHECK/partial-unique constraints
├── schemas/           Pydantic v2 request/response contracts
├── repositories/      pure data access (no business rules)
├── services/          business rules: auth, catalog, appointments, chat
├── api/
│   ├── deps.py        DI: settings, db, retriever, current user, admin, rate limiters
│   └── routers/       health, auth, catalog, appointments, knowledge, chat, admin
└── ai/
    ├── llm.py         LLMProvider: OpenAICompatibleProvider (httpx) + OfflineRuleProvider
    ├── tools.py       ToolRegistry: JSON-schema tools executing real services
    ├── agent.py       HospitalAgent: system prompt → plan/act loop (max 6 steps)
    ├── prompts.py     system prompt + safety rules + offline templates
    ├── embeddings.py  OpenAI embeddings or deterministic hashing embedder
    ├── vector_store.py ChromaDB (persistent) / in-memory cosine store
    └── retriever.py   index synchronisation + hybrid (vector → keyword) search
```

```
frontend
├── app.py         navigation (st.navigation), sidebar auth, styling
├── common.py      httpx API client, session-token handling, CSS, formatters
└── pages/         home · assistant · doctors · book · my_appointments · admin
```

## 3. Request lifecycle (example: “book an appointment” via chat)

1. `POST /api/v1/chat/messages` → rate-limit check → `ChatService.send`.
2. User message persisted (`messages`), session title/timestamps updated.
3. `HospitalAgent.run` builds: system prompt (+ login context) → last ≤12 history turns → user message, plus the OpenAI-style tool schemas.
4. Provider returns a tool call `book_appointment(doctor_id, date, time)`.
5. `ToolRegistry.execute` opens a **fresh session**, loads the user, and calls `AppointmentService.book`:
   - resolve/lock slot (`SELECT … FOR UPDATE` on PostgreSQL),
   - reject past/blocked/taken slots and user time conflicts,
   - insert appointment with unique `booking_id`,
   - `IntegrityError` → rollback → `409 slot_taken` (race coverage),
   - commit.
6. Tool JSON (`{ok: true, appointment: …}`) appended as a `tool` message; loop continues.
7. Provider produces the final answer — **only** containing values from step 5's payload.
8. Assistant message (+ tool trace metadata) persisted; response returned to the UI.

If the provider raises (`LLMUnavailableError`), the agent falls back to the offline provider so the conversation still works.

## 4. Double-booking defence (three layers)

| Layer | Mechanism |
|---|---|
| Validation | Slot must exist, be `open`, start in the future; conflicts checked in service |
| Concurrency | Row lock on the slot + `IntegrityError` handling around the insert |
| Database | Partial unique index `uq_appointments_active_slot (slot_id) WHERE status IN ('pending','confirmed')` and `uq_appointments_active_user_start (user_id, start_time) WHERE status IN ('pending','confirmed')` — a cancelled appointment frees the slot automatically |

Supported identically by PostgreSQL and SQLite (partial indexes).

## 5. Data model

```
users 1──* conversation_sessions 1──* messages
users 1──* appointments *──1 doctors *──1 departments
appointments *──1 appointment_slots (unique per doctor+start_time)
knowledge_documents 1──* (vector index rows, keyed by str(id))
```

All timestamps are timezone-naive UTC. Statuses are strings with CHECK constraints (portable across DBs) and Pydantic-side validation.

## 6. Retrieval (RAG)

1. `knowledge_documents` (SQL) is the source of truth; `ensure_indexed()` compares active-doc count with vector-store count and reindexes on drift.
2. Query → embedder (`hashing` offline / OpenAI embeddings with key) → ChromaDB cosine top-k.
3. Hits joined back to SQL rows (metadata validation, active flag).
4. SQL `ILIKE` keyword fallback when vectors return nothing.

## 7. LLM providers

| | OpenAI-compatible | Offline rule-based |
|---|---|---|
| Transport | `httpx` POST `{LLM_BASE_URL}/chat/completions` with `tools` | none |
| Planning | model emits `tool_calls` | regex intent detector + arg extractors (date/time/booking-id/doctor/department) |
| Final answer | model text grounded in tool results | deterministic templates over tool JSON |
| Used when | `LLM_API_KEY` set (`auto`/`openai`) | no key, `offline` mode, or API failure fallback |
| Tests | `httpx.MockTransport` | default |

Both providers share the identical tool registry — behaviour differences are only in *how* the next step is chosen.

## 8. Security model

- **Authentication** — JWT Bearer (`sub` = user id, `role` claim); `get_current_user` / `get_current_user_optional` dependencies.
- **Authorization** — `require_admin` for admin routes; appointments/sessions scoped to the owner (cross-user → 404, no existence leak).
- **Passwords** — bcrypt (cost 12), complexity validated by Pydantic.
- **Rate limiting** — sliding window per client+route on auth (10/min) and chat (30/min), configurable.
- **Input handling** — Pydantic v2 validation on every body/query; uniform 422 envelope.
- **Production guards** — startup refuses default `SECRET_KEY`, non-PostgreSQL `DATABASE_URL` or `CORS_ORIGINS=*`.
- **Headers** — `X-Request-ID` generated per request; CORS allowlist from env.

## 9. Configuration & environments

- `development` — SQLite default, debug on, offline-friendly defaults.
- `testing` — set by `tests/conftest.py`: offline LLM, in-memory vector store, temp SQLite, high rate limits.
- `production` — guard-rails above; secrets exclusively from environment.

## 10. Scaling notes

- Horizontal scale: move rate limiting and session affinity to Redis; run N uvicorn workers (each has its own limiter today).
- The ChromaDB directory should be a persistent volume; swap to a Chroma/Weaviate/Qdrant service for multi-node deployments by re-implementing `VectorStore`.
- Chat history trimming (last 12 turns) bounds LLM token usage; `agent_max_steps` bounds tool-loop cost.
