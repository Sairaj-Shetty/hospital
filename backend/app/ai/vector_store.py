"""Vector store abstraction — ChromaDB primary, in-memory fallback."""

from __future__ import annotations

import logging
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional

from backend.app.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class VectorHit:
    id: str
    score: float
    metadata: Dict


class VectorStore(ABC):
    name: str = "base"

    @abstractmethod
    def upsert(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict],
    ) -> None: ...

    @abstractmethod
    def delete(self, ids: List[str]) -> None: ...

    @abstractmethod
    def count(self) -> int: ...

    @abstractmethod
    def query(self, embedding: List[float], top_k: int = 4) -> List[VectorHit]: ...

    def clear(self) -> None:  # pragma: no cover - default no-op
        pass


class InMemoryVectorStore(VectorStore):
    """Pure-python cosine-similarity store (tests / ChromaDB fallback)."""

    name = "memory"

    def __init__(self) -> None:
        self._rows: Dict[str, Dict] = {}

    def upsert(self, ids, embeddings, documents, metadatas) -> None:
        for id_, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
            self._rows[id_] = {"embedding": emb, "document": doc, "metadata": meta}

    def delete(self, ids: List[str]) -> None:
        for id_ in ids:
            self._rows.pop(id_, None)

    def count(self) -> int:
        return len(self._rows)

    def clear(self) -> None:
        self._rows.clear()

    def query(self, embedding: List[float], top_k: int = 4) -> List[VectorHit]:
        scored: List[VectorHit] = []
        for id_, row in self._rows.items():
            score = _cosine(embedding, row["embedding"])
            scored.append(VectorHit(id=id_, score=score, metadata=dict(row["metadata"])))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:top_k]


def _cosine(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class ChromaVectorStore(VectorStore):
    """ChromaDB-backed persistent vector store."""

    name = "chroma"

    def __init__(self, settings: Settings):
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self._client = chromadb.PersistentClient(
            path=settings.chroma_persist_dir,
            settings=ChromaSettings(
                anonymized_telemetry=False,
                allow_reset=True,
            ),
        )
        self._collection = self._client.get_or_create_collection(
            name=settings.chroma_collection,
            metadata={"hnsw:space": "cosine"},
        )

    def upsert(self, ids, embeddings, documents, metadatas) -> None:
        # Chroma requires primitive metadata values.
        clean_meta = [{k: _scalar(v) for k, v in m.items()} for m in metadatas]
        self._collection.upsert(
            ids=ids, embeddings=embeddings, documents=documents, metadatas=clean_meta
        )

    def delete(self, ids: List[str]) -> None:
        if ids:
            self._collection.delete(ids=ids)

    def count(self) -> int:
        return int(self._collection.count())

    def clear(self) -> None:
        self._client.delete_collection(self._collection.name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection.name, metadata={"hnsw:space": "cosine"}
        )

    def query(self, embedding: List[float], top_k: int = 4) -> List[VectorHit]:
        if self.count() == 0:
            return []
        res = self._collection.query(
            query_embeddings=[embedding],
            n_results=min(top_k, max(self.count(), 1)),
            include=["documents", "metadatas", "distances"],
        )
        hits: List[VectorHit] = []
        ids = res.get("ids") or [[]]
        docs = res.get("documents") or [[]]
        metas = res.get("metadatas") or [[]]
        dists = res.get("distances") or [[]]
        for id_, doc, meta, dist in zip(ids[0], docs[0], metas[0], dists[0]):
            hits.append(
                VectorHit(
                    id=id_,
                    score=1.0 - float(dist),  # cosine distance -> similarity
                    metadata={**(meta or {}), "document": doc},
                )
            )
        return hits


def _scalar(v):
    if isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


_vector_store_singleton: Optional[VectorStore] = None


def get_vector_store(settings: Settings, reset: bool = False) -> VectorStore:
    """Factory with process-level singleton (tests pass reset=True / custom)."""
    global _vector_store_singleton
    if _vector_store_singleton is not None and not reset:
        return _vector_store_singleton

    mode = settings.vector_store
    store: Optional[VectorStore] = None
    if mode in ("auto", "chroma"):
        try:
            store = ChromaVectorStore(settings)
        except Exception as exc:  # pragma: no cover - env dependent
            if mode == "chroma":
                raise RuntimeError(f"Could not initialise ChromaDB: {exc}") from exc
            logger.warning("ChromaDB unavailable (%s); using in-memory vector store", exc)
    if store is None:
        store = InMemoryVectorStore()
    _vector_store_singleton = store
    return store


def set_vector_store(store: Optional[VectorStore]) -> None:
    """Inject a vector store (tests)."""
    global _vector_store_singleton
    _vector_store_singleton = store
