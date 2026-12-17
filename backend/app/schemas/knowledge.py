"""Pydantic schemas — knowledge base & admin responses."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict


class KnowledgeDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    slug: str
    category: str
    source_type: str
    source_url: Optional[str] = None
    tags: Optional[list] = None


class KnowledgeSearchHit(BaseModel):
    id: int
    title: str
    category: str
    content: str
    source_type: str
    source_url: Optional[str] = None
    score: float


class KnowledgeSearchResponse(BaseModel):
    query: str
    hits: list[KnowledgeSearchHit]


class AdminStats(BaseModel):
    users: int
    doctors: int
    departments: int
    open_slots: int
    appointments_total: int
    appointments_by_status: dict[str, int]
    appointments_today: int
    upcoming_appointments: int
