"""Shared model mixins and enum-like constants."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.session import utcnow


class TimestampMixin:
    """created_at / updated_at columns maintained by the application."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )


# --- String-backed status values (portable across SQLite & PostgreSQL) ------ #
class UserRole:
    PATIENT = "patient"
    ADMIN = "admin"
    ALL = (PATIENT, ADMIN)


class AppointmentStatus:
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"
    ACTIVE = (PENDING, CONFIRMED)
    ALL = (PENDING, CONFIRMED, CANCELLED, COMPLETED, NO_SHOW)


class SlotStatus:
    OPEN = "open"
    BLOCKED = "blocked"
    ALL = (OPEN, BLOCKED)


class MessageRole:
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"
    ALL = (USER, ASSISTANT, SYSTEM, TOOL)
