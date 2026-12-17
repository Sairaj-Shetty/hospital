# Deployment Plan — Hospital AI Assistant

> **STATUS: PREPARED, NOT EXECUTED.**
> No deployment will happen until the owner explicitly approves with:
> `APPROVED — START FINAL DEPLOYMENT.`
> This document defines the target architecture, configuration and the exact
> verification steps that will run after approval.

---

## 1. Recommended hosting architecture

```
                    ┌──────────────────────────────┐
   users ──────────▶│  Streamlit Community Cloud    │  frontend (port 8501)
                    │  streamlit run frontend/app  │
                    └──────────────┬───────────────┘
                                   │ HTTPS (BACKEND_URL)
                    ┌──────────────▼───────────────┐
                    │  Render / Railway / Fly.io   │  backend (uvicorn)
                    │  Docker or build command     │  Gunicorn/Uvicorn workers
                    │  env: all secrets via UI     │
                    └──────────────┬───────────────┘
                                   │ psycopg2 (TLS)
                    ┌──────────────▼───────────────┐
                    │  Managed PostgreSQL 15+      │  Neon / Supabase / RDS
                    │  daily backups, pgbouncer    │
                    └──────────────────────────────┘

  ChromaDB: persistent disk volume on the backend host (./data/chroma)
  LLM:      OpenAI-compatible API (secret), offline provider as fallback
```

Alternative all-in-one: single Docker Compose stack (backend + frontend + postgres) on any VPS.

### Dockerfile (backend) — prepared for approval

```dockerfile
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && python -m backend.app.db.seed --no-tables && uvicorn backend.app.main:app --host 0.0.0.0 --port 8000"]
```

---

## 2. Environment configuration (production)

Set exclusively through the host's secret store — never in the repo:

| Variable | Value |
|---|---|
| `ENVIRONMENT` | `production` |
| `SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DATABASE_URL` | `postgresql+psycopg2://user:pass@host:5432/hospital` |
| `CORS_ORIGINS` | exact frontend origin(s), e.g. `https://<app>.streamlit.io` |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | strong, unique credentials |
| `DEMO_EMAIL` / `DEMO_PASSWORD` | strong credentials or disable via `SEED_DEMO_USER=false` |
| `LLM_PROVIDER` | `openai` (or `auto`) |
| `LLM_API_KEY` | API secret |
| `LLM_BASE_URL` / `LLM_MODEL` | provider endpoint & model |
| `VECTOR_STORE` | `chroma` (with persistent volume) |
| `BACKEND_URL` | public backend URL for the frontend |

Production start-up **fails fast** if `SECRET_KEY` is default, `DATABASE_URL` is not PostgreSQL, or `CORS_ORIGINS=*`.

---

## 3. Deployment steps (after approval)

1. Provision PostgreSQL; run `alembic upgrade head`.
2. Deploy backend container/service; set env vars; run `python -m backend.app.db.seed --no-tables` once for sample data + knowledge index (or seed an empty KB and upload real documents).
3. Deploy frontend with `BACKEND_URL=<public backend URL>`.
4. Configure HTTPS and the CORS allowlist on both sides.
5. Run the verification checklist below.
6. Update README with the live URL and screenshots.

### Post-deploy verification checklist

- [ ] `GET /api/v1/health` → `status: ok`, `database.connected: true`
- [ ] OpenAPI `/docs` reachable, no auth leakage in schema
- [ ] Register a fresh user through the **public frontend**
- [ ] Book a slot → row visible via `GET /appointments/me` **after restarting the backend** (persistence proof)
- [ ] Double-book the same slot from a second account → 409
- [ ] Reschedule + cancel through both the UI and the AI assistant
- [ ] Knowledge search returns the expected document
- [ ] Chat without login still works; booking without login is refused
- [ ] Admin stats load; patient account gets 403 on `/admin/*`
- [ ] Rate limiting returns 429 under rapid chat spam
- [ ] Logs show request IDs; no secrets in logs or error bodies

---

## 4. Operational notes

- **Migrations** run automatically in the container command (or via a release-phase hook).
- **Backups**: rely on the managed DB's automated backups + weekly logical dump (`pg_dump`).
- **Monitoring**: `/api/v1/health` as the uptime probe; rotate logs via the platform.
- **Cost control**: the offline LLM/embedding fallbacks keep the system functional if the API key is removed; set provider-side spending limits.
- **Not included**: real hospital integrations, patient-data pipelines, payment processing — out of scope by design.
