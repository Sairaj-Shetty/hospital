"""Knowledge-base endpoints (read-only)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import get_retriever, settings_dep
from backend.app.ai.retriever import KnowledgeRetriever
from backend.app.config import Settings
from backend.app.db.session import get_db
from backend.app.repositories.conversation_repository import KnowledgeRepository
from backend.app.schemas.knowledge import (
    KnowledgeDocumentRead,
    KnowledgeSearchResponse,
    KnowledgeSearchHit,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/documents", summary="List knowledge base documents (metadata only)")
def list_documents(db: Session = Depends(get_db)) -> list[KnowledgeDocumentRead]:
    repo = KnowledgeRepository(db)
    return [KnowledgeDocumentRead.model_validate(d) for d in repo.list()]


@router.get("/search", response_model=KnowledgeSearchResponse, summary="Semantic search over hospital info")
def search(
    q: str = Query(min_length=2, max_length=300, description="Search query"),
    top_k: Optional[int] = Query(default=None, ge=1, le=8),
    db: Session = Depends(get_db),
    retriever: KnowledgeRetriever = Depends(get_retriever),
    settings: Settings = Depends(settings_dep),
) -> KnowledgeSearchResponse:
    hits = retriever.search(db, q, top_k=top_k or settings.retrieval_top_k)
    return KnowledgeSearchResponse(
        query=q,
        hits=[KnowledgeSearchHit(**h.to_dict()) for h in hits],
    )
