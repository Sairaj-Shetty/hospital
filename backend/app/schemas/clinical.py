"""Pydantic schemas — departments, doctors, slots."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DepartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    description: str


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=4000)


class DoctorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    department_id: int
    name: str
    specialization: str
    qualifications: str
    bio: str
    experience_years: int
    consultation_fee: float
    is_active: bool
    data_source: str
    department_name: Optional[str] = None


class DoctorCreate(BaseModel):
    department_id: int
    name: str = Field(min_length=2, max_length=120)
    specialization: str = Field(default="", max_length=160)
    qualifications: str = Field(default="", max_length=200)
    bio: str = Field(default="", max_length=4000)
    experience_years: int = Field(default=0, ge=0, le=60)
    consultation_fee: float = Field(default=0.0, ge=0)


class SlotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    doctor_id: int
    start_time: datetime
    duration_minutes: int
    status: str
    is_booked: bool = False


class SlotCreate(BaseModel):
    # doctor_id comes from the path parameter (set by the router)
    doctor_id: Optional[int] = None
    start_time: datetime
    duration_minutes: int = Field(default=30, gt=0, le=180)
    status: str = Field(default="open")


class SlotBatchCreate(BaseModel):
    """Admin helper: create every slot in a date range at a fixed interval."""

    # doctor_id comes from the path parameter (set by the router)
    doctor_id: Optional[int] = None
    start_date: date
    end_date: date
    times: list[str] = Field(
        default_factory=lambda: ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"],
        description="Local wall-clock times (HH:MM) to create on each date",
    )
    duration_minutes: int = Field(default=30, gt=0, le=180)
