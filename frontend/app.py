"""Hospital AI Assistant — Streamlit entry point.

Run from the repository root:

    streamlit run frontend/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

# Make `common` importable regardless of how streamlit resolves paths.
FRONTEND_DIR = Path(__file__).resolve().parent
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import inject_style, render_sidebar_auth  # noqa: E402

st.set_page_config(
    page_title="Hospital AI Assistant",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_style()

render_sidebar_auth()

st.sidebar.markdown("---")
st.sidebar.caption(
    "Demo system with synthetic sample data. "
    "Not a real hospital — no real patient records."
)

navigation = st.navigation(
    [
        st.Page(str(FRONTEND_DIR / "pages" / "home.py"), title="Home", icon="🏠", default=True),
        st.Page(str(FRONTEND_DIR / "pages" / "assistant.py"), title="AI Assistant", icon="💬"),
        st.Page(str(FRONTEND_DIR / "pages" / "doctors.py"), title="Doctors & Departments", icon="🩺"),
        st.Page(str(FRONTEND_DIR / "pages" / "book.py"), title="Book Appointment", icon="📅"),
        st.Page(str(FRONTEND_DIR / "pages" / "my_appointments.py"), title="My Appointments", icon="📋"),
        st.Page(str(FRONTEND_DIR / "pages" / "admin.py"), title="Admin Dashboard", icon="⚙️"),
    ]
)
navigation.run()
