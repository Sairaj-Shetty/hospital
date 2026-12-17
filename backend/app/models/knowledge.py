"""Hospital knowledge document model (source of truth for the RAG store)."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Index, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.models.mixins import TimestampMixin


class KnowledgeDocument(Base, TimestampMixin):
    __tablename__ = "knowledge_documents"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('sample_content','public_reference')",
            name="ck_knowledge_source_type",
        ),
        Index("ix_knowledge_category", "category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    slug: Mapped[str] = mapped_column(String(220), unique=True, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="general")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Where the information comes from: internal sample content vs. a public
    # reference URL (kept for auditability — never scraped private data).
    source_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="sample_content"
    )
    source_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    tags: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
