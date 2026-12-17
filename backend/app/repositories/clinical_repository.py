"""Repository layer — departments, doctors and slots."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from backend.app.models import AppointmentSlot, Department, Doctor
from backend.app.models.appointment import Appointment as AppointmentModel
from backend.app.models.mixins import AppointmentStatus, SlotStatus


class DepartmentRepository:
    def __init__(self, db: Session):
        self.db = db

    def list(self) -> List[Department]:
        stmt = select(Department).order_by(Department.name)
        return list(self.db.execute(stmt).scalars())

    def get(self, department_id: int) -> Optional[Department]:
        return self.db.get(Department, department_id)

    def get_by_name(self, name: str) -> Optional[Department]:
        stmt = select(Department).where(Department.name.ilike(name.strip()))
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, department: Department) -> Department:
        self.db.add(department)
        self.db.flush()
        return department


class DoctorRepository:
    def __init__(self, db: Session):
        self.db = db

    def list(
        self,
        department_id: Optional[int] = None,
        department_name: Optional[str] = None,
        name_query: Optional[str] = None,
        active_only: bool = True,
    ) -> List[Doctor]:
        stmt = select(Doctor).options(joinedload(Doctor.department))
        if active_only:
            stmt = stmt.where(Doctor.is_active.is_(True))
        if department_id is not None:
            stmt = stmt.where(Doctor.department_id == department_id)
        if department_name:
            stmt = stmt.join(Doctor.department).where(
                Department.name.ilike(f"%{department_name.strip()}%")
            )
        if name_query:
            stmt = stmt.where(Doctor.name.ilike(f"%{name_query.strip()}%"))
        stmt = stmt.order_by(Doctor.name)
        return list(self.db.execute(stmt).scalars().unique())

    def get(self, doctor_id: int) -> Optional[Doctor]:
        stmt = (
            select(Doctor)
            .options(joinedload(Doctor.department))
            .where(Doctor.id == doctor_id)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, doctor: Doctor) -> Doctor:
        self.db.add(doctor)
        self.db.flush()
        return doctor


class SlotRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, slot_id: int) -> Optional[AppointmentSlot]:
        return self.db.get(AppointmentSlot, slot_id)

    def get_for_update(self, slot_id: int) -> Optional[AppointmentSlot]:
        """Row-locked fetch (PostgreSQL). No-op lock on SQLite, which
        serialises writers anyway."""
        stmt = (
            select(AppointmentSlot)
            .where(AppointmentSlot.id == slot_id)
            .with_for_update()
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def find_open_slot(
        self, doctor_id: int, start_time: datetime
    ) -> Optional[AppointmentSlot]:
        stmt = select(AppointmentSlot).where(
            AppointmentSlot.doctor_id == doctor_id,
            AppointmentSlot.start_time == start_time,
            AppointmentSlot.status == SlotStatus.OPEN,
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list_for_doctor(
        self,
        doctor_id: int,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        open_only: bool = False,
    ) -> List[AppointmentSlot]:
        stmt = select(AppointmentSlot).where(AppointmentSlot.doctor_id == doctor_id)
        if date_from is not None:
            stmt = stmt.where(AppointmentSlot.start_time >= date_from)
        if date_to is not None:
            stmt = stmt.where(AppointmentSlot.start_time < date_to)
        if open_only:
            stmt = stmt.where(AppointmentSlot.status == SlotStatus.OPEN)
        stmt = stmt.order_by(AppointmentSlot.start_time)
        return list(self.db.execute(stmt).scalars())

    def list_between(
        self, start: datetime, end: datetime, open_only: bool = False
    ) -> List[AppointmentSlot]:
        stmt = select(AppointmentSlot).where(
            AppointmentSlot.start_time >= start,
            AppointmentSlot.start_time < end,
        )
        if open_only:
            stmt = stmt.where(AppointmentSlot.status == SlotStatus.OPEN)
        stmt = stmt.order_by(AppointmentSlot.start_time)
        return list(self.db.execute(stmt).scalars())

    def create(self, slot: AppointmentSlot) -> AppointmentSlot:
        self.db.add(slot)
        self.db.flush()
        return slot

    def slot_has_active_appointment(self, slot_id: int) -> bool:
        stmt = select(AppointmentModel.id).where(
            AppointmentModel.slot_id == slot_id,
            AppointmentModel.status.in_(AppointmentStatus.ACTIVE),
        )
        return self.db.execute(stmt).first() is not None

    def booked_slot_ids(self, slot_ids: List[int]) -> set[int]:
        if not slot_ids:
            return set()
        stmt = select(AppointmentModel.slot_id).where(
            AppointmentModel.slot_id.in_(slot_ids),
            AppointmentModel.status.in_(AppointmentStatus.ACTIVE),
        )
        return {row[0] for row in self.db.execute(stmt).all()}

    def count_open(self) -> int:
        from sqlalchemy import func

        stmt = select(func.count(AppointmentSlot.id)).where(
            AppointmentSlot.status == SlotStatus.OPEN
        )
        return int(self.db.execute(stmt).scalar_one())
