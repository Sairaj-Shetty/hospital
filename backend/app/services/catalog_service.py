"""Catalog service — departments, doctors, slots (read + admin write)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.session import utcnow
from backend.app.exceptions import ConflictError, NotFoundError, ValidationDomainError
from backend.app.models import AppointmentSlot, Department, Doctor
from backend.app.models.mixins import SlotStatus
from backend.app.repositories.clinical_repository import (
    DepartmentRepository,
    DoctorRepository,
    SlotRepository,
)


def _slugify(text: str) -> str:
    return "-".join("".join(c.lower() if c.isalnum() else " " for c in text).split())


class CatalogService:
    def __init__(self, db: Session):
        self.db = db
        self.departments = DepartmentRepository(db)
        self.doctors = DoctorRepository(db)
        self.slots = SlotRepository(db)

    # ------------------------------------------------------------------ #
    # Departments
    # ------------------------------------------------------------------ #
    def list_departments(self) -> List[Department]:
        return self.departments.list()

    def get_department(self, department_id: int) -> Department:
        dept = self.departments.get(department_id)
        if dept is None:
            raise NotFoundError(f"Department {department_id} not found", code="department_not_found")
        return dept

    def create_department(self, name: str, description: str = "") -> Department:
        if self.departments.get_by_name(name) is not None:
            raise ConflictError(f"Department '{name}' already exists", code="department_exists")
        dept = Department(name=name.strip(), slug=_slugify(name), description=description)
        try:
            return self.departments.create(dept)
        except IntegrityError:
            self.db.rollback()
            raise ConflictError(f"Department '{name}' already exists", code="department_exists")

    # ------------------------------------------------------------------ #
    # Doctors
    # ------------------------------------------------------------------ #
    def list_doctors(
        self,
        department_id: Optional[int] = None,
        department_name: Optional[str] = None,
        name_query: Optional[str] = None,
    ) -> List[Doctor]:
        return self.doctors.list(
            department_id=department_id,
            department_name=department_name,
            name_query=name_query,
        )

    def get_doctor(self, doctor_id: int) -> Doctor:
        doctor = self.doctors.get(doctor_id)
        if doctor is None or not doctor.is_active:
            raise NotFoundError(f"Doctor {doctor_id} not found", code="doctor_not_found")
        return doctor

    def create_doctor(self, payload) -> Doctor:
        """payload: schemas.clinical.DoctorCreate"""
        if self.departments.get(payload.department_id) is None:
            raise NotFoundError(
                f"Department {payload.department_id} not found", code="department_not_found"
            )
        doctor = Doctor(
            department_id=payload.department_id,
            name=payload.name.strip(),
            specialization=payload.specialization.strip(),
            qualifications=payload.qualifications.strip(),
            bio=payload.bio.strip(),
            experience_years=payload.experience_years,
            consultation_fee=payload.consultation_fee,
            is_active=True,
            data_source="admin_created",
        )
        try:
            return self.doctors.create(doctor)
        except IntegrityError:
            self.db.rollback()
            raise ConflictError(
                "A doctor with that name already exists in the department",
                code="doctor_exists",
            )

    # ------------------------------------------------------------------ #
    # Slots
    # ------------------------------------------------------------------ #
    def get_doctor_slots(
        self,
        doctor_id: int,
        day: Optional[date] = None,
        include_booked: bool = True,
    ) -> List[AppointmentSlot]:
        self.get_doctor(doctor_id)  # 404 for unknown doctors
        date_from = datetime.combine(day, time.min) if day else utcnow()
        date_to = date_from + timedelta(days=1) if day else None
        slots = self.slots.list_for_doctor(
            doctor_id, date_from=date_from, date_to=date_to
        )
        booked_ids = self.slots.booked_slot_ids([s.id for s in slots])
        for s in slots:
            s.is_booked = s.id in booked_ids  # type: ignore[attr-defined]
        if not include_booked:
            slots = [s for s in slots if s.id not in booked_ids]
        return slots

    def create_slot(self, payload) -> AppointmentSlot:
        """payload: schemas.clinical.SlotCreate"""
        self.get_doctor(payload.doctor_id)
        if payload.status not in SlotStatus.ALL:
            raise ValidationDomainError(f"Invalid slot status '{payload.status}'")
        slot = AppointmentSlot(
            doctor_id=payload.doctor_id,
            start_time=_as_utc_naive(payload.start_time),
            duration_minutes=payload.duration_minutes,
            status=payload.status,
        )
        try:
            return self.slots.create(slot)
        except IntegrityError:
            self.db.rollback()
            raise ConflictError(
                "A slot already exists for this doctor at that time",
                code="slot_exists",
            )

    def create_slot_batch(self, payload) -> List[AppointmentSlot]:
        """payload: schemas.clinical.SlotBatchCreate — admin bulk helper."""
        self.get_doctor(payload.doctor_id)
        if payload.start_date > payload.end_date:
            raise ValidationDomainError("start_date must be on or before end_date")
        if (payload.end_date - payload.start_date).days > 60:
            raise ValidationDomainError("Batch creation limited to 60 days")
        if not payload.times:
            raise ValidationDomainError("At least one time (HH:MM) is required")

        created: List[AppointmentSlot] = []
        skipped = 0
        current = payload.start_date
        while current <= payload.end_date:
            for t in payload.times:
                try:
                    hh, mm = t.split(":")
                    start = datetime.combine(current, time(int(hh), int(mm)))
                except (ValueError, AttributeError):
                    raise ValidationDomainError(f"Invalid time '{t}', expected HH:MM")
                if start <= utcnow():
                    skipped += 1
                    continue
                slot = AppointmentSlot(
                    doctor_id=payload.doctor_id,
                    start_time=start,
                    duration_minutes=payload.duration_minutes,
                    status=SlotStatus.OPEN,
                )
                try:
                    created.append(self.slots.create(slot))
                except IntegrityError:
                    self.db.rollback()
                    skipped += 1
            current += timedelta(days=1)
        if not created and skipped:
            raise ConflictError(
                "No new slots were created (all times are in the past or already exist)",
                code="no_slots_created",
                skipped=skipped,
            )
        return created

def _as_utc_naive(dt: datetime) -> datetime:
    """Normalise to timezone-naive UTC for storage consistency."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt
