"""Retrieval service over the hospital knowledge base (RAG)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional

from sqlalchemy.orm import Session

from backend.app.ai.embeddings import EmbeddingProvider
from backend.app.ai.vector_store import VectorStore
from backend.app.config import Settings
from backend.app.repositories.conversation_repository import KnowledgeRepository

logger = logging.getLogger(__name__)


@dataclass
class KnowledgeHit:
    id: int
    title: str
    category: str
    content: str
    source_type: str
    source_url: Optional[str]
    score: float

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "category": self.category,
            "content": self.content,
            "source_type": self.source_type,
            "source_url": self.source_url,
            "score": round(self.score, 4),
        }


class KnowledgeRetriever:
    """Keeps the vector store in sync with `knowledge_documents` and answers
    similarity queries. Falls back to SQL keyword search when the vector
    store has nothing relevant."""

    def __init__(
        self,
        settings: Settings,
        embedder: EmbeddingProvider,
        store: VectorStore,
    ):
        self.settings = settings
        self.embedder = embedder
        self.store = store

    # ------------------------------------------------------------------ #
    def ensure_indexed(self, db: Session) -> None:
        """Idempotent sync: reindex when the store and the documents table
        disagree about how many active documents exist."""
        repo = KnowledgeRepository(db)
        expected = repo.count_active()
        try:
            have = self.store.count()
        except Exception:  # pragma: no cover
            have = -1
        if have != expected:
            self.reindex(db)

    def reindex(self, db: Session) -> int:
        """Full rebuild of the vector index from the documents table."""
        repo = KnowledgeRepository(db)
        docs = repo.list(active_only=True)
        if not docs:
            logger.info("No knowledge documents to index")
            return 0
        ids = [str(d.id) for d in docs]
        texts = [f"{d.title}\n{d.category}\n{d.content}" for d in docs]
        metadatas = [
            {
                "doc_id": d.id,
                "title": d.title,
                "category": d.category,
                "source_type": d.source_type,
                "source_url": d.source_url or "",
            }
            for d in docs
        ]
        embeddings = self.embedder.embed(texts)
        # Replace the whole index for consistency.
        try:
            self.store.clear()
        except Exception:  # pragma: no cover
            pass
        self.store.upsert(ids, embeddings, texts, metadatas)
        logger.info("Indexed %d knowledge documents via %s", len(docs), self.store.name)
        return len(docs)

    # ------------------------------------------------------------------ #
    def search(self, db: Session, query: str, top_k: Optional[int] = None) -> List[KnowledgeHit]:
        query = (query or "").strip()
        top_k = top_k or self.settings.retrieval_top_k
        if not query:
            return []

        self.ensure_indexed(db)

        try:
            embedding = self.embedder.embed([query])[0]
            hits = self.store.query(embedding, top_k=top_k)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Vector search failed (%s); using keyword fallback", exc)
            hits = []

        results: List[KnowledgeHit] = []
        seen: set[int] = set()
        repo = KnowledgeRepository(db)
        for hit in hits:
            doc_id = _extract_doc_id(hit.metadata)
            if doc_id is None or doc_id in seen:
                continue
            doc = repo.get(doc_id)
            if doc is None or not doc.is_active:
                continue
            seen.add(doc_id)
            results.append(
                KnowledgeHit(
                    id=doc.id,
                    title=doc.title,
                    category=doc.category,
                    content=doc.content,
                    source_type=doc.source_type,
                    source_url=doc.source_url,
                    score=hit.score,
                )
            )

        # Keyword fallback when vectors found nothing usable.
        if len(results) < top_k:
            for doc in repo.keyword_search(query, limit=top_k):
                if doc.id in seen:
                    continue
                seen.add(doc.id)
                results.append(
                    KnowledgeHit(
                        id=doc.id,
                        title=doc.title,
                        category=doc.category,
                        content=doc.content,
                        source_type=doc.source_type,
                        source_url=doc.source_url,
                        score=0.0,
                    )
                )
                if len(results) >= top_k:
                    break
        return results[:top_k]


def _extract_doc_id(metadata: dict) -> Optional[int]:
    raw = metadata.get("doc_id")
    if raw is None:
        raw = metadata.get("document", "")
    try:
        return int(raw)
    except (TypeError, ValueError):
        # document text fallback: match by title later — skip
        return None
