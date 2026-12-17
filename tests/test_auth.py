"""Authentication & authorization tests."""

from __future__ import annotations

import uuid

from tests.conftest import auth_header, register_user


def test_register_returns_token_and_user(client):
    payload = register_user(client)
    assert payload["token_type"] == "bearer"
    assert payload["expires_in"] > 0
    assert payload["user"]["role"] == "patient"
    assert payload["user"]["email"].endswith("@test.example")


def test_register_duplicate_email_conflicts(client):
    email = f"dup_{uuid.uuid4().hex[:8]}@test.example"
    register_user(client, email=email)
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Passw0rd123", "full_name": "Again"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "email_taken"


def test_register_weak_password_rejected(client):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": "weak@test.example", "password": "short", "full_name": "Weak"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_register_invalid_email_rejected(client):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "Passw0rd123", "full_name": "X Y"},
    )
    assert resp.status_code == 422


def test_login_success_and_me(client):
    register_user(client, email="loginme@test.example", password="Passw0rd123")
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "loginme@test.example", "password": "Passw0rd123"},
    )
    assert resp.status_code == 200
    headers = auth_header(resp.json())
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "loginme@test.example"


def test_login_wrong_password_401(client):
    register_user(client, email="badpw@test.example", password="Passw0rd123")
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "badpw@test.example", "password": "WrongPass1"},
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"


def test_me_requires_token(client):
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "missing_token"


def test_me_rejects_garbage_token(client):
    resp = client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not.a.jwt"}
    )
    assert resp.status_code == 401


def test_me_rejects_malformed_header(client):
    resp = client.get("/api/v1/auth/me", headers={"Authorization": "Token abc"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_token_header"


def test_inactive_user_cannot_login(client, data):
    from backend.app.db.session import SessionLocal
    from backend.app.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == "patient@test.example").one()
        user.is_active = False
        db.commit()
    finally:
        db.close()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "patient@test.example", "password": "Patient12345"},
    )
    assert resp.status_code == 401
