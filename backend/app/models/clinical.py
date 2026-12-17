"""Department, Doctor and AppointmentSlot models."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base
from backend.app.models.mixins import SlotStatus, TimestampMixin

if TYPE_CHECKING:  # pragma: no cover
    from backend.app.models.appointment import Appointment


class Department(Base, TimestampMixin):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(140), unique=True, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    doctors: Mapped[List["Doctor"]] = relationship(
        back_populates="department", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Department id={self.id} name={self.name!r}>"


class Doctor(Base, TimestampMixin):
    __tablename__ = "doctors"
    __table_args__ = (
        UniqueConstraint("department_id", "name", name="uq_doctors_department_name"),
        CheckConstraint("experience_years >= 0", name="ck_doctors_experience"),
        CheckConstraint("consultation_fee >= 0", name="ck_doctors_fee"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    specialization: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    qualifications: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    experience_years: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consultation_fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    # Honesty flag: this demo ships clearly-labelled synthetic doctor profiles.
    data_source: Mapped[str] = mapped_column(
        String(40), nullable=False, default="sample_synthetic"
    )

    department: Mapped["Department"] = relationship(back_populates="doctors")
    slots: Mapped[List["AppointmentSlot"]] = relationship(
        back_populates="doctor", cascade="all, delete-orphan", passive_deletes=True
    )
    appointments: Mapped[List["Appointment"]] = relationship(back_populates="doctor")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Doctor id={self.id} name={self.name!r}>"


class AppointmentSlot(Base, TimestampMixin):
    """A concrete bookable time window for a doctor."""

    __tablename__ = "appointment_slots"
    __table_args__ = (
        UniqueConstraint("doctor_id", "start_time", name="uq_slots_doctor_start"),
        CheckConstraint("status IN ('open','blocked')", name="ck_slots_status"),
        CheckConstraint("duration_minutes > 0", name="ck_slots_duration"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    doctor_id: Mapped[int] = mapped_column(
        ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=SlotStatus.OPEN
    )

    doctor: Mapped["Doctor"] = relationship(back_populates="slots")
    appointment: Mapped[Optional["Appointment"]] = relationship(
        back_populates="slot", uselist=False
    )

    @property
    def is_open(self) -> bool:
        return self.status == SlotStatus.OPEN

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Slot id={self.id} doctor={self.doctor_id} start={self.start_time}>"
