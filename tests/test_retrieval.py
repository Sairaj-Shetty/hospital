"""Knowledge retrieval tests (semantic search + ChromaDB integration)."""

from __future__ import annotations

import pytest

from backend.app.ai.embeddings import HashingEmbedder
from backend.app.ai.retriever import KnowledgeRetriever
from backend.app.ai.vector_store import ChromaVectorStore, InMemoryVectorStore, set_vector_store
from backend.app.config import get_settings
from backend.app.db.session import SessionLocal


def make_retriever() -> KnowledgeRetriever:
    settings = get_settings()
    return KnowledgeRetriever(
        settings=settings,
        embedder=HashingEmbedder(dim=settings.embedding_dim),
        store=InMemoryVectorStore(),
    )


# --------------------------------------------------------------------------- #
# Unit-level retrieval
# --------------------------------------------------------------------------- #
def test_hashing_embedder_is_deterministic_and_normalised():
    embedder = HashingEmbedder(dim=64)
    a = embedder.embed(["cardiology heart appointment"])[0]
    b = embedder.embed(["cardiology heart appointment"])[0]
    assert a == b
    assert len(a) == 64
    norm = sum(x * x for x in a) ** 0.5
    assert abs(norm - 1.0) < 1e-6


def test_retriever_indexes_and_finds_relevant_document(data):
    retriever = make_retriever()
    db = SessionLocal()
    try:
        indexed = retriever.reindex(db)
        assert indexed == 15

        hits = retriever.search(db, "what documents should I bring to my appointment")
        assert hits, "expected at least one hit"
        assert hits[0].title == "Documents to Bring to Your Appointment"
        assert hits[0].source_type == "sample_content"
        assert hits[0].score > 0
    finally:
        db.close()


def test_retriever_finds_visiting_hours(data):
    retriever = make_retriever()
    db = SessionLocal()
    try:
        hits = retriever.search(db, "visiting hours and hospital facilities parking wifi")
        assert hits
        titles = [h.title for h in hits]
        assert any("Visiting Hours" in t for t in titles)
    finally:
        db.close()


def test_retriever_handles_empty_query(data):
    retriever = make_retriever()
    db = SessionLocal()
    try:
        assert retriever.search(db, "") == []
        assert retriever.search(db, "   ") == []
    finally:
        db.close()


def test_retriever_nonsense_query_returns_no_crash(data):
    retriever = make_retriever()
    db = SessionLocal()
    try:
        hits = retriever.search(db, "zzzqqqxyzzy nonexistentterm")
        assert isinstance(hits, list)  # may be empty, must not crash
        for h in hits:
            assert h.title  # keyword fallback only returns real docs
    finally:
        db.close()


def test_reindex_is_idempotent(data):
    retriever = make_retriever()
    db = SessionLocal()
    try:
        retriever.reindex(db)
        first_count = retriever.store.count()
        retriever.ensure_indexed(db)  # should be a no-op (counts match)
        assert retriever.store.count() == first_count
        retriever.reindex(db)
        assert retriever.store.count() == first_count
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# API-level retrieval
# --------------------------------------------------------------------------- #
def test_knowledge_search_endpoint(client, data):
    resp = client.get(
        "/api/v1/knowledge/search",
        params={"q": "cancellation and rescheduling policy"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["query"] == "cancellation and rescheduling policy"
    assert len(body["hits"]) > 0
    top = body["hits"][0]
    assert "Cancellation" in top["title"] or "Policy" in top["title"]
    assert "content" in top and "category" in top


def test_knowledge_search_requires_min_length(client, data):
    resp = client.get("/api/v1/knowledge/search", params={"q": "a"})
    assert resp.status_code == 422


def test_knowledge_documents_endpoint_lists_metadata(client, data):
    resp = client.get("/api/v1/knowledge/documents")
    assert resp.status_code == 200
    docs = resp.json()
    assert len(docs) == 15
    for d in docs:
        assert d["slug"] and d["title"]
        assert d["source_type"] in ("sample_content", "public_reference")


# --------------------------------------------------------------------------- #
# ChromaDB integration (real persistence, still offline)
# --------------------------------------------------------------------------- #
@pytest.mark.integration
def test_chroma_vector_store_roundtrip(tmp_path):
    settings = get_settings()
    settings.chroma_persist_dir = str(tmp_path / "chroma")
    store = ChromaVectorStore(settings)
    assert store.count() == 0

    embedder = HashingEmbedder(dim=32)
    docs = ["hand hygiene guidance", "appointment booking policy", "cardiology department"]
    ids = [f"doc-{i}" for i in range(3)]
    metas = [{"doc_id": i, "title": d} for i, d in enumerate(docs)]
    store.upsert(ids, embedder.embed(docs), docs, metas)
    assert store.count() == 3

    hits = store.query(embedder.embed(["booking appointment policy"])[0], top_k=2)
    assert hits
    assert hits[0].id in ids
    assert hits[0].metadata["doc_id"] in (0, 1, 2)

    store.delete([hits[0].id])
    assert store.count() == 2

    store.clear()
    assert store.count() == 0


@pytest.mark.integration
def test_chroma_retriever_end_to_end(tmp_path, data):
    settings = get_settings()
    settings.chroma_persist_dir = str(tmp_path / "chroma2")
    store = ChromaVectorStore(settings)
    set_vector_store(store)

    retriever = KnowledgeRetriever(
        settings=settings,
        embedder=HashingEmbedder(dim=settings.embedding_dim),
        store=store,
    )
    db = SessionLocal()
    try:
        hits = retriever.search(db, "insurance payment methods fees")
        assert hits
        assert any("Payment" in h.title or "Billing" in h.title for h in hits)
    finally:
        db.close()
