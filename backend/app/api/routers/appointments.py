"""Appointment booking endpoints (authenticated)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user
from backend.app.db.session import get_db
from backend.app.models import User
from backend.app.schemas.appointment import (
    AppointmentBookRequest,
    AppointmentListResponse,
    AppointmentRead,
    AppointmentRescheduleRequest,
)
from backend.app.services.appointment_service import AppointmentService

router = APIRouter(prefix="/appointments", tags=["appointments"])


def _read(appt) -> AppointmentRead:
    return AppointmentRead(
        id=appt.id,
        booking_id=appt.booking_id,
        user_id=appt.user_id,
        doctor_id=appt.doctor_id,
        slot_id=appt.slot_id,
        start_time=appt.start_time,
        status=appt.status,
        reason=appt.reason,
        patient_notes=appt.patient_notes,
        reschedule_count=appt.reschedule_count,
        cancelled_at=appt.cancelled_at,
        rescheduled_at=appt.rescheduled_at,
        created_at=appt.created_at,
        updated_at=appt.updated_at,
        doctor_name=appt.doctor.name if appt.doctor else None,
        department_name=(
            appt.doctor.department.name if appt.doctor and appt.doctor.department else None
        ),
        patient_name=appt.user.full_name if appt.user else None,
        duration_minutes=appt.slot.duration_minutes if appt.slot else None,
    )


@router.post("", response_model=AppointmentRead, status_code=201, summary="Book an appointment")
def book_appointment(
    payload: AppointmentBookRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppointmentRead:
    service = AppointmentService(db)
    appt = service.book(
        user,
        slot_id=payload.slot_id,
        doctor_id=payload.doctor_id,
        date=payload.date,
        time=payload.time,
        reason=payload.reason,
        patient_notes=payload.patient_notes,
    )
    db.refresh(appt)
    return _read(appt)


@router.get("/me", response_model=AppointmentListResponse, summary="My appointments")
def my_appointments(
    status: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppointmentListResponse:
    service = AppointmentService(db)
    items, total = service.list_for_user(user, status=status)
    return AppointmentListResponse(items=[_read(a) for a in items], total=total)


@router.get(
    "/{booking_id}",
    response_model=AppointmentRead,
    summary="Get one of my appointments by booking ID",
)
def get_appointment(
    booking_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppointmentRead:
    service = AppointmentService(db)
    return _read(service.get_owned(booking_id, user))


@router.post(
    "/{booking_id}/reschedule",
    response_model=AppointmentRead,
    summary="Reschedule an appointment",
)
def reschedule_appointment(
    booking_id: str,
    payload: AppointmentRescheduleRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppointmentRead:
    service = AppointmentService(db)
    appt = service.reschedule(
        booking_id,
        user,
        slot_id=payload.slot_id,
        date=payload.date,
        time=payload.time,
    )
    db.refresh(appt)
    return _read(appt)


@router.post(
    "/{booking_id}/cancel",
    response_model=AppointmentRead,
    summary="Cancel an appointment",
)
def cancel_appointment(
    booking_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AppointmentRead:
    service = AppointmentService(db)
    appt = service.cancel(booking_id, user)
    db.refresh(appt)
    return _read(appt)
