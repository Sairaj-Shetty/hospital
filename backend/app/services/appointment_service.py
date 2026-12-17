"""Appointment workflow service.

All booking / rescheduling / cancellation logic lives here, using database
transactions plus DB-level constraints to guarantee no double bookings.
"""

from __future__ import annotations

import logging
import secrets
import string
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.session import utcnow
from backend.app.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from backend.app.models import Appointment, AppointmentSlot, User
from backend.app.models.mixins import AppointmentStatus, SlotStatus
from backend.app.repositories.appointment_repository import AppointmentRepository
from backend.app.repositories.clinical_repository import DoctorRepository, SlotRepository
from backend.app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)

_BOOKING_PREFIX = "HA"
_BOOKING_BODY_LEN = 6


def generate_booking_id() -> str:
    """Unique human-friendly booking reference, e.g. 'HA-4KD9P2'."""
    alphabet = string.ascii_uppercase + string.digits
    body = "".join(secrets.choice(alphabet) for _ in range(_BOOKING_BODY_LEN))
    return f"{_BOOKING_PREFIX}-{body}"


def parse_date(date_str: str) -> datetime:
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d")
    except (ValueError, AttributeError):
        raise ValidationDomainError("Invalid date format, expected YYYY-MM-DD")


def parse_time(time_str: str) -> timedelta:
    try:
        t = datetime.strptime(time_str.strip(), "%H:%M")
    except (ValueError, AttributeError):
        raise ValidationDomainError("Invalid time format, expected HH:MM (24h)")
    return timedelta(hours=t.hour, minutes=t.minute)


class AppointmentService:
    def __init__(self, db: Session):
        self.db = db
        self.appointments = AppointmentRepository(db)
        self.slots = SlotRepository(db)
        self.doctors = DoctorRepository(db)
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ #
    # Booking
    # ------------------------------------------------------------------ #
    def book(
        self,
        user: User,
        *,
        slot_id: Optional[int] = None,
        doctor_id: Optional[int] = None,
        date: Optional[str] = None,
        time: Optional[str] = None,
        reason: Optional[str] = None,
        patient_notes: Optional[str] = None,
    ) -> Appointment:
        """Create a confirmed appointment inside a single transaction."""
        slot = self._resolve_slot(slot_id=slot_id, doctor_id=doctor_id, date=date, time=time)
        now = utcnow()

        # Past-slot guard
        if slot.start_time <= now:
            raise ConflictError(
                "That slot is in the past and cannot be booked", code="slot_past"
            )

        # Row lock (PostgreSQL) + availability checks
        locked = self.slots.get_for_update(slot.id) or slot
        if locked.status != SlotStatus.OPEN:
            raise ConflictError("That slot is blocked and unavailable", code="slot_blocked")
        existing = self.appointments.active_appointment_for_slot(locked.id)
        if existing is not None:
            raise ConflictError(
                "This slot has already been booked", code="slot_taken",
                slot_id=locked.id,
            )

        # A patient must not double-book themselves at the same start time.
        clash = self.appointments.active_appointment_for_user_at(user.id, locked.start_time)
        if clash is not None:
            raise ConflictError(
                "You already have an appointment at that time",
                code="user_time_conflict",
                conflicting_booking_id=clash.booking_id,
            )

        appointment = Appointment(
            booking_id=self._unique_booking_id(),
            user_id=user.id,
            doctor_id=locked.doctor_id,
            slot_id=locked.id,
            start_time=locked.start_time,
            status=AppointmentStatus.CONFIRMED,
            reason=(reason or None),
            patient_notes=(patient_notes or None),
            reschedule_count=0,
        )
        try:
            self.appointments.create(appointment)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            logger.warning("Double-booking race detected: %s", exc.orig)
            raise ConflictError(
                "This slot was just taken by another booking", code="slot_taken"
            )
        self.db.refresh(appointment)
        return appointment

    # ------------------------------------------------------------------ #
    # Rescheduling
    # ------------------------------------------------------------------ #
    def reschedule(
        self,
        booking_id: str,
        user: User,
        *,
        slot_id: Optional[int] = None,
        date: Optional[str] = None,
        time: Optional[str] = None,
    ) -> Appointment:
        appointment = self._get_owned_appointment(booking_id, user)
        if appointment.status not in AppointmentStatus.ACTIVE:
            raise ConflictError(
                f"Appointment {appointment.booking_id} is {appointment.status} and cannot be rescheduled",
                code="invalid_status",
            )

        new_slot = self._resolve_slot(
            slot_id=slot_id,
            doctor_id=appointment.doctor_id,
            date=date,
            time=time,
            allow_doctor_fallback=False,
        )
        if new_slot.id == appointment.slot_id:
            raise ValidationDomainError(
                "New slot is the same as the current one", code="same_slot"
            )
        if new_slot.start_time <= utcnow():
            raise ConflictError("Cannot reschedule into the past", code="slot_past")

        locked = self.slots.get_for_update(new_slot.id) or new_slot
        if locked.status != SlotStatus.OPEN:
            raise ConflictError("That slot is blocked and unavailable", code="slot_blocked")
        existing = self.appointments.active_appointment_for_slot(locked.id)
        if existing is not None and existing.id != appointment.id:
            raise ConflictError(
                "The requested slot is already booked", code="slot_taken"
            )
        clash = self.appointments.active_appointment_for_user_at(
            user.id, locked.start_time, exclude_id=appointment.id
        )
        if clash is not None:
            raise ConflictError(
                "You already have an appointment at that time",
                code="user_time_conflict",
                conflicting_booking_id=clash.booking_id,
            )

        appointment.slot_id = locked.id
        appointment.start_time = locked.start_time
        appointment.doctor_id = locked.doctor_id
        appointment.reschedule_count += 1
        appointment.rescheduled_at = utcnow()
        appointment.updated_at = utcnow()
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            logger.warning("Reschedule race detected: %s", exc.orig)
            raise ConflictError(
                "The requested slot was just taken", code="slot_taken"
            )
        self.db.refresh(appointment)
        return appointment

    # ------------------------------------------------------------------ #
    # Cancellation
    # ------------------------------------------------------------------ #
    def cancel(self, booking_id: str, user: User, reason: Optional[str] = None) -> Appointment:
        appointment = self._get_owned_appointment(booking_id, user)
        if appointment.status not in AppointmentStatus.ACTIVE:
            raise ConflictError(
                f"Appointment {appointment.booking_id} is already {appointment.status}",
                code="invalid_status",
            )
        appointment.status = AppointmentStatus.CANCELLED
        appointment.cancelled_at = utcnow()
        appointment.updated_at = utcnow()
        if reason:
            appointment.patient_notes = (
                (appointment.patient_notes + "\n") if appointment.patient_notes else ""
            ) + f"Cancellation reason: {reason}"
        self.db.commit()
        self.db.refresh(appointment)
        # The partial unique index releases the slot automatically because the
        # appointment is no longer in ('pending','confirmed').
        return appointment

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #
    def list_for_user(
        self, user: User, status: Optional[str] = None
    ) -> Tuple[List[Appointment], int]:
        self._validate_status(status)
        return self.appointments.list_for_user(user.id, status=status)

    def get_owned(self, booking_id: str, user: User) -> Appointment:
        return self._get_owned_appointment(booking_id, user)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _get_owned_appointment(self, booking_id: str, user: User) -> Appointment:
        appointment = self.appointments.get_by_booking_id(booking_id)
        if appointment is None:
            raise NotFoundError(f"Appointment {booking_id} not found", code="appointment_not_found")
        if appointment.user_id != user.id and not user.is_admin:
            # Do not leak the existence of other patients' appointments.
            raise NotFoundError(f"Appointment {booking_id} not found", code="appointment_not_found")
        return appointment

    def _resolve_slot(
        self,
        *,
        slot_id: Optional[int],
        doctor_id: Optional[int],
        date: Optional[str],
        time: Optional[str],
        allow_doctor_fallback: bool = True,
    ) -> AppointmentSlot:
        if slot_id is not None:
            slot = self.slots.get(slot_id)
            if slot is None:
                raise NotFoundError(f"Slot {slot_id} not found", code="slot_not_found")
            return slot

        if doctor_id is None:
            raise ValidationDomainError(
                "Either slot_id or doctor_id (with date & time) is required",
                code="missing_slot_identifier",
            )
        doctor = self.doctors.get(doctor_id)
        if doctor is None or not doctor.is_active:
            raise NotFoundError(f"Doctor {doctor_id} not found", code="doctor_not_found")

        if not date or not time:
            raise ValidationDomainError(
                "Both date (YYYY-MM-DD) and time (HH:MM) are required",
                code="missing_date_or_time",
            )
        start = parse_date(date) + parse_time(time)
        slot = self.slots.find_open_slot(doctor.id, start)
        if slot is None:
            # Distinguish: exists-but-taken vs. never existed vs. blocked.
            any_slot = None
            for s in self.slots.list_for_doctor(doctor.id, date_from=start, date_to=start + timedelta(minutes=1)):
                any_slot = s
                break
            if any_slot is not None and any_slot.status == SlotStatus.BLOCKED:
                raise ConflictError("That slot is blocked and unavailable", code="slot_blocked")
            if any_slot is not None:
                raise ConflictError("That slot is already booked", code="slot_taken")
            available = self.slots.list_for_doctor(
                doctor.id, date_from=start, date_to=start + timedelta(days=1), open_only=True
            )
            raise NotFoundError(
                "No such slot for this doctor at that time",
                code="slot_not_found",
                available_times=[s.start_time.strftime("%H:%M") for s in available[:10]],
            )
        return slot

    def _unique_booking_id(self) -> str:
        for _ in range(20):
            candidate = generate_booking_id()
            if self.appointments.get_by_booking_id(candidate) is None:
                return candidate
        raise ConflictError("Could not allocate a booking id, please retry", code="id_collision")

    @staticmethod
    def _validate_status(status: Optional[str]) -> None:
        if status is not None and status not in AppointmentStatus.ALL:
            raise ValidationDomainError(
                f"Invalid status '{status}'", code="invalid_status_filter"
            )
