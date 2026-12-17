# API Reference — Hospital AI Assistant

Base URL: `http://localhost:8000/api/v1` · Interactive docs: `/docs` · OpenJSON: `/openapi.json`

All errors:

```json
{ "error": { "code": "machine_readable_code", "message": "Human readable message", "details": {} } }
```

| HTTP | Typical codes |
|---|---|
| 401 | `missing_token`, `invalid_token`, `invalid_credentials` |
| 403 | `admin_required` |
| 404 | `doctor_not_found`, `slot_not_found`, `appointment_not_found`, `session_not_found`, `not_found` |
| 409 | `slot_taken`, `slot_past`, `slot_blocked`, `user_time_conflict`, `invalid_status`, `email_taken`, `department_exists`, `slot_exists` |
| 422 | `validation_error`, `missing_slot_identifier`, `same_slot`, `invalid_status_filter` |
| 429 | `rate_limited` (with `retry_after`) |

Authentication: `Authorization: Bearer <token>` (from `/auth/register` or `/auth/login`).

---

## Health

### `GET /health`
```json
{
  "status": "ok",
  "app": "Hospital AI Assistant",
  "environment": "development",
  "time": "2026-12-17T18:30:00+00:00",
  "database": { "connected": true, "error": null },
  "llm_provider": "offline",
  "vector_store": "chroma"
}
```

## Auth

### `POST /auth/register` → 201
```json
{ "email": "alice@example.com", "password": "Passw0rd123", "full_name": "Alice Test", "phone": "+91…" }
```
→ `{ "access_token": "…", "token_type": "bearer", "expires_in": 43200, "user": { … } }`

Password rules: ≥8 chars, at least one letter and one digit. Duplicate email → 409 `email_taken`.

### `POST /auth/login`
`{ "email", "password" }` → same token payload. Wrong credentials → 401 (no user enumeration).

### `GET /auth/me` → current `UserRead`.

## Catalog

### `GET /departments` · `GET /departments/{id}` · `GET /departments/{id}/doctors`
Public. Department: `{ id, name, slug, description }`.

### `POST /departments` (admin) → 201 `{ id, name, slug, description }`

### `GET /doctors?department=cardiology&name=priya`
Public. Doctor:

```json
{
  "id": 4, "department_id": 2, "name": "Dr. Priya Sharma",
  "specialization": "Interventional Cardiologist", "qualifications": "MBBS, MD, DM",
  "bio": "…", "experience_years": 11, "consultation_fee": 1350.0,
  "is_active": true, "data_source": "sample_synthetic", "department_name": "Cardiology"
}
```

### `POST /doctors` (admin) → 201 — body: `DoctorCreate`.

### `GET /doctors/{id}/slots?date=2026-12-20&include_booked=true`
Public. Array of `{ id, doctor_id, start_time, duration_minutes, status, is_booked }`. Times are UTC (`2026-12-20T09:00:00`).

### `POST /doctors/{id}/slots` (admin) → 201 — `{ start_time, duration_minutes?, status? }`
### `POST /doctors/{id}/slots/batch` (admin) → 201 — `{ start_date, end_date, times: ["09:00",…], duration_minutes? }` → `{ created, slot_ids, first_start, last_start }`

## Appointments (Bearer required)

### `POST /appointments` → 201
Either:

```json
{ "slot_id": 123, "reason": "checkup", "patient_notes": "…" }
```

or:

```json
{ "doctor_id": 4, "date": "2026-12-20", "time": "10:00", "reason": "…" }
```

→ `AppointmentRead`:

```json
{
  "booking_id": "HA-4KD9P2", "status": "confirmed",
  "start_time": "2026-12-20T10:00:00", "duration_minutes": 30,
  "doctor_name": "Dr. Priya Sharma", "department_name": "Cardiology",
  "patient_name": "Alice", "reschedule_count": 0, "…": "…"
}
```

Errors: 404 `doctor_not_found`/`slot_not_found` (with `details.available_times`), 409 `slot_taken`/`slot_past`/`slot_blocked`/`user_time_conflict`.

### `GET /appointments/me?status=confirmed`
→ `{ items: [AppointmentRead], total }`. `status` ∈ pending|confirmed|cancelled|completed|no_show.

### `GET /appointments/{booking_id}` → `AppointmentRead` (owner or admin; others get 404).

### `POST /appointments/{booking_id}/reschedule`
Body: `{ "slot_id": … }` or `{ "date": "…", "time": "…" }` → updated `AppointmentRead` (`reschedule_count` incremented). 409 if appointment not active or target taken; 422 `same_slot`.

### `POST /appointments/{booking_id}/cancel` → `AppointmentRead` with `status: cancelled`, `cancelled_at` set. Slot immediately released.

## Knowledge

### `GET /knowledge/documents` → metadata list (`id, title, slug, category, source_type, source_url, tags`).

### `GET /knowledge/search?q=documents&top_k=4`
→ `{ query, hits: [{ id, title, category, content, source_type, source_url, score }] }`. `q` min length 2.

## Chat

### `POST /chat/messages` (auth optional) → 200
```json
{ "message": "which doctors are available in cardiology?", "session_id": null }
```
→
```json
{
  "session_id": 12, "reply": "…", "llm_provider": "offline",
  "tool_trace": [ { "name": "check_availability", "arguments": {…}, "ok": true, "summary": "28 open slot(s) on 2026-12-20" } ]
}
```
Anonymous users can chat; booking/rescheduling tools respond with `auth_required` until login. Rate limited.

### `POST /chat/sessions` → 201 `{ id, title, created_at, updated_at }`
### `GET /chat/sessions` → the caller's sessions (empty for guests).
### `GET /chat/sessions/{id}/messages` → `[ { id, role, content, tool_metadata, created_at } ]` (owner only; others 404).

## Admin (Bearer + `role: admin`)

### `GET /admin/stats`
```json
{
  "users": 12, "doctors": 12, "departments": 8, "open_slots": 2220,
  "appointments_total": 5,
  "appointments_by_status": { "confirmed": 3, "cancelled": 1, "pending": 0, "completed": 1, "no_show": 0 },
  "appointments_today": 2, "upcoming_appointments": 4
}
```

### `GET /admin/appointments?status=&limit=` → `{ items, total }` with patient names.
