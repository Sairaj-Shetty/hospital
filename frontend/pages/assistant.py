"""AI Assistant page — chat with tool-calling agent."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from common import api, api_error, banner, is_logged_in, warn_box  # noqa: E402

st.title("💬 AI Assistant")

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []  # list[dict(role, content, trace, provider)]

banner(
    "Ask about departments, availability, bookings and hospital policies. "
    "The assistant uses <b>real backend tools</b> — it cannot invent availability "
    "or confirmations."
)
if not is_logged_in():
    warn_box(
        "You are browsing as a <b>guest</b> — you can explore doctors and policies, "
        "but <b>booking requires login</b> (use the sidebar)."
    )

# --------------------------------------------------------------------------- #
# Sidebar: conversation history
# --------------------------------------------------------------------------- #
with st.sidebar.expander("🕘 Conversations", expanded=False):
    if is_logged_in():
        status, sessions = api("GET", "/chat/sessions")
        if status == 200 and sessions:
            for s in sessions[:15]:
                if st.button(s["title"], key=f"sess_{s['id']}", use_container_width=True):
                    st.session_state.chat_session_id = s["id"]
                    st.session_state.chat_history = []
                    status_m, messages = api("GET", f"/chat/sessions/{s['id']}/messages")
                    if status_m == 200:
                        st.session_state.chat_history = [
                            {
                                "role": m["role"],
                                "content": m["content"],
                                "trace": (m.get("tool_metadata") or {}).get("trace", []),
                                "provider": (m.get("tool_metadata") or {}).get("provider"),
                            }
                            for m in messages
                            if m["role"] in ("user", "assistant")
                        ]
                    st.rerun()
        else:
            st.caption("No saved conversations yet.")
    else:
        st.caption("Log in to keep a history of your conversations.")

    if st.button("🗑 Clear chat", use_container_width=True):
        st.session_state.chat_history = []
        st.session_state.pop("chat_session_id", None)
        st.rerun()

# --------------------------------------------------------------------------- #
# Render history
# --------------------------------------------------------------------------- #
for msg in st.session_state.chat_history:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        trace = msg.get("trace") or []
        if trace:
            with st.expander(f"🔧 {len(trace)} tool call(s)"):
                for t in trace:
                    icon = "✅" if t.get("ok") else "❌"
                    st.markdown(f"{icon} `{t.get('name')}` — {t.get('summary')}")

# --------------------------------------------------------------------------- #
# Input
# --------------------------------------------------------------------------- #
user_input = st.chat_input(
    "Ask about doctors, availability, bookings or hospital policies…"
)
if user_input:
    st.session_state.chat_history.append({"role": "user", "content": user_input, "trace": []})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.spinner("Thinking…"):
            status, data = api(
                "POST",
                "/chat/messages",
                json_body={
                    "message": user_input,
                    "session_id": st.session_state.get("chat_session_id"),
                },
            )
        if status == 200:
            st.session_state.chat_session_id = data["session_id"]
            st.markdown(data["reply"])
            trace = data.get("tool_trace") or []
            if trace:
                with st.expander(f"🔧 {len(trace)} tool call(s)"):
                    for t in trace:
                        icon = "✅" if t.get("ok") else "❌"
                        st.markdown(
                            f"{icon} `{t.get('name')}` — {t.get('summary')}"
                        )
            st.session_state.chat_history.append(
                {
                    "role": "assistant",
                    "content": data["reply"],
                    "trace": trace,
                    "provider": data.get("llm_provider"),
                }
            )
        else:
            error = api_error(data)
            st.error(error)
            st.session_state.chat_history.append(
                {"role": "assistant", "content": f"⚠️ {error}", "trace": []}
            )

warn_box(
    "🛈 The assistant answers from backend tools and an approved knowledge base. "
    "It does not provide medical diagnoses, prescriptions or emergency advice."
)
