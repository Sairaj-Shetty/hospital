"""API error handling, rate limiting and health-check tests."""

from __future__ import annotations

import pytest

from backend.app.core.rate_limit import SlidingWindowRateLimiter
from backend.app.exceptions import RateLimitError


def test_health_endpoint_shape(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("ok", "degraded")
    assert body["database"]["connected"] is True
    assert body["llm_provider"] == "offline"
    assert "time" in body


def test_root_endpoint_points_to_docs(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["docs"] == "/docs"


def test_unknown_route_returns_error_envelope(client):
    resp = client.get("/api/v1/definitely-not-a-route")
    assert resp.status_code == 404
    body = resp.json()
    assert body["error"]["code"] == "not_found"


def test_validation_error_envelope(client):
    resp = client.post("/api/v1/auth/login", json={"email": "x"})
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]["errors"]


def test_method_not_allowed(client):
    resp = client.delete("/api/v1/departments")
    assert resp.status_code == 405
    assert resp.json()["error"]["code"] == "method_not_allowed"


def test_openapi_docs_available(client):
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    paths = resp.json()["paths"]
    assert "/api/v1/appointments" in paths
    assert "/api/v1/chat/messages" in paths
    assert "/api/v1/auth/login" in paths


def test_request_id_header_present(client):
    resp = client.get("/api/v1/health")
    assert "x-request-id" in resp.headers


# --------------------------------------------------------------------------- #
# Rate limiter
# --------------------------------------------------------------------------- #
def test_rate_limiter_allows_up_to_limit():
    limiter = SlidingWindowRateLimiter(limit=3, window_seconds=60)
    for _ in range(3):
        limiter.check("1.2.3.4", route="test")
    with pytest.raises(RateLimitError) as exc:
        limiter.check("1.2.3.4", route="test")
    assert exc.value.status_code == 429
    assert exc.value.details["retry_after"] >= 1


def test_rate_limiter_isolates_keys_and_routes():
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    limiter.check("user-a", route="chat")
    limiter.check("user-b", route="chat")  # different key, fine
    limiter.check("user-a", route="auth")  # different route, fine
    with pytest.raises(RateLimitError):
        limiter.check("user-a", route="chat")


def test_auth_endpoint_rate_limit(client, monkeypatch):
    from backend.app.api.deps import reset_rate_limiters
    from backend.app.config import get_settings

    settings = get_settings()
    original = settings.rate_limit_auth_per_minute
    settings.rate_limit_auth_per_minute = 2
    reset_rate_limiters()
    try:
        payload = {"email": "rate@test.example", "password": "Passw0rd123"}
        assert client.post("/api/v1/auth/login", json=payload).status_code == 401
        assert client.post("/api/v1/auth/login", json=payload).status_code == 401
        resp = client.post("/api/v1/auth/login", json=payload)
        assert resp.status_code == 429
        assert resp.json()["error"]["code"] == "rate_limited"
    finally:
        settings.rate_limit_auth_per_minute = original
        reset_rate_limiters()


def test_chat_rate_limit(client, monkeypatch):
    from backend.app.api.deps import reset_rate_limiters
    from backend.app.config import get_settings

    settings = get_settings()
    original = settings.rate_limit_chat_per_minute
    settings.rate_limit_chat_per_minute = 2
    reset_rate_limiters()
    try:
        payload = {"message": "hello there"}
        assert client.post("/api/v1/chat/messages", json=payload).status_code == 200
        assert client.post("/api/v1/chat/messages", json=payload).status_code == 200
        resp = client.post("/api/v1/chat/messages", json=payload)
        assert resp.status_code == 429
    finally:
        settings.rate_limit_chat_per_minute = original
        reset_rate_limiters()
