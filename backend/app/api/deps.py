"""Shared FastAPI dependencies: auth, admin, rate limiting, retriever."""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from backend.app.ai.retriever import KnowledgeRetriever
from backend.app.config import Settings, get_settings
from backend.app.core.rate_limit import SlidingWindowRateLimiter
from backend.app.db.session import get_db
from backend.app.exceptions import AuthenticationError, AuthorizationError
from backend.app.models import User
from backend.app.services.auth_service import AuthService

# ---------------------------------------------------------------------------
# Rate limiters (process-local; swap for Redis in multi-node production)
# ---------------------------------------------------------------------------
_auth_limiter: Optional[SlidingWindowRateLimiter] = None
_chat_limiter: Optional[SlidingWindowRateLimiter] = None


def get_auth_limiter(settings: Settings) -> SlidingWindowRateLimiter:
    global _auth_limiter
    if _auth_limiter is None or _auth_limiter.limit != settings.rate_limit_auth_per_minute:
        _auth_limiter = SlidingWindowRateLimiter(settings.rate_limit_auth_per_minute)
    return _auth_limiter


def get_chat_limiter(settings: Settings) -> SlidingWindowRateLimiter:
    global _chat_limiter
    if _chat_limiter is None or _chat_limiter.limit != settings.rate_limit_chat_per_minute:
        _chat_limiter = SlidingWindowRateLimiter(settings.rate_limit_chat_per_minute)
    return _chat_limiter


def reset_rate_limiters() -> None:
    global _auth_limiter, _chat_limiter
    _auth_limiter = None
    _chat_limiter = None


def client_key(request: Request) -> str:
    """Best-effort caller identity for rate limiting."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


# ---------------------------------------------------------------------------
# Settings / DB / retriever
# ---------------------------------------------------------------------------
def settings_dep() -> Settings:
    return get_settings()


def get_retriever(settings: Settings = Depends(settings_dep)) -> KnowledgeRetriever:
    from backend.app.ai.embeddings import get_embedding_provider
    from backend.app.ai.vector_store import get_vector_store

    return KnowledgeRetriever(
        settings=settings,
        embedder=get_embedding_provider(settings),
        store=get_vector_store(settings),
    )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def _extract_token(authorization: Optional[str]) -> str:
    if not authorization:
        raise AuthenticationError("Missing Authorization header", code="missing_token")
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthenticationError(
            "Authorization header must be 'Bearer <token>'", code="invalid_token_header"
        )
    return parts[1]


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    settings: Settings = Depends(settings_dep),
    db: Session = Depends(get_db),
) -> User:
    token = _extract_token(authorization)
    return AuthService(db, settings).get_current_user(token)


def get_current_user_optional(
    authorization: Optional[str] = Header(default=None),
    settings: Settings = Depends(settings_dep),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not authorization:
        return None
    try:
        token = _extract_token(authorization)
        return AuthService(db, settings).get_current_user(token)
    except AuthenticationError:
        return None


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise AuthorizationError("Admin privileges required", code="admin_required")
    return user
