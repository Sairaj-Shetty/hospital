"""Database seeding: departments, sample doctors, slots, knowledge, accounts.

Run from the repository root:

    python -m backend.app.db.seed

All clinical content below is clearly-labelled SYNTHETIC SAMPLE DATA for a
demo/portfolio project — no real doctors, hospitals or patients are depicted.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import Settings, get_settings
from backend.app.db.base import Base
from backend.app.db.session import SessionLocal, engine, utcnow
from backend.app.models import AppointmentSlot, Department, Doctor, KnowledgeDocument
from backend.app.models.mixins import SlotStatus

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE_FILE = REPO_ROOT / "data" / "knowledge" / "documents.json"

# --------------------------------------------------------------------------- #
# Sample data (SYNTHETIC — fictional doctors and figures)
# --------------------------------------------------------------------------- #
DEPARTMENTS: List[Dict[str, str]] = [
    {"name": "General Medicine", "description": "First point of contact for everyday illnesses, check-ups and referrals to specialities."},
    {"name": "Cardiology", "description": "Heart-related consultations, ECG/echo evaluation and preventive cardiology."},
    {"name": "Orthopedics", "description": "Bones, joints, spine and sports injuries including fracture follow-up."},
    {"name": "Pediatrics", "description": "Care for infants, children and adolescents including growth reviews."},
    {"name": "Dermatology", "description": "Skin, hair and nail conditions including allergy-related rashes."},
    {"name": "ENT", "description": "Ear, nose and throat consultations including hearing and sinus problems."},
    {"name": "Gynecology", "description": "Women's health consultations and routine preventive care."},
    {"name": "Ophthalmology", "description": "Eye examinations, vision correction and routine eye care."},
]

# (department, name, specialization, qualifications, experience_years, fee_inr)
DOCTORS = [
    ("General Medicine", "Dr. Aarav Mehta", "General Physician", "MBBS, MD (General Medicine)", 12, 600.0),
    ("General Medicine", "Dr. Sneha Rao", "General Physician", "MBBS, DNB (General Medicine)", 8, 550.0),
    ("Cardiology", "Dr. Vikram Iyer", "Cardiologist", "MBBS, MD, DM (Cardiology)", 15, 1200.0),
    ("Cardiology", "Dr. Priya Sharma", "Interventional Cardiologist", "MBBS, MD, DM (Cardiology)", 11, 1350.0),
    ("Orthopedics", "Dr. Rohan Desai", "Orthopedic Surgeon", "MBBS, MS (Orthopedics)", 10, 900.0),
    ("Orthopedics", "Dr. Kavita Nair", "Sports Orthopedics", "MBBS, MS (Orthopedics), Fellow (Sports Med)", 9, 950.0),
    ("Pediatrics", "Dr. Ananya Joshi", "Pediatrician", "MBBS, DCH, DNB (Pediatrics)", 13, 700.0),
    ("Pediatrics", "Dr. Karan Malhotra", "Neonatology", "MBBS, MD (Pediatrics), Fellow (Neonatology)", 14, 850.0),
    ("Dermatology", "Dr. Meera Krishnan", "Dermatologist", "MBBS, MD (Dermatology)", 9, 800.0),
    ("ENT", "Dr. Arjun Pillai", "ENT Specialist", "MBBS, MS (ENT)", 10, 750.0),
    ("Gynecology", "Dr. Divya Menon", "Gynecologist", "MBBS, MS (Obstetrics & Gynecology)", 12, 950.0),
    ("Ophthalmology", "Dr. Nisha Verma", "Ophthalmologist", "MBBS, MS (Ophthalmology)", 8, 700.0),
]

# Slot generation: 09:00-12:30 and 17:00-19:30 UTC, every 30 minutes
SLOT_TIMES_AM = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30"]
SLOT_TIMES_PM = ["17:00", "17:30", "18:00", "18:30", "19:00", "19:30"]
SLOT_DAYS_AHEAD = 14


# --------------------------------------------------------------------------- #
def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def seed_departments(db: Session) -> Dict[str, Department]:
    existing = {d.name: d for d in db.execute(select(Department)).scalars()}
    created = 0
    for spec in DEPARTMENTS:
        if spec["name"] in existing:
            continue
        slug = spec["name"].lower().replace(" ", "-")
        db.add(Department(name=spec["name"], slug=slug, description=spec["description"]))
        created += 1
    db.flush()
    departments = {d.name: d for d in db.execute(select(Department)).scalars()}
    logger.info("Departments: %d total (%d new)", len(departments), created)
    return departments


def seed_doctors(db: Session, departments: Dict[str, Department]) -> List[Doctor]:
    existing = {
        (d.name) for d in db.execute(select(Doctor.name)).scalars()
    }
    created = 0
    for dept_name, name, spec, quals, exp, fee in DOCTORS:
        if name in existing:
            continue
        db.add(
            Doctor(
                department_id=departments[dept_name].id,
                name=name,
                specialization=spec,
                qualifications=quals,
                bio=f"{name} practices {spec.lower()} at the demo hospital. "
                f"Sample profile generated for a portfolio project "
                f"({quals}, {exp} years of experience).",
                experience_years=exp,
                consultation_fee=fee,
                is_active=True,
                data_source="sample_synthetic",
            )
        )
        created += 1
    db.flush()
    doctors = list(db.execute(select(Doctor)).scalars())
    logger.info("Doctors: %d total (%d new)", len(doctors), created)
    return doctors


def seed_slots(db: Session, doctors: List[Doctor]) -> int:
    now = utcnow()
    today = now.date()
    existing = {
        (slot.doctor_id, slot.start_time)
        for slot in db.execute(
            select(AppointmentSlot.doctor_id, AppointmentSlot.start_time)
        ).all()
    }
    created = 0
    for doctor in doctors:
        for offset in range(SLOT_DAYS_AHEAD):
            day = today + timedelta(days=offset)
            for hhmm in SLOT_TIMES_AM + SLOT_TIMES_PM:
                start = datetime.combine(day, _parse_hhmm(hhmm))
                if start <= now or (doctor.id, start) in existing:
                    continue
                db.add(
                    AppointmentSlot(
                        doctor_id=doctor.id,
                        start_time=start,
                        duration_minutes=30,
                        status=SlotStatus.OPEN,
                    )
                )
                created += 1
        db.flush()
    logger.info("Slots created: %d (next %d days)", created, SLOT_DAYS_AHEAD)
    return created


def seed_knowledge(db: Session) -> int:
    if not KNOWLEDGE_FILE.exists():
        logger.warning("Knowledge file not found: %s", KNOWLEDGE_FILE)
        return 0
    payload = json.loads(KNOWLEDGE_FILE.read_text(encoding="utf-8"))
    docs = payload.get("documents", [])
    existing = {slug for slug in db.execute(select(KnowledgeDocument.slug)).scalars()}
    created = 0
    for spec in docs:
        if spec["slug"] in existing:
            continue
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
        created += 1
    db.flush()
    logger.info("Knowledge documents: %d new (file: %s)", created, KNOWLEDGE_FILE.name)
    return created


def seed_accounts(db: Session, settings: Settings) -> Dict[str, Optional[str]]:
    from backend.app.services.auth_service import AuthService

    service = AuthService(db, settings)
    admin = service.ensure_admin(settings.admin_email, settings.admin_password)
    demo_created = None
    if settings.seed_demo_user and service.users.get_by_email(settings.demo_email) is None:
        from backend.app.core.security import hash_password
        from backend.app.models import User as UserModel

        db.add(
            UserModel(
                email=settings.demo_email.lower(),
                full_name="Demo Patient (Test Data)",
                password_hash=hash_password(settings.demo_password),
                role="patient",
                is_active=True,
                is_synthetic_test_data=True,
            )
        )
        demo_created = settings.demo_email
    db.flush()
    logger.info(
        "Accounts: admin %s, demo user %s",
        "created" if admin else "already exists",
        demo_created or ("enabled" if settings.seed_demo_user else "disabled"),
    )
    return {"admin_created": bool(admin), "demo_created": demo_created}


def index_knowledge(settings: Settings) -> int:
    """(Re)build the vector index from the knowledge_documents table."""
    from backend.app.ai.embeddings import get_embedding_provider
    from backend.app.ai.retriever import KnowledgeRetriever
    from backend.app.ai.vector_store import get_vector_store

    retriever = KnowledgeRetriever(
        settings=settings,
        embedder=get_embedding_provider(settings),
        store=get_vector_store(settings),
    )
    db = SessionLocal()
    try:
        count = retriever.reindex(db)
    finally:
        db.close()
    return count


def seed_all(settings: Optional[Settings] = None, create_tables: bool = True) -> Dict[str, object]:
    settings = settings or get_settings()
    if create_tables:
        Base.metadata.create_all(engine)

    db = SessionLocal()
    summary: Dict[str, object] = {}
    try:
        departments = seed_departments(db)
        doctors = seed_doctors(db, departments)
        summary["slots_created"] = seed_slots(db, doctors)
        summary["knowledge_created"] = seed_knowledge(db)
        summary.update(seed_accounts(db, settings))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    summary["indexed_documents"] = index_knowledge(settings)
    logger.info("Seed complete: %s", summary)
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the Hospital AI Assistant database")
    parser.add_argument("--reindex-only", action="store_true", help="Only rebuild the vector index")
    parser.add_argument("--no-tables", action="store_true", help="Skip create_all (use migrations)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    settings = get_settings()

    if args.reindex_only:
        count = index_knowledge(settings)
        print(f"Indexed {count} knowledge documents")
        return 0

    summary = seed_all(settings, create_tables=not args.no_tables)
    print("Seed summary:")
    for key, value in summary.items():
        print(f"  - {key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
