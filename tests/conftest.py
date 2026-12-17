"""Pytest fixtures for the Hospital AI Assistant test-suite.

Design notes
------------
* Environment is forced to `testing` with the **offline** LLM provider and the
  **in-memory** vector store, so tests never call a paid API or touch disk
  indexes.
* Each test gets a freshly created SQLite schema (drop + create) for complete
  isolation while keeping a single session-scoped engine (fast).
* External LLM behaviour is either the deterministic offline provider or a
  mocked HTTP transport — no network access required.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import pytest

# --------------------------------------------------------------------------- #
# Environment — set BEFORE importing the application
# --------------------------------------------------------------------------- #
_TMP_DIR = tempfile.mkdtemp(prefix="hospital_tests_")
os.environ["ENVIRONMENT"] = "testing"
os.environ["LLM_PROVIDER"] = "offline"
os.environ["EMBEDDING_PROVIDER"] = "hashing"
os.environ["VECTOR_STORE"] = "memory"
os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests-only-0123456789"
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR) / 'test_hospital.db'}"
os.environ["CORS_ORIGINS"] = "http://localhost:8501"
os.environ["RATE_LIMIT_CHAT_PER_MINUTE"] = "1000"
os.environ["RATE_LIMIT_AUTH_PER_MINUTE"] = "1000"

from backend.app.config import clear_settings_cache, get_settings  # noqa: E402

clear_settings_cache()
settings = get_settings()

from backend.app.db import session as db_session  # noqa: E402

db_session.reset_engine(settings.database_url)

from backend.app.db.base import Base  # noqa: E402
from backend.app.db.session import SessionLocal, engine  # noqa: E402
from backend.app.models import (  # noqa: E402
    AppointmentSlot,
    Department,
    Doctor,
    KnowledgeDocument,
    User,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_FILE = REPO_ROOT / "data" / "knowledge" / "documents.json"


# --------------------------------------------------------------------------- #
# Test data builders
# --------------------------------------------------------------------------- #
@dataclass
class TestData:
    departments: Dict[str, Department] = field(default_factory=dict)
    doctors: Dict[str, Doctor] = field(default_factory=dict)
    slots: List[AppointmentSlot] = field(default_factory=list)
    admin: Optional[User] = None
    demo: Optional[User] = None


def _future_slots(doctor_id: int, base_day_offset: int = 3) -> List[AppointmentSlot]:
    now = datetime.utcnow()
    today = now.date()
    slots = []
    for offset in (base_day_offset, base_day_offset + 1, base_day_offset + 2):
        day = today + timedelta(days=offset)
        for hh, mm in [(10, 0), (10, 30), (11, 0), (11, 30), (17, 0), (17, 30)]:
            slots.append(
                AppointmentSlot(
                    doctor_id=doctor_id,
                    start_time=datetime(day.year, day.month, day.day, hh, mm),
                    duration_minutes=30,
                    status="open",
                )
            )
    return slots


def seed_test_data() -> TestData:
    """Small, deterministic dataset used by every test."""
    from backend.app.core.security import hash_password

    data = TestData()
    db = SessionLocal()
    try:
        for name, slug, desc in [
            ("General Medicine", "general-medicine", "First contact for everyday illnesses."),
            ("Cardiology", "cardiology", "Heart-related consultations."),
            ("Orthopedics", "orthopedics", "Bones and joints."),
        ]:
            dept = Department(name=name, slug=slug, description=desc)
            db.add(dept)
            data.departments[name] = dept
        db.flush()

        specs = [
            ("General Medicine", "Dr. Test Physician", "General Physician", 5, 500.0),
            ("Cardiology", "Dr. Test Cardiologist", "Cardiologist", 9, 1000.0),
            ("Cardiology", "Dr. Second Cardiologist", "Cardiologist", 7, 900.0),
            ("Orthopedics", "Dr. Test Ortho", "Orthopedic Surgeon", 6, 800.0),
        ]
        for dept_name, doc_name, spec, exp, fee in specs:
            doc = Doctor(
                department_id=data.departments[dept_name].id,
                name=doc_name,
                specialization=spec,
                qualifications="MBBS, MD",
                bio="Synthetic test doctor (TEST DATA).",
                experience_years=exp,
                consultation_fee=fee,
                is_active=True,
                data_source="test_fixture",
            )
            db.add(doc)
            data.doctors[doc_name] = doc
        db.flush()

        for doc in data.doctors.values():
            data.slots.extend(_future_slots(doc.id))
        db.add_all(data.slots)

        # Knowledge documents (real approved sample content)
        if KNOWLEDGE_FILE.exists():
            import json

            payload = json.loads(KNOWLEDGE_FILE.read_text(encoding="utf-8"))
            for spec in payload["documents"]:
                db.add(
                    KnowledgeDocument(
                        title=spec["title"],
                        slug=spec["slug"],
                        category=spec.get("category", "general"),
                        content=spec["content"],
                        source_type=spec.get("source_type", "sample_content"),
                        source_url=spec.get("source_url"),
                        tags=spec.get("tags"),
                        is_active=True,
                    )
                )

        data.admin = User(
            email="admin@test.example",
            full_name="Test Admin",
            password_hash=hash_password("Admin12345"),
            role="admin",
            is_active=True,
            is_synthetic_test_data=True,
        )
        data.demo = User(
            email="patient@test.example",
            full_name="Test Patient",
            password_hash=hash_password("Patient12345"),
            role="patient",
            is_active=True,
            is_synthetic_test_data=True,
        )
        db.add_all([data.admin, data.demo])
        db.commit()
    finally:
        db.close()
    return data


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session", autouse=True)
def _session_engine():
    yield engine


@pytest.fixture(autouse=True)
def fresh_db():
    """Drop & recreate the schema for every test, then reset singletons."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    from backend.app.ai.vector_store import InMemoryVectorStore, set_vector_store
    from backend.app.api.deps import reset_rate_limiters

    set_vector_store(InMemoryVectorStore())
    reset_rate_limiters()

    yield


@pytest.fixture(scope="session")
def app():
    from backend.app.main import create_app

    application = create_app()
    yield application


@pytest.fixture(autouse=True)
def data(fresh_db) -> TestData:
    """Seed a small deterministic dataset before every test."""
    return seed_test_data()


@pytest.fixture()
def client(app, data):
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def settings_fixture():
    return settings


# --------------------------------------------------------------------------- #
# Auth helpers
# --------------------------------------------------------------------------- #
_token_cache: Dict[str, str] = {}


def register_user(client, email: Optional[str] = None, password: str = "Passw0rd123") -> Dict:
    """Register a fresh patient and return its auth payload."""
    email = email or f"user_{uuid.uuid4().hex[:10]}@test.example"
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Test User"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def auth_header(payload: Dict) -> Dict[str, str]:
    return {"Authorization": f"Bearer {payload['access_token']}"}


@pytest.fixture()
def patient(client):
    return register_user(client)


@pytest.fixture()
def patient_headers(patient):
    return auth_header(patient)


@pytest.fixture()
def admin_headers(client):
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@test.example", "password": "Admin12345"},
    )
    assert resp.status_code == 200, resp.text
    return auth_header(resp.json())
