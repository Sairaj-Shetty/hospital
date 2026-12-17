"""Repository layer — appointments."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.app.models import Appointment, Doctor
from backend.app.models.mixins import AppointmentStatus


class AppointmentRepository:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------ #
    def _base_query(self):
        return select(Appointment).options(
            joinedload(Appointment.doctor).joinedload(Doctor.department),
            joinedload(Appointment.slot),
            joinedload(Appointment.user),
        )

    def get_by_booking_id(self, booking_id: str) -> Optional[Appointment]:
        stmt = self._base_query().where(
            Appointment.booking_id == booking_id.upper().strip()
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_by_id(self, appointment_id: int) -> Optional[Appointment]:
        stmt = self._base_query().where(Appointment.id == appointment_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def get_for_update(self, appointment_id: int) -> Optional[Appointment]:
        stmt = (
            select(Appointment)
            .where(Appointment.id == appointment_id)
            .with_for_update()
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def active_appointment_for_slot(self, slot_id: int) -> Optional[Appointment]:
        stmt = select(Appointment).where(
            Appointment.slot_id == slot_id,
            Appointment.status.in_(AppointmentStatus.ACTIVE),
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def active_appointment_for_user_at(
        self, user_id: int, start_time: datetime, exclude_id: Optional[int] = None
    ) -> Optional[Appointment]:
        stmt = select(Appointment).where(
            Appointment.user_id == user_id,
            Appointment.start_time == start_time,
            Appointment.status.in_(AppointmentStatus.ACTIVE),
        )
        if exclude_id is not None:
            stmt = stmt.where(Appointment.id != exclude_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def list_for_user(
        self, user_id: int, status: Optional[str] = None, limit: int = 200
    ) -> Tuple[List[Appointment], int]:
        stmt = self._base_query().where(Appointment.user_id == user_id)
        if status:
            stmt = stmt.where(Appointment.status == status)
        count_stmt = select(func.count(Appointment.id)).where(
            Appointment.user_id == user_id,
            *( [Appointment.status == status] if status else [] ),
        )
        total = int(self.db.execute(count_stmt).scalar_one())
        stmt = stmt.order_by(Appointment.start_time.desc()).limit(limit)
        return list(self.db.execute(stmt).scalars().unique()), total

    def list_all(
        self,
        status: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        limit: int = 500,
    ) -> List[Appointment]:
        stmt = self._base_query()
        if status:
            stmt = stmt.where(Appointment.status == status)
        if date_from:
            stmt = stmt.where(Appointment.start_time >= date_from)
        if date_to:
            stmt = stmt.where(Appointment.start_time < date_to)
        stmt = stmt.order_by(Appointment.start_time).limit(limit)
        return list(self.db.execute(stmt).scalars().unique())

    def create(self, appointment: Appointment) -> Appointment:
        self.db.add(appointment)
        self.db.flush()
        return appointment

    # ------------------------------------------------------------------ #
    def stats_by_status(self) -> dict:
        rows = self.db.execute(
            select(Appointment.status, func.count(Appointment.id)).group_by(
                Appointment.status
            )
        ).all()
        return {status: int(count) for status, count in rows}

    def count_on_date(self, day_start: datetime, day_end: datetime) -> int:
        stmt = select(func.count(Appointment.id)).where(
            Appointment.start_time >= day_start,
            Appointment.start_time < day_end,
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_upcoming(self, now: datetime) -> int:
        stmt = select(func.count(Appointment.id)).where(
            Appointment.start_time >= now,
            Appointment.status.in_(AppointmentStatus.ACTIVE),
        )
        return int(self.db.execute(stmt).scalar_one())

    def count_total(self) -> int:
        return int(self.db.execute(select(func.count(Appointment.id))).scalar_one())
