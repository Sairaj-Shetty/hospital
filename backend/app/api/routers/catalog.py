"""Departments, doctors and slot endpoints."""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import require_admin
from backend.app.db.session import get_db
from backend.app.models import User
from backend.app.schemas.clinical import (
    DepartmentCreate,
    DepartmentRead,
    DoctorCreate,
    DoctorRead,
    SlotBatchCreate,
    SlotCreate,
    SlotRead,
)
from backend.app.services.catalog_service import CatalogService

router = APIRouter(tags=["catalog"])


def _doctor_read(doctor) -> DoctorRead:
    return DoctorRead(
        id=doctor.id,
        department_id=doctor.department_id,
        name=doctor.name,
        specialization=doctor.specialization,
        qualifications=doctor.qualifications,
        bio=doctor.bio,
        experience_years=doctor.experience_years,
        consultation_fee=doctor.consultation_fee,
        is_active=doctor.is_active,
        data_source=doctor.data_source,
        department_name=doctor.department.name if doctor.department else None,
    )


# --------------------------------------------------------------------------- #
# Departments
# --------------------------------------------------------------------------- #
@router.get("/departments", response_model=List[DepartmentRead], summary="List departments")
def list_departments(db: Session = Depends(get_db)) -> List[DepartmentRead]:
    return CatalogService(db).list_departments()


@router.get(
    "/departments/{department_id}",
    response_model=DepartmentRead,
    summary="Get one department",
)
def get_department(department_id: int, db: Session = Depends(get_db)) -> DepartmentRead:
    return CatalogService(db).get_department(department_id)


@router.get(
    "/departments/{department_id}/doctors",
    response_model=List[DoctorRead],
    summary="Doctors in a department",
)
def department_doctors(
    department_id: int, db: Session = Depends(get_db)
) -> List[DoctorRead]:
    service = CatalogService(db)
    service.get_department(department_id)
    return [_doctor_read(d) for d in service.list_doctors(department_id=department_id)]


@router.post(
    "/departments",
    response_model=DepartmentRead,
    status_code=201,
    summary="Create a department (admin)",
)
def create_department(
    payload: DepartmentCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> DepartmentRead:
    return CatalogService(db).create_department(payload.name, payload.description)


# --------------------------------------------------------------------------- #
# Doctors
# --------------------------------------------------------------------------- #
@router.get("/doctors", response_model=List[DoctorRead], summary="List / search doctors")
def list_doctors(
    department: Optional[str] = Query(default=None, description="Department name substring"),
    name: Optional[str] = Query(default=None, description="Doctor name substring"),
    db: Session = Depends(get_db),
) -> List[DoctorRead]:
    doctors = CatalogService(db).list_doctors(department_name=department, name_query=name)
    return [_doctor_read(d) for d in doctors]


@router.get("/doctors/{doctor_id}", response_model=DoctorRead, summary="Get one doctor")
def get_doctor(doctor_id: int, db: Session = Depends(get_db)) -> DoctorRead:
    return _doctor_read(CatalogService(db).get_doctor(doctor_id))


@router.post(
    "/doctors",
    response_model=DoctorRead,
    status_code=201,
    summary="Create a doctor (admin)",
)
def create_doctor(
    payload: DoctorCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> DoctorRead:
    return _doctor_read(CatalogService(db).create_doctor(payload))


# --------------------------------------------------------------------------- #
# Slots
# --------------------------------------------------------------------------- #
@router.get(
    "/doctors/{doctor_id}/slots",
    response_model=List[SlotRead],
    summary="Available slots for a doctor",
)
def doctor_slots(
    doctor_id: int,
    date_: Optional[date] = Query(default=None, alias="date", description="YYYY-MM-DD (default: today onwards)"),
    include_booked: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> List[SlotRead]:
    slots = CatalogService(db).get_doctor_slots(
        doctor_id, day=date_, include_booked=include_booked
    )
    return [
        SlotRead(
            id=s.id,
            doctor_id=s.doctor_id,
            start_time=s.start_time,
            duration_minutes=s.duration_minutes,
            status=s.status,
            is_booked=bool(getattr(s, "is_booked", False)),
        )
        for s in slots
    ]


@router.post(
    "/doctors/{doctor_id}/slots",
    response_model=SlotRead,
    status_code=201,
    summary="Create one slot (admin)",
)
def create_slot(
    doctor_id: int,
    payload: SlotCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> SlotRead:
    payload.doctor_id = doctor_id
    slot = CatalogService(db).create_slot(payload)
    return SlotRead.model_validate(slot)


@router.post(
    "/doctors/{doctor_id}/slots/batch",
    response_model=dict,
    status_code=201,
    summary="Create a batch of slots for a date range (admin)",
)
def create_slots_batch(
    doctor_id: int,
    payload: SlotBatchCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> dict:
    payload.doctor_id = doctor_id
    created = CatalogService(db).create_slot_batch(payload)
    return {
        "created": len(created),
        "slot_ids": [s.id for s in created[:50]],
        "first_start": created[0].start_time.isoformat() if created else None,
        "last_start": created[-1].start_time.isoformat() if created else None,
    }
