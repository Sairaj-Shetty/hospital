"""LLM providers.

* `OpenAICompatibleProvider` — talks to any OpenAI-compatible chat-completions
  API (OpenAI, Groq, OpenRouter, Ollama, ...) over HTTP with function calling.
* `OfflineRuleProvider` — deterministic, free, offline intent parser that
  drives the SAME tool registry, so the whole appointment workflow works
  without any API key (used in tests and as an automatic fallback).

Both return a uniform `LLMResult`.
"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from backend.app.ai.prompts import (
    MEDICAL_DISCLAIMER,
    offline_greeting,
    offline_help,
)
from backend.app.config import Settings
from backend.app.exceptions import LLMUnavailableError

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Uniform result types
# --------------------------------------------------------------------------- #
@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class LLMResult:
    content: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)


class LLMProvider(ABC):
    name: str = "base"

    @abstractmethod
    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> LLMResult:
        """Run one completion step given chat messages and tool schemas."""


# --------------------------------------------------------------------------- #
# OpenAI-compatible provider
# --------------------------------------------------------------------------- #
class OpenAICompatibleProvider(LLMProvider):
    name = "openai"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.base_url = settings.llm_base_url.rstrip("/")

    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> LLMResult:
        payload: Dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": self.settings.llm_temperature,
            "max_tokens": self.settings.llm_max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions", json=payload, headers=headers
                )
                if resp.status_code >= 400:
                    body = resp.text[:500]
                    raise LLMUnavailableError(
                        f"LLM API returned HTTP {resp.status_code}: {body}",
                        code="llm_http_error",
                    )
                data = resp.json()
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"LLM API request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise LLMUnavailableError("LLM API returned invalid JSON") from exc

        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailableError("Unexpected LLM API response shape") from exc

        tool_calls: List[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
            args_raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw)
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(
                ToolCall(
                    id=raw.get("id") or f"call_{len(tool_calls)}",
                    name=fn.get("name") or "",
                    arguments=args,
                )
            )
        return LLMResult(content=message.get("content"), tool_calls=tool_calls)


# --------------------------------------------------------------------------- #
# Offline rule-based provider (no API key, no cost, deterministic)
# --------------------------------------------------------------------------- #
_BOOKING_RE = re.compile(r"\bHA-[A-Z0-9]{6}\b")
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", re.IGNORECASE)
_DOCTOR_RE = re.compile(
    r"\bdr\.?\s+([A-Za-z][A-Za-z .'\-]{1,60}?)(?=\s*(?:,|\?|on|at|for|to|in|is|was)\b|[.,?]|\s*$)",
    re.IGNORECASE,
)

_DEPARTMENT_KEYWORDS = [
    "cardiology",
    "orthopedics",
    "orthopaedics",
    "pediatrics",
    "paediatrics",
    "dermatology",
    "ent",
    "otolaryngology",
    "gynecology",
    "gynaecology",
    "general medicine",
    "internal medicine",
    "neurology",
    "ophthalmology",
    "urology",
    "nephrology",
    "gastroenterology",
    "psychiatry",
    "oncology",
    "pulmonology",
]

_MEDICAL_RE = re.compile(
    r"\b(symptom|diagnos|prescri|medicine|medication|drug|fever|pain|headache|"
    r"cough|sick|ill|treatment|therapy|cancer|diabetes|blood pressure|infection|"
    r"rash|hurt|dizzy|vomit|nausea|swollen|bleeding|cholesterol|thyroid|allergy|"
    r"allergies|breathing|shortness of breath|disease|virus|bacterial)\b",
    re.IGNORECASE,
)


def _detect_intent(text: str) -> str:
    t = text.lower()
    if re.search(r"\bcancel\b", t):
        return "cancel"
    if re.search(r"\breschedul|\bpostpon|\bmove (my|the) appointment|change (my|the) (appointment|date|time)|different (day|time|slot)\b", t):
        return "reschedule"
    if re.search(
        r"\b(show|list|view|check|see|display|give me|fetch)\b[^.?!]{0,60}\bappointments?\b"
        r"|\bmy (upcoming|next|future|previous|past) appointments?\b"
        r"|\bappointment history\b|\bmy bookings\b|\bupcoming visits\b",
        t,
    ):
        return "my_appointments"
    if re.search(r"\bbook\b|schedule an appointment|make (me )?an appointment|appointment with|need (an|a) (appointment|doctor)\b|see a doctor\b", t):
        return "book"
    if re.search(r"\bavailable|availability|free (slot|time|doctor)|openings?|when can i|slots? (today|tomorrow|this week)\b", t):
        return "availability"
    if re.search(r"\b(departments?|specialit\w*|services offered|specialities)\b", t):
        return "list_departments"
    if re.search(
        r"\b(document|bring|visiting|visitor|visiting hours|facility|facilities|policy|policies|"
        r"parking|insurance|payment|payments|pay |fee|fees|cost|price|contact|address|location|"
        r"opd|timing|opening hours|how do i|where is|directions|wifi|pharmacy|lab|blood test)\b",
        t,
    ):
        return "hospital_info"
    if _MEDICAL_RE.search(t):
        return "medical"
    if re.match(r"^\s*(hi|hello|hey|yo|good (morning|afternoon|evening))\b", t):
        return "greeting"
    if re.search(r"\bhelp\b|what can you do|who are you|your capabilities\b", t):
        return "help"
    return "fallback"


def _extract_date(text: str) -> Optional[str]:
    m = _DATE_RE.search(text)
    if m:
        return m.group(1)
    t = text.lower()
    today = datetime.now(timezone.utc).date()
    if re.search(r"\btoday\b", t):
        return today.isoformat()
    if re.search(r"\btomorrow\b", t):
        return (today + timedelta(days=1)).isoformat()
    # "on 20 December" / "on december 20"
    m = re.search(r"\b(?:on\s+)?(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*", t)
    if m:
        day = int(m.group(1))
        month = [
            "jan", "feb", "mar", "apr", "may", "jun",
            "jul", "aug", "sep", "oct", "nov", "dec",
        ].index(m.group(2)[:3]) + 1
        year = today.year
        try:
            candidate = datetime(year, month, day).date()
        except ValueError:
            return None
        if candidate < today:
            year += 1
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None
    return None


def _extract_time(text: str) -> Optional[str]:
    m = _TIME_RE.search(text)
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if ampm == "pm" and hour != 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


def _extract_booking_id(text: str) -> Optional[str]:
    m = _BOOKING_RE.search(text.upper())
    return m.group(0) if m else None


def _extract_doctor(text: str) -> Optional[str]:
    m = _DOCTOR_RE.search(text)
    if m:
        name = m.group(1).strip(" .-")
        if name.lower() not in {"the", "a", "an", "my", "your"}:
            return name
    return None


def _extract_department(text: str) -> Optional[str]:
    t = text.lower()
    for kw in _DEPARTMENT_KEYWORDS:
        if kw in t:
            return kw
    m = re.search(r"\b(?:in|at)\s+(?:the\s+)?([a-z]+(?:\s+[a-z]+)?)\s+department", t)
    if m:
        return m.group(1)
    return None


def _load_tool_results(messages: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Return {tool_name: parsed_json} for tool messages of the current turn."""
    out: Dict[str, Dict[str, Any]] = {}
    for msg in messages:
        if msg.get("role") == "tool":
            try:
                out[msg.get("name", "")] = json.loads(msg.get("content") or "{}")
            except json.JSONDecodeError:
                out[msg.get("name", "")] = {}
    return out


class OfflineRuleProvider(LLMProvider):
    """Deterministic intent → tool-call planner (no network, no API key)."""

    name = "offline"

    # ------------------------------------------------------------------ #
    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> LLMResult:
        user_msg = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        intent = _detect_intent(user_msg)
        results = _load_tool_results(messages)
        handler = getattr(self, f"_intent_{intent}", self._intent_fallback)
        return handler(user_msg, results)

    # ------------------------------------------------------------------ #
    def _tc(self, name: str, arguments: Dict[str, Any]) -> LLMResult:
        return LLMResult(
            content=None,
            tool_calls=[ToolCall(id=f"offline_{name}", name=name, arguments=arguments)],
        )

    def _intent_greeting(self, user_msg, results):
        return LLMResult(content=offline_greeting())

    def _intent_help(self, user_msg, results):
        return LLMResult(content=offline_help())

    def _intent_medical(self, user_msg, results):
        return LLMResult(content=MEDICAL_DISCLAIMER)

    def _intent_my_appointments(self, user_msg, results):
        if "list_appointments" not in results:
            return self._tc("list_appointments", {})
        return LLMResult(content=_fmt_list_appointments(results["list_appointments"]))

    def _intent_availability(self, user_msg, results):
        if "check_availability" not in results:
            args: Dict[str, Any] = {}
            dept = _extract_department(user_msg)
            if dept:
                args["department"] = dept
            doc = _extract_doctor(user_msg)
            if doc:
                args["doctor_name"] = doc
            date = _extract_date(user_msg)
            if date:
                args["date"] = date
            return self._tc("check_availability", args)
        return LLMResult(content=_fmt_availability(results["check_availability"]))

    def _intent_cancel(self, user_msg, results):
        booking_id = _extract_booking_id(user_msg)
        if "cancel_appointment" not in results:
            if booking_id:
                return self._tc("cancel_appointment", {"booking_id": booking_id})
            return LLMResult(
                content="I can cancel that for you — please share your booking ID "
                "(it looks like HA-XXXXXX). You can find it under **My Appointments**."
            )
        return LLMResult(content=_fmt_cancel(results["cancel_appointment"]))

    def _intent_reschedule(self, user_msg, results):
        booking_id = _extract_booking_id(user_msg)
        date = _extract_date(user_msg)
        time = _extract_time(user_msg)
        if "reschedule_appointment" not in results:
            if booking_id and date and time:
                return self._tc(
                    "reschedule_appointment",
                    {"booking_id": booking_id, "date": date, "time": time},
                )
            missing = []
            if not booking_id:
                missing.append("your booking ID (HA-XXXXXX)")
            if not date:
                missing.append("the new date (YYYY-MM-DD)")
            if not time:
                missing.append("the new time (HH:MM)")
            return LLMResult(
                content="To reschedule I need " + ", ".join(missing) + ". "
                "For example: \"Reschedule HA-4KD9P2 to 2026-12-20 at 11:30\"."
            )
        return LLMResult(content=_fmt_reschedule(results["reschedule_appointment"]))

    def _intent_book(self, user_msg, results):
        date = _extract_date(user_msg)
        time = _extract_time(user_msg)
        doctor = _extract_doctor(user_msg)
        department = _extract_department(user_msg)

        if "book_appointment" in results:
            return LLMResult(content=_fmt_book(results["book_appointment"]))

        if "search_doctors" in results:
            # Second step: we asked the catalog for matching doctors.
            docs = results["search_doctors"].get("doctors", [])
            if results["search_doctors"].get("ok") is False:
                return LLMResult(
                    content="Sorry, I couldn't look up doctors: "
                    + results["search_doctors"].get("error", {}).get("message", "unknown error")
                )
            if len(docs) == 1 and date and time:
                return self._tc(
                    "book_appointment",
                    {
                        "doctor_id": docs[0]["id"],
                        "date": date,
                        "time": time,
                        "reason": _extract_reason(user_msg),
                    },
                )
            return LLMResult(content=_fmt_doctor_choices(docs, date, time))

        # First step: identify the doctor.
        args: Dict[str, Any] = {}
        if doctor:
            args["name"] = doctor
        elif department:
            args["department"] = department
        return self._tc("search_doctors", args)

    def _intent_list_departments(self, user_msg, results):
        if "list_departments" not in results:
            return self._tc("list_departments", {})
        return LLMResult(content=_fmt_departments(results["list_departments"]))

    def _intent_hospital_info(self, user_msg, results):
        if "search_hospital_info" not in results:
            return self._tc("search_hospital_info", {"query": user_msg})
        return LLMResult(content=_fmt_knowledge(results["search_hospital_info"]))

    def _intent_fallback(self, user_msg, results):
        if "search_hospital_info" not in results and _looks_like_knowledge_query(user_msg):
            return self._tc("search_hospital_info", {"query": user_msg})
        if "search_hospital_info" in results:
            fmt = _fmt_knowledge(results["search_hospital_info"])
            if fmt:
                return LLMResult(content=fmt)
        return LLMResult(content=offline_help())


def _looks_like_knowledge_query(text: str) -> bool:
    return bool(
        re.search(
            r"\b(hours|open|closed|address|contact|phone|email|facilit|"
            r"policy|document|bring|insurance|payment|parking|visit|wifi|"
            r"pharmacy|lab|depart|doctor|specialis|specializ|opd)\w*",
            text.lower(),
        )
    )


def _extract_reason(text: str) -> Optional[str]:
    m = re.search(r"\b(?:for|because|due to)\s+([^.?!]{3,120})", text, re.IGNORECASE)
    return m.group(1).strip() if m else None


# --------------------------------------------------------------------------- #
# Offline answer formatters (only render data produced by real tool calls)
# --------------------------------------------------------------------------- #
def _ok(payload: Dict[str, Any]) -> bool:
    return payload.get("ok") is True


def _err(payload: Dict[str, Any]) -> str:
    err = payload.get("error") or {}
    return err.get("message") or payload.get("message") or "unexpected error"


def _fmt_book(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"Sorry, I couldn't book that appointment: {_err(payload)}"
    appt = payload.get("appointment", {})
    return (
        f"✅ Appointment booked!\n\n"
        f"- **Booking ID:** {appt.get('booking_id')}\n"
        f"- **Doctor:** {appt.get('doctor_name')} ({appt.get('department')})\n"
        f"- **When:** {appt.get('start_time_display')}\n"
        f"- **Status:** {appt.get('status')}\n\n"
        f"Please save your booking ID — you'll need it to reschedule or cancel. "
        f"You can also see this under **My Appointments**."
    )


def _fmt_doctor_choices(docs: List[Dict[str, Any]], date: Optional[str], time: Optional[str]) -> str:
    if not docs:
        return (
            "I couldn't find a matching doctor. Try asking for a department "
            "(e.g. \"doctors in cardiology\") or check the **Doctors & Departments** page."
        )
    lines = ["Here's who matches your request (sample profiles):"]
    for d in docs[:8]:
        lines.append(
            f"- **{d.get('name')}** — {d.get('specialization') or d.get('department_name') or ''} "
            f"(ID {d.get('id')})"
        )
    if date and time:
        lines.append(
            f"\nTell me which one to book for **{date} at {time}** and I'll take care of it."
        )
    else:
        lines.append(
            "\nWhich one would you like? Share a preferred **date (YYYY-MM-DD)** and "
            "**time (HH:MM)** and I'll book it."
        )
    return "\n".join(lines)


def _fmt_availability(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"I couldn't check availability: {_err(payload)}"
    results = payload.get("results", [])
    if not results:
        return (
            "I couldn't find any doctor matching that. Try naming a department "
            "(cardiology, pediatrics, ...) or a doctor's name."
        )
    lines = [f"Availability for **{payload.get('date')}**:"]
    for r in results:
        name = str(r.get("doctor_name") or "")
        label = name if name.lower().startswith("dr") else f"Dr. {name}"
        count = r.get("available_count", 0)
        if count:
            times = ", ".join(r.get("available_times", [])[:6])
            more = "" if count <= 6 else f" (+{count - 6} more)"
            lines.append(
                f"- **{label}** ({r.get('department')}): "
                f"{count} open slot(s) — {times}{more}"
            )
        else:
            lines.append(
                f"- **{label}** ({r.get('department')}): no open slots that day"
            )
    lines.append("\nSay e.g. \"book with Dr. X on that date at 10:00\" to proceed.")
    return "\n".join(lines)


def _fmt_departments(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"I couldn't list departments: {_err(payload)}"
    depts = payload.get("departments", [])
    if not depts:
        return "No departments are configured in the system."
    lines = ["We currently have these departments:"]
    for d in depts:
        desc = d.get("description") or ""
        lines.append(f"- **{d.get('name')}** — {desc}" if desc else f"- **{d.get('name')}**")
    lines.append("\nAsk about any of them, or say \"which doctors are available in …\".")
    return "\n".join(lines)


def _fmt_list_appointments(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        if payload.get("error", {}).get("code") == "auth_required":
            return (
                "Please **log in** (sidebar) to see your appointments, then ask me again."
            )
        return f"I couldn't fetch your appointments: {_err(payload)}"
    items = payload.get("appointments", [])
    if not items:
        return (
            "You have no appointments yet. Want me to book one? "
            "Tell me a department or doctor and a preferred date/time."
        )
    lines = [f"You have **{len(items)}** appointment(s):"]
    for a in items:
        icon = {"confirmed": "🟢", "pending": "🟡", "cancelled": "🔴"}.get(a.get("status"), "⚪")
        lines.append(
            f"- {icon} `{a.get('booking_id')}` — {a.get('start_time_display')} with "
            f"{a.get('doctor_name')} — **{a.get('status')}**"
        )
    lines.append("\nI can reschedule or cancel any of these — just give me the booking ID.")
    return "\n".join(lines)


def _fmt_reschedule(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"I couldn't reschedule: {_err(payload)}"
    appt = payload.get("appointment", {})
    return (
        f"🔁 Rescheduled!\n\n- **Booking ID:** {appt.get('booking_id')}\n"
        f"- **New time:** {appt.get('start_time_display')} with {appt.get('doctor_name')}\n"
        f"- **Status:** {appt.get('status')}"
    )


def _fmt_cancel(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"I couldn't cancel: {_err(payload)}"
    appt = payload.get("appointment", {})
    return (
        f"❌ Appointment `{appt.get('booking_id')}` "
        f"({appt.get('start_time_display')}) has been cancelled. "
        f"The slot is now free for other patients."
    )


def _fmt_knowledge(payload: Dict[str, Any]) -> str:
    if not _ok(payload):
        return f"I couldn't search the knowledge base: {_err(payload)}"
    hits = payload.get("hits", [])
    if not hits:
        return (
            "I couldn't find an approved article on that topic. "
            "Please check the **Doctors & Departments** page or contact the front desk."
        )
    top = hits[0]
    body = top.get("content", "").strip()
    excerpt = body if len(body) <= 900 else body[:900].rsplit(" ", 1)[0] + " …"
    lines = [f"**{top.get('title')}** ({top.get('category')})", "", excerpt]
    if len(hits) > 1:
        others = ", ".join(h.get("title") for h in hits[1:3])
        lines.append(f"\nRelated: {others}")
    lines.append("\n*Source: hospital knowledge base (sample/demo content).*")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Provider factory
# --------------------------------------------------------------------------- #
def get_llm_provider(settings: Settings) -> LLMProvider:
    mode = settings.llm_provider
    if mode == "offline":
        return OfflineRuleProvider()
    if mode == "openai":
        if not settings.llm_api_key.strip():
            raise LLMUnavailableError(
                "LLM_PROVIDER=openai but LLM_API_KEY is not set", code="llm_not_configured"
            )
        return OpenAICompatibleProvider(settings)
    # auto
    if settings.llm_api_key.strip():
        return OpenAICompatibleProvider(settings)
    return OfflineRuleProvider()
