"""Shared helpers for the Streamlit frontend: API client, auth, styling."""

from __future__ import annotations

import os
from typing import Any, Dict, Optional, Tuple

import httpx
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
API_BASE = f"{BACKEND_URL}/api/v1"
REQUEST_TIMEOUT = float(os.getenv("FRONTEND_TIMEOUT", "30"))

# --------------------------------------------------------------------------- #
# Styling — deliberately plain and professional
# --------------------------------------------------------------------------- #
CUSTOM_CSS = """
<style>
  .stApp { max-width: 1100px; margin: 0 auto; }
  div[data-testid="stMetric"] { border: 1px solid #e6e6e6; padding: 10px 14px; border-radius: 6px; }
  .ha-banner {
    background: #f5f7fa; border: 1px solid #e1e4e8; border-left: 4px solid #2c6e9e;
    padding: 12px 16px; border-radius: 4px; margin-bottom: 12px; font-size: 0.95rem;
  }
  .ha-warn {
    background: #fff8e6; border: 1px solid #f0e0b0; border-left: 4px solid #d9a406;
    padding: 10px 14px; border-radius: 4px; font-size: 0.9rem; margin-top: 8px;
  }
  .ha-status-confirmed { color: #1a7f37; font-weight: 600; }
  .ha-status-cancelled { color: #b42318; font-weight: 600; }
  .ha-status-pending   { color: #9a6700; font-weight: 600; }
  .ha-status-completed { color: #1f5fa8; font-weight: 600; }
  .ha-status-no_show   { color: #6c757d; font-weight: 600; }
</style>
"""


def inject_style() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def banner(html: str) -> None:
    st.markdown(f'<div class="ha-banner">{html}</div>', unsafe_allow_html=True)


def warn_box(html: str) -> None:
    st.markdown(f'<div class="ha-warn">{html}</div>', unsafe_allow_html=True)


def status_badge(status: str) -> str:
    return f'<span class="ha-status-{status}">{status.upper()}</span>'


# --------------------------------------------------------------------------- #
# API client (runs server-side inside the Streamlit process)
# --------------------------------------------------------------------------- #
def api(
    method: str,
    path: str,
    *,
    json_body: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    token: Optional[str] = None,
) -> Tuple[int, Any]:
    """Call the backend; returns (status_code, parsed_json)."""
    url = f"{API_BASE}{path}"
    headers = {}
    auth_token = token if token is not None else st.session_state.get("token")
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    try:
        with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
            resp = client.request(method, url, json=json_body, params=params, headers=headers)
    except httpx.HTTPError as exc:
        return 0, {"error": {"code": "backend_unreachable", "message": f"Backend not reachable at {BACKEND_URL}: {exc}"}}
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, {"error": {"code": "bad_response", "message": f"Non-JSON response (HTTP {resp.status_code})"}}


def api_error(data: Any, fallback: str = "Request failed") -> str:
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return data["error"].get("message", fallback)
    if isinstance(data, dict) and "detail" in data:
        return str(data["detail"])
    return fallback


# --------------------------------------------------------------------------- #
# Auth helpers
# --------------------------------------------------------------------------- #
def is_logged_in() -> bool:
    return bool(st.session_state.get("token"))


def current_user() -> Optional[Dict[str, Any]]:
    return st.session_state.get("user")


def logout() -> None:
    st.session_state.pop("token", None)
    st.session_state.pop("user", None)
    st.session_state.pop("chat_history", None)
    st.session_state.pop("chat_session_id", None)


def render_sidebar_auth() -> None:
    """Login / register widget in the sidebar."""
    st.sidebar.markdown("### Account")
    if is_logged_in():
        user = current_user() or {}
        role = user.get("role", "patient")
        st.sidebar.markdown(
            f"**{user.get('full_name', '')}**  \n"
            f"<small>{user.get('email', '')} · `{role}`</small>",
            unsafe_allow_html=True,
        )
        if st.sidebar.button("Log out", use_container_width=True):
            logout()
            st.rerun()
        if role == "admin":
            st.sidebar.caption("Use the Admin Dashboard page for operational tools.")
        return

    mode = st.sidebar.radio("I have an account", ["Log in", "Register"], horizontal=True)
    with st.sidebar.form("auth_form", clear_on_submit=False):
        email = st.text_input("Email", key="auth_email", autocomplete="email")
        password = st.text_input("Password", key="auth_password", type="password")
        full_name = ""
        if mode == "Register":
            full_name = st.text_input("Full name", key="auth_name")
        submitted = st.form_submit_button(mode, use_container_width=True)
        if submitted:
            if mode == "Log in":
                status, data = api("POST", "/auth/login", json_body={"email": email, "password": password})
            else:
                status, data = api(
                    "POST",
                    "/auth/register",
                    json_body={"email": email, "password": password, "full_name": full_name},
                )
            if status in (200, 201):
                st.session_state["token"] = data["access_token"]
                st.session_state["user"] = data["user"]
                st.session_state.pop("chat_history", None)
                st.session_state.pop("chat_session_id", None)
                st.success(f"Welcome, {data['user']['full_name']}!")
                st.rerun()
            else:
                st.error(api_error(data))
    st.sidebar.caption(
        "Demo patient: `demo@patient.example` / `ChangeMe_Demo123!`  \n"
        "Admin: `admin@hospital.example` / `ChangeMe_Admin123!`"
    )


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #
def fmt_dt(value: Optional[str]) -> str:
    """'2026-12-20T10:00:00' -> '2026-12-20 10:00 UTC'."""
    if not value:
        return "—"
    return value.replace("T", " ")[:16] + " UTC"


def backend_health() -> Dict[str, Any]:
    status, data = api("GET", "/health")
    return data if status == 200 else {"status": "unreachable", "error": data}
