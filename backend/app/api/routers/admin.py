"""Admin endpoints: operational stats and appointment oversight."""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.api.deps import require_admin, settings_dep
from backend.app.config import Settings
from backend.app.db.session import get_db, utcnow
from backend.app.models import AppointmentSlot, Department, Doctor, User
from backend.app.models.mixins import AppointmentStatus, SlotStatus
from backend.app.repositories.appointment_repository import AppointmentRepository
from backend.app.schemas.appointment import AppointmentListResponse
from backend.app.schemas.knowledge import AdminStats
from backend.app.api.routers.appointments import _read

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats", response_model=AdminStats, summary="Dashboard statistics (admin)")
def stats(
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
    settings: Settings = Depends(settings_dep),
) -> AdminStats:
    now = utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    appt_repo = AppointmentRepository(db)
    by_status = appt_repo.stats_by_status()
    # guarantee every status key exists for the frontend
    for status in AppointmentStatus.ALL:
        by_status.setdefault(status, 0)

    return AdminStats(
        users=int(db.execute(select(func.count(User.id))).scalar_one()),
        doctors=int(db.execute(select(func.count(Doctor.id))).scalar_one()),
        departments=int(db.execute(select(func.count(Department.id))).scalar_one()),
        open_slots=int(
            db.execute(
                select(func.count(AppointmentSlot.id)).where(
                    AppointmentSlot.status == SlotStatus.OPEN
                )
            ).scalar_one()
        ),
        appointments_total=appt_repo.count_total(),
        appointments_by_status=by_status,
        appointments_today=appt_repo.count_on_date(day_start, day_end),
        upcoming_appointments=appt_repo.count_upcoming(now),
    )


@router.get(
    "/appointments",
    response_model=AppointmentListResponse,
    summary="All appointments (admin)",
)
def all_appointments(
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> AppointmentListResponse:
    from backend.app.services.appointment_service import AppointmentService

    if status is not None:
        AppointmentService._validate_status(status)
    repo = AppointmentRepository(db)
    items = repo.list_all(status=status)
    return AppointmentListResponse(items=[_read(a) for a in items], total=len(items))
