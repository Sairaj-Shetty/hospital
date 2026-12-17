"""Appointment model + integrity constraints that prevent double booking."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base
from backend.app.models.mixins import AppointmentStatus, TimestampMixin

if TYPE_CHECKING:  # pragma: no cover
    from backend.app.models.clinical import AppointmentSlot, Doctor
    from backend.app.models.user import User


class Appointment(Base, TimestampMixin):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','confirmed','cancelled','completed','no_show')",
            name="ck_appointments_status",
        ),
        Index("ix_appointments_user_status", "user_id", "status"),
        Index("ix_appointments_doctor_status", "doctor_id", "status"),
        Index("ix_appointments_created_at", "created_at"),
        # Database-level double-booking guard: only ONE active appointment may
        # reference a given slot, regardless of application bugs or races.
        # (Partial indexes are supported by PostgreSQL and SQLite alike, so we
        # provide the predicate for both dialects.)
        Index(
            "uq_appointments_active_slot",
            "slot_id",
            unique=True,
            sqlite_where=text("status IN ('pending','confirmed')"),
            postgresql_where=text("status IN ('pending','confirmed')"),
        ),
        # A user cannot hold two active bookings that start at the same time.
        Index(
            "uq_appointments_active_user_start",
            "user_id",
            "start_time",
            unique=True,
            sqlite_where=text("status IN ('pending','confirmed')"),
            postgresql_where=text("status IN ('pending','confirmed')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    booking_id: Mapped[str] = mapped_column(
        String(16), unique=True, nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    slot_id: Mapped[int] = mapped_column(
        ForeignKey("appointment_slots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Denormalised copy of slot start time so the unique index above works
    # even when the slot row is rescheduled.
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AppointmentStatus.CONFIRMED
    )
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    patient_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reschedule_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    rescheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="appointments")
    doctor: Mapped["Doctor"] = relationship(back_populates="appointments")
    slot: Mapped["AppointmentSlot"] = relationship(back_populates="appointment")

    @property
    def is_active(self) -> bool:
        return self.status in AppointmentStatus.ACTIVE

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Appointment {self.booking_id} status={self.status}>"
