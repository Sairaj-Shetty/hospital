"""Health / readiness endpoint."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.config import Settings, get_settings
from backend.app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health", summary="Service health check")
def health(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    db_ok = True
    db_error = None
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - defensive
        db_ok = False
        db_error = str(exc)[:200]

    try:
        from backend.app.ai.vector_store import get_vector_store

        vector_store = get_vector_store(settings).name
    except Exception:  # pragma: no cover
        vector_store = "unavailable"

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.app_name,
        "environment": settings.environment,
        "time": datetime.now(timezone.utc).isoformat(),
        "database": {"connected": db_ok, "error": db_error},
        "llm_provider": "offline" if settings.uses_offline_llm else "openai",
        "vector_store": vector_store,
    }
