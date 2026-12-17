"""Book Appointment page — pick doctor, date and a real open slot."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import (  # noqa: E402
    api,
    api_error,
    banner,
    fmt_dt,
    is_logged_in,
    warn_box,
)

st.title("📅 Book Appointment")
banner(
    "Slots are read live from the database — a slot can be held by only "
    "<b>one patient</b>, enforced at the database level."
)

if not is_logged_in():
    st.warning("Please **log in or register** in the sidebar to book an appointment.")
    st.stop()

# --------------------------------------------------------------------------- #
# 1. Department & doctor
# --------------------------------------------------------------------------- #
status, departments = api("GET", "/departments")
if status != 200:
    st.error(api_error(departments, "Could not load departments"))
    st.stop()

dept_options = {d["name"]: d["id"] for d in departments}
dept_name = st.selectbox("Department", list(dept_options.keys()))

status, doctors = api("GET", "/doctors", params={"department": dept_name})
if status != 200:
    st.error(api_error(doctors, "Could not load doctors"))
    st.stop()
if not doctors:
    st.info("No active doctors in this department.")
    st.stop()

doctor = st.selectbox(
    "Doctor",
    doctors,
    format_func=lambda d: f"{d['name']} — {d['specialization']} (₹{d['consultation_fee']:.0f})",
)

# --------------------------------------------------------------------------- #
# 2. Date & slots
# --------------------------------------------------------------------------- #
min_day = date.today() + timedelta(days=1)
chosen_day = st.date_input("Date", value=min_day, min_value=date.today(), max_value=date.today() + timedelta(days=60))

status, slots = api(
    "GET",
    f"/doctors/{doctor['id']}/slots",
    params={"date": chosen_day.isoformat(), "include_booked": False},
)
if status != 200:
    st.error(api_error(slots, "Could not load slots"))
    st.stop()

open_slots = [s for s in slots if s["status"] == "open" and not s["is_booked"]]
if not open_slots:
    st.info("No open slots for this doctor on that date — try another day.")
else:
    slot_labels = {
        s["id"]: fmt_dt(s["start_time"]) for s in open_slots
    }
    st.caption(f"{len(open_slots)} open slot(s) on {chosen_day.isoformat()} (times in UTC)")
    selected_slot = st.radio(
        "Available slots",
        list(slot_labels.keys()),
        format_func=lambda i: slot_labels[i],
        horizontal=False,
    )

    # ------------------------------------------------------------------ #
    # 3. Details & submit
    # ------------------------------------------------------------------ #
    with st.form("booking_form"):
        reason = st.text_input("Reason for visit (optional)", max_chars=200)
        notes = st.text_area("Notes for the doctor (optional)", max_chars=800)
        submitted = st.form_submit_button("Confirm booking", type="primary")

    if submitted:
        status, data = api(
            "POST",
            "/appointments",
            json_body={
                "slot_id": selected_slot,
                "reason": reason or None,
                "patient_notes": notes or None,
            },
        )
        if status == 201:
            st.session_state.pop("prefill_doctor_id", None)
            st.success("✅ Appointment confirmed!")
            c1, c2, c3 = st.columns(3)
            c1.metric("Booking ID", data["booking_id"])
            c2.metric("Status", data["status"])
            c3.metric("When", fmt_dt(data["start_time"]))
            st.write(
                f"**Doctor:** {data['doctor_name']} · **Department:** {data['department_name']}"
            )
            st.caption("Save your booking ID — you'll need it to reschedule or cancel.")
        else:
            st.error(api_error(data, "Booking failed"))

warn_box(
    "Fees, doctors and slots are synthetic sample data. This demo does not "
    "connect to any real hospital scheduling system."
)
