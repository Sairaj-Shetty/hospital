"""Doctors & Departments page."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import api, api_error, banner, warn_box  # noqa: E402

st.title("🩺 Doctors & Departments")
banner("Browse departments and consultants. All profiles are <b>synthetic sample data</b>.")

status, departments = api("GET", "/departments")
if status != 200:
    st.error(api_error(departments, "Could not load departments"))
    st.stop()

dept_names = ["All departments"] + [d["name"] for d in departments]
selected = st.selectbox("Department", dept_names)

params = {}
if selected != "All departments":
    params["department"] = selected

status, doctors = api("GET", "/doctors", params=params)
if status != 200:
    st.error(api_error(doctors, "Could not load doctors"))
    st.stop()

if not doctors:
    st.info("No doctors found for this filter.")
    st.stop()

df = pd.DataFrame(
    [
        {
            "ID": d["id"],
            "Doctor": d["name"],
            "Specialization": d["specialization"],
            "Department": d["department_name"],
            "Qualifications": d["qualifications"],
            "Experience (yrs)": d["experience_years"],
            "Fee (sample, INR)": d["consultation_fee"],
        }
        for d in doctors
    ]
)
st.dataframe(df, use_container_width=True, hide_index=True)

st.subheader("Profile")
doctor_id = st.selectbox(
    "Select a doctor",
    df["ID"].tolist(),
    format_func=lambda i: df.loc[df["ID"] == i, "Doctor"].iloc[0],
)
detail = next((d for d in doctors if d["id"] == doctor_id), None)
if detail:
    c1, c2, c3 = st.columns(3)
    c1.metric("Experience", f"{detail['experience_years']} yrs")
    c2.metric("Consultation fee", f"₹{detail['consultation_fee']:.0f}")
    c3.metric("Data source", detail["data_source"].replace("_", " "))
    st.write(detail["bio"])
    if st.button("📅 Check availability / book", key="goto_book"):
        st.session_state["prefill_doctor_id"] = detail["id"]
        st.switch_page("pages/book.py")

st.subheader("Departments")
for d in departments:
    with st.expander(f"{d['name']}"):
        st.write(d["description"] or "No description available.")

warn_box("Fees and profiles are sample figures for a demo — not real providers or prices.")
