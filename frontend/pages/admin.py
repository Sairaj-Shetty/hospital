"""Admin Dashboard — operational stats and appointment oversight."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import api, api_error, banner, current_user, fmt_dt, is_logged_in, warn_box  # noqa: E402

st.title("⚙️ Admin Dashboard")

if not is_logged_in():
    st.warning("Please **log in** in the sidebar (admin account required).")
    st.stop()
if (current_user() or {}).get("role") != "admin":
    st.error("Your account does not have admin privileges.")
    st.stop()

banner("Operational overview for the demo hospital. <b>Admins only.</b>")

status, stats = api("GET", "/admin/stats")
if status != 200:
    st.error(api_error(stats, "Could not load stats"))
    st.stop()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Patients & admins", stats["users"])
c2.metric("Doctors", stats["doctors"])
c3.metric("Departments", stats["departments"])
c4.metric("Open slots", stats["open_slots"])

c5, c6, c7 = st.columns(3)
c5.metric("Appointments (total)", stats["appointments_total"])
c6.metric("Today", stats["appointments_today"])
c7.metric("Upcoming", stats["upcoming_appointments"])

st.subheader("Status breakdown")
by_status = stats["appointments_by_status"]
st.bar_chart(pd.Series(by_status, name="appointments"))

# --------------------------------------------------------------------------- #
# Appointment oversight
# --------------------------------------------------------------------------- #
st.subheader("All appointments")
status_filter = st.selectbox(
    "Status", ["(all)", "confirmed", "pending", "cancelled", "completed", "no_show"]
)
params = {} if status_filter == "(all)" else {"status": status_filter}
status, data = api("GET", "/admin/appointments", params=params)
if status != 200:
    st.error(api_error(data, "Could not load appointments"))
else:
    rows = data.get("items", [])
    if not rows:
        st.info("No appointments match this filter.")
    else:
        df = pd.DataFrame(
            [
                {
                    "Booking ID": a["booking_id"],
                    "Patient": a["patient_name"],
                    "Doctor": a["doctor_name"],
                    "Department": a["department_name"],
                    "When (UTC)": fmt_dt(a["start_time"]),
                    "Status": a["status"],
                    "Reason": a["reason"] or "",
                }
                for a in rows
            ]
        )
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.caption(f"{len(rows)} appointment(s)")

# --------------------------------------------------------------------------- #
# Slot management
# --------------------------------------------------------------------------- #
st.subheader("Create slots (bulk)")
status, departments = api("GET", "/departments")
dept_names = [d["name"] for d in departments] if status == 200 else []
if dept_names:
    dept = st.selectbox("Department", dept_names, key="admin_dept")
    status, doctors = api("GET", "/doctors", params={"department": dept})
    if status == 200 and doctors:
        doctor = st.selectbox(
            "Doctor",
            doctors,
            format_func=lambda d: f"{d['name']} — {d['specialization']}",
            key="admin_doc",
        )
        col1, col2 = st.columns(2)
        with col1:
            start = st.date_input("Start date", value=date.today() + timedelta(days=1))
        with col2:
            end = st.date_input("End date", value=start + timedelta(days=7))
        times = st.text_input(
            "Times (comma separated, HH:MM)",
            value="09:00, 09:30, 10:00, 10:30, 11:00, 11:30",
        )
        if st.button("Create slots", type="primary"):
            time_list = [t.strip() for t in times.split(",") if t.strip()]
            status, resp = api(
                "POST",
                f"/doctors/{doctor['id']}/slots/batch",
                json_body={
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "times": time_list,
                },
            )
            if status == 201:
                st.success(f"Created {resp['created']} slot(s).")
            else:
                st.error(api_error(resp, "Slot creation failed"))

warn_box("All data in this dashboard is synthetic demo data.")
