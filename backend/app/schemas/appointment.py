"""Pydantic schemas — appointments."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class AppointmentBookRequest(BaseModel):
    """Book either by explicit slot id, or by doctor + date + time."""

    slot_id: Optional[int] = None
    doctor_id: Optional[int] = None
    date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    time: Optional[str] = Field(default=None, description="HH:MM (24h)")
    reason: Optional[str] = Field(default=None, max_length=500)
    patient_notes: Optional[str] = Field(default=None, max_length=2000)


class AppointmentRescheduleRequest(BaseModel):
    slot_id: Optional[int] = None
    date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    time: Optional[str] = Field(default=None, description="HH:MM (24h)")


class AppointmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    booking_id: str
    user_id: int
    doctor_id: int
    slot_id: int
    start_time: datetime
    status: str
    reason: Optional[str] = None
    patient_notes: Optional[str] = None
    reschedule_count: int
    cancelled_at: Optional[datetime] = None
    rescheduled_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    # Joined display fields
    doctor_name: Optional[str] = None
    department_name: Optional[str] = None
    patient_name: Optional[str] = None
    duration_minutes: Optional[int] = None


class AppointmentListResponse(BaseModel):
    items: list[AppointmentRead]
    total: int
