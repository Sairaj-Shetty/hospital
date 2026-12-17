"""My Appointments page — view, reschedule, cancel."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import api, api_error, fmt_dt, is_logged_in, status_badge, warn_box  # noqa: E402

st.title("📋 My Appointments")

if not is_logged_in():
    st.warning("Please **log in** in the sidebar to see your appointments.")
    st.stop()


def load_appointments(status_filter: str | None = None):
    params = {"status": status_filter} if status_filter else {}
    return api("GET", "/appointments/me", params=params)


status_filter = st.radio(
    "Filter",
    ["All", "confirmed", "pending", "cancelled", "completed"],
    horizontal=True,
)
status, data = load_appointments(None if status_filter == "All" else status_filter)
if status != 200:
    st.error(api_error(data, "Could not load appointments"))
    st.stop()

items = data.get("items", [])
if not items:
    st.info("You have no appointments yet. Head to **Book Appointment** to get started.")
    st.stop()

df = pd.DataFrame(
    [
        {
            "Booking ID": a["booking_id"],
            "When (UTC)": fmt_dt(a["start_time"]),
            "Doctor": a["doctor_name"],
            "Department": a["department_name"],
            "Status": a["status"],
            "Reschedules": a["reschedule_count"],
            "Reason": a["reason"] or "",
        }
        for a in sorted(items, key=lambda x: x["start_time"], reverse=True)
    ]
)
st.dataframe(df, use_container_width=True, hide_index=True)

st.subheader("Manage")
active = [a for a in items if a["status"] in ("confirmed", "pending")]
if not active:
    st.caption("No active appointments to manage.")
else:
    for appt in active:
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(
                f"**`{appt['booking_id']}`** · {fmt_dt(appt['start_time'])} · "
                f"{appt['doctor_name']} ({appt['department_name']})  \n"
                f"status: {status_badge(appt['status'])}",
                unsafe_allow_html=True,
            )
            c2.markdown(
                f"<div style='text-align:right'>{appt['duration_minutes'] or 30} min</div>",
                unsafe_allow_html=True,
            )

            tab_cancel, tab_reschedule = st.tabs(["Cancel", "Reschedule"])
            with tab_cancel:
                st.caption("This frees the slot for other patients immediately.")
                if st.button("Cancel appointment", key=f"cancel_{appt['booking_id']}"):
                    status, resp = api("POST", f"/appointments/{appt['booking_id']}/cancel")
                    if status == 200:
                        st.success("Cancelled.")
                        st.rerun()
                    else:
                        st.error(api_error(resp, "Cancellation failed"))

            with tab_reschedule:
                new_day = st.date_input(
                    "New date",
                    value=date.today() + timedelta(days=1),
                    min_value=date.today(),
                    key=f"rdate_{appt['booking_id']}",
                )
                status, slots = api(
                    "GET",
                    f"/doctors/{appt['doctor_id']}/slots",
                    params={"date": new_day.isoformat(), "include_booked": False},
                )
                if status != 200:
                    st.error(api_error(slots, "Could not load slots"))
                else:
                    free = [
                        s
                        for s in slots
                        if s["status"] == "open"
                        and not s["is_booked"]
                        and s["id"] != appt["slot_id"]
                    ]
                    if not free:
                        st.caption("No other open slots for this doctor on that date.")
                    else:
                        choice = st.selectbox(
                            "New slot",
                            free,
                            key=f"rslot_{appt['booking_id']}",
                            format_func=lambda s: fmt_dt(s["start_time"]),
                        )
                        if st.button(
                            "Confirm reschedule", key=f"rbtn_{appt['booking_id']}", type="primary"
                        ):
                            status, resp = api(
                                "POST",
                                f"/appointments/{appt['booking_id']}/reschedule",
                                json_body={"slot_id": choice["id"]},
                            )
                            if status == 200:
                                st.success(f"Rescheduled to {fmt_dt(resp['start_time'])}")
                                st.rerun()
                            else:
                                st.error(api_error(resp, "Reschedule failed"))

warn_box("All times are shown in UTC. Sample demo data — no real hospital is involved.")
