"""Home page: overview, system status and safety notice."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import backend_health, banner, warn_box  # noqa: E402

st.title("🏥 Hospital AI Assistant")
banner(
    "Conversational appointment platform — ask the assistant to find doctors, "
    "check availability, book, reschedule or cancel appointments, and answer "
    "hospital policy questions from an approved knowledge base."
)

health = backend_health()
if health.get("status") == "ok":
    st.success(
        f"Backend online · environment `{health.get('environment')}` · "
        f"LLM provider `{health.get('llm_provider')}` · "
        f"vector store `{health.get('vector_store')}`"
    )
elif health.get("status") == "degraded":
    st.warning("Backend reachable but degraded — check the database.")
else:
    st.error(
        "Backend is not reachable. Start it with `uvicorn backend.app.main:app --reload` "
        "and make sure BACKEND_URL points at it."
    )

col1, col2 = st.columns(2)

with col1:
    st.subheader("What you can do")
    st.markdown(
        """
- **AI Assistant** — natural-language help: departments, availability, bookings
- **Doctors & Departments** — browse consultants and specialities
- **Book Appointment** — pick a real open slot from the database
- **My Appointments** — view, reschedule and cancel your bookings
- **Admin Dashboard** — operational stats (admin login required)
"""
    )

with col2:
    st.subheader("How it works")
    st.markdown(
        """
1. The assistant recognises your intent and **calls backend tools**
2. Tools run real service logic against **PostgreSQL/SQLite** — no invented data
3. Hospital policy answers come from a **ChromaDB retrieval index**
4. Bookings get a **unique ID** and are protected against double booking
"""
    )

st.subheader("Quick start")
st.code(
    """# demo patient login (sidebar)
email:    demo@patient.example
password: ChangeMe_Demo123!

# admin login (sidebar)
email:    admin@hospital.example
password: ChangeMe_Admin123!""",
    language="text",
)

warn_box(
    "⚠️ <b>Safety:</b> This assistant provides general hospital information only — "
    "never diagnoses, prescriptions or emergency advice. For medical concerns or "
    "emergencies, contact a qualified healthcare professional or your local "
    "emergency number. All doctors, fees and slots shown are synthetic sample "
    "data for a portfolio project."
)

st.caption("Project: Hospital AI Assistant · FastAPI · Streamlit · ChromaDB · PostgreSQL")
