"""Tool registry: the ONLY way the LLM may touch real hospital data.

Every handler executes real service logic against the database — the model
never gets to invent availability, fees or confirmations. Handlers return
JSON-serialisable dicts with a uniform `ok` flag.
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.config import Settings
from backend.app.db.session import utcnow
from backend.app.exceptions import DomainError
from backend.app.services.appointment_service import AppointmentService, parse_date
from backend.app.services.catalog_service import CatalogService

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    """Per-request context handed to every tool execution."""

    session_factory: Callable[[], Session]
    settings: Settings
    retriever: Any  # KnowledgeRetriever (avoid circular import)
    user_id: Optional[int] = None
    user_role: Optional[str] = None

    @property
    def has_user(self) -> bool:
        return self.user_id is not None

    @contextmanager
    def db(self):
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


Handler = Callable[[ToolContext, Dict[str, Any]], Dict[str, Any]]


# --------------------------------------------------------------------------- #
# Serialisation helpers
# --------------------------------------------------------------------------- #
def appointment_to_dict(appt) -> Dict[str, Any]:
    return {
        "booking_id": appt.booking_id,
        "status": appt.status,
        "start_time": appt.start_time.strftime("%Y-%m-%d %H:%M"),
        "start_time_display": appt.start_time.strftime("%Y-%m-%d %H:%M") + " UTC",
        "duration_minutes": appt.slot.duration_minutes if appt.slot else None,
        "doctor_id": appt.doctor_id,
        "doctor_name": appt.doctor.name if appt.doctor else None,
        "department": appt.doctor.department.name if appt.doctor and appt.doctor.department else None,
        "reason": appt.reason,
        "reschedule_count": appt.reschedule_count,
        "cancelled_at": appt.cancelled_at.strftime("%Y-%m-%d %H:%M") if appt.cancelled_at else None,
    }


def _error(message: str, code: str = "error", **details: Any) -> Dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message, **({"details": details} if details else {})}}


def _ok(**payload: Any) -> Dict[str, Any]:
    return {"ok": True, **payload}


# --------------------------------------------------------------------------- #
# Handlers
# --------------------------------------------------------------------------- #
def _list_departments(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    with ctx.db() as db:
        service = CatalogService(db)
        depts = service.list_departments()
        return _ok(
            departments=[
                {"id": d.id, "name": d.name, "description": d.description} for d in depts
            ]
        )


def _search_doctors(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    department = args.get("department") or args.get("department_name")
    name = args.get("name") or args.get("doctor_name")
    with ctx.db() as db:
        service = CatalogService(db)
        doctors = service.list_doctors(department_name=department, name_query=name)
        return _ok(
            doctors=[
                {
                    "id": d.id,
                    "name": d.name,
                    "specialization": d.specialization,
                    "department_name": d.department.name if d.department else None,
                    "qualifications": d.qualifications,
                    "experience_years": d.experience_years,
                    "consultation_fee": d.consultation_fee,
                    "data_source": d.data_source,
                }
                for d in doctors[:10]
            ]
        )


def _check_availability(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    date_str = args.get("date") or utcnow().date().isoformat()
    day = parse_date(date_str)
    doctor_id = args.get("doctor_id")
    doctor_name = args.get("doctor_name")
    department = args.get("department")

    with ctx.db() as db:
        catalog = CatalogService(db)
        if doctor_id:
            try:
                doctors = [catalog.get_doctor(int(doctor_id))]
            except (DomainError, ValueError, TypeError):
                return _error(f"Doctor {doctor_id} not found", code="doctor_not_found")
        else:
            doctors = catalog.list_doctors(department_name=department, name_query=doctor_name)
            doctors = [d for d in doctors if d.is_active][:5]

        if not doctors:
            return _ok(date=date_str, results=[], message="No matching doctors found.")

        day_start = datetime.combine(day, time.min)
        day_end = day_start + timedelta(days=1)
        now = utcnow()
        results = []
        for doc in doctors:
            slots = catalog.slots.list_for_doctor(
                doc.id, date_from=day_start, date_to=day_end
            )
            booked = catalog.slots.booked_slot_ids([s.id for s in slots])
            available = sorted(
                s.start_time.strftime("%H:%M")
                for s in slots
                if s.id not in booked and s.status == "open" and s.start_time > now
            )
            results.append(
                {
                    "doctor_id": doc.id,
                    "doctor_name": doc.name,
                    "department": doc.department.name if doc.department else None,
                    "specialization": doc.specialization,
                    "available_count": len(available),
                    "available_times": available[:10],
                }
            )
    return _ok(date=date_str, results=results)


def _book_appointment(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx.has_user:
        return _error(
            "You must be logged in to book an appointment. Ask the user to log in first.",
            code="auth_required",
        )
    from backend.app.models import User

    with ctx.db() as db:
        user = db.get(User, ctx.user_id)
        if user is None:
            return _error("User session expired", code="auth_required")
        service = AppointmentService(db)
        try:
            appointment = service.book(
                user,
                slot_id=args.get("slot_id"),
                doctor_id=args.get("doctor_id"),
                date=args.get("date"),
                time=args.get("time"),
                reason=args.get("reason"),
                patient_notes=args.get("patient_notes"),
            )
        except DomainError as exc:
            return _error(exc.message, code=exc.code, **exc.details)
        db.refresh(appointment)
        payload = appointment_to_dict(appointment)
    return _ok(appointment=payload)


def _list_appointments(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx.has_user:
        return _error(
            "Login required to view appointments.", code="auth_required"
        )
    from backend.app.models import User

    status = args.get("status")
    with ctx.db() as db:
        user = db.get(User, ctx.user_id)
        if user is None:
            return _error("User session expired", code="auth_required")
        service = AppointmentService(db)
        try:
            items, total = service.list_for_user(user, status=status)
        except DomainError as exc:
            return _error(exc.message, code=exc.code)
        return _ok(total=total, appointments=[appointment_to_dict(a) for a in items])


def _reschedule_appointment(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx.has_user:
        return _error("Login required to reschedule.", code="auth_required")
    from backend.app.models import User

    booking_id = args.get("booking_id")
    if not booking_id:
        return _error("booking_id is required", code="missing_booking_id")
    with ctx.db() as db:
        user = db.get(User, ctx.user_id)
        if user is None:
            return _error("User session expired", code="auth_required")
        service = AppointmentService(db)
        try:
            appointment = service.reschedule(
                booking_id,
                user,
                slot_id=args.get("slot_id"),
                date=args.get("date"),
                time=args.get("time"),
            )
        except DomainError as exc:
            return _error(exc.message, code=exc.code, **exc.details)
        db.refresh(appointment)
        payload = appointment_to_dict(appointment)
    return _ok(appointment=payload)


def _cancel_appointment(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx.has_user:
        return _error("Login required to cancel.", code="auth_required")
    from backend.app.models import User

    booking_id = args.get("booking_id")
    if not booking_id:
        return _error("booking_id is required", code="missing_booking_id")
    with ctx.db() as db:
        user = db.get(User, ctx.user_id)
        if user is None:
            return _error("User session expired", code="auth_required")
        service = AppointmentService(db)
        try:
            appointment = service.cancel(booking_id, user, reason=args.get("reason"))
        except DomainError as exc:
            return _error(exc.message, code=exc.code, **exc.details)
        db.refresh(appointment)
        payload = appointment_to_dict(appointment)
    return _ok(appointment=payload)


def _search_hospital_info(ctx: ToolContext, args: Dict[str, Any]) -> Dict[str, Any]:
    query = (args.get("query") or "").strip()
    if not query:
        return _error("query is required", code="missing_query")
    top_k = int(args.get("top_k") or ctx.settings.retrieval_top_k)
    with ctx.db() as db:
        hits = ctx.retriever.search(db, query, top_k=min(top_k, 8))
    return _ok(
        query=query,
        hits=[
            {
                "id": h.id,
                "title": h.title,
                "category": h.category,
                "content": h.content,
                "source_type": h.source_type,
                "source_url": h.source_url,
                "score": round(h.score, 4),
            }
            for h in hits
        ],
    )


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "list_departments",
        "description": "List all hospital departments with short descriptions.",
        "parameters": {"type": "object", "properties": {}, "required": []},
        "handler": _list_departments,
    },
    {
        "name": "search_doctors",
        "description": (
            "Search active doctors. Filter by department (e.g. 'cardiology') "
            "and/or doctor name. Returns sample profiles with id, "
            "specialization and consultation fee."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "department": {"type": "string", "description": "Department name or substring"},
                "name": {"type": "string", "description": "Doctor name substring"},
            },
            "required": [],
        },
        "handler": _search_doctors,
    },
    {
        "name": "check_availability",
        "description": (
            "Check available appointment slots for given doctor(s) on a date "
            "(YYYY-MM-DD, default today). Filter by doctor_id, doctor_name "
            "and/or department. Returns open times in 24h HH:MM (UTC)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "doctor_id": {"type": "integer"},
                "doctor_name": {"type": "string"},
                "department": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": [],
        },
        "handler": _check_availability,
    },
    {
        "name": "book_appointment",
        "description": (
            "Book a real appointment for the logged-in user. Requires "
            "doctor_id, date (YYYY-MM-DD) and time (HH:MM, 24h, must match an "
            "open slot). Returns the confirmed booking with a unique booking_id."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "doctor_id": {"type": "integer"},
                "date": {"type": "string"},
                "time": {"type": "string"},
                "reason": {"type": "string", "description": "Optional reason for the visit"},
                "patient_notes": {"type": "string"},
            },
            "required": ["doctor_id", "date", "time"],
        },
        "handler": _book_appointment,
    },
    {
        "name": "list_appointments",
        "description": (
            "List the logged-in user's appointments. Optional status filter: "
            "pending, confirmed, cancelled, completed, no_show."
        ),
        "parameters": {
            "type": "object",
            "properties": {"status": {"type": "string"}},
            "required": [],
        },
        "handler": _list_appointments,
    },
    {
        "name": "reschedule_appointment",
        "description": (
            "Reschedule an owned appointment to a new open slot. Requires "
            "booking_id plus either slot_id or date+time."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "booking_id": {"type": "string"},
                "slot_id": {"type": "integer"},
                "date": {"type": "string"},
                "time": {"type": "string"},
            },
            "required": ["booking_id"],
        },
        "handler": _reschedule_appointment,
    },
    {
        "name": "cancel_appointment",
        "description": "Cancel an owned appointment by booking_id.",
        "parameters": {
            "type": "object",
            "properties": {
                "booking_id": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["booking_id"],
        },
        "handler": _cancel_appointment,
    },
    {
        "name": "search_hospital_info",
        "description": (
            "Search the approved hospital knowledge base (policies, visiting "
            "hours, documents to bring, facilities, contact details, general "
            "department info). Use for any hospital-related question."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer"},
            },
            "required": ["query"],
        },
        "handler": _search_hospital_info,
    },
]


class ToolRegistry:
    def __init__(self, definitions: Optional[List[Dict[str, Any]]] = None):
        self._tools: Dict[str, Dict[str, Any]] = {}
        for defn in definitions or TOOL_DEFINITIONS:
            self.register(defn)

    def register(self, definition: Dict[str, Any]) -> None:
        self._tools[definition["name"]] = definition

    @property
    def names(self) -> List[str]:
        return sorted(self._tools)

    def openai_tools(self) -> List[Dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": defn["description"],
                    "parameters": defn["parameters"],
                },
            }
            for name, defn in sorted(self._tools.items())
        ]

    def execute(self, name: str, arguments: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
        defn = self._tools.get(name)
        if defn is None:
            return _error(f"Unknown tool '{name}'", code="unknown_tool")
        try:
            result = defn["handler"](ctx, arguments or {})
        except DomainError as exc:
            logger.info("Tool %s domain error: %s", name, exc.message)
            return _error(exc.message, code=exc.code, **exc.details)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Tool %s crashed", name)
            return _error(f"Tool execution failed: {exc}", code="tool_crash")
        return result

    def execute_json(self, name: str, arguments: Dict[str, Any], ctx: ToolContext) -> str:
        result = self.execute(name, arguments, ctx)
        return json.dumps(result, default=str)
