"""AI tool execution & agent tests (LLM is mocked / offline — no API calls)."""

from __future__ import annotations

from datetime import datetime, timedelta

import httpx
import pytest

from backend.app.ai.agent import HospitalAgent
from backend.app.ai.llm import (
    LLMProvider,
    OfflineRuleProvider,
    OpenAICompatibleProvider,
)
from backend.app.ai.tools import ToolContext, ToolRegistry
from backend.app.config import get_settings
from backend.app.db.session import SessionLocal
from backend.app.exceptions import LLMUnavailableError
from backend.app.models import Appointment


def make_ctx(user_id=None, user_role=None, retriever=None):
    settings = get_settings()
    if retriever is None:
        retriever = _retriever(settings)
    return ToolContext(
        session_factory=SessionLocal,
        settings=settings,
        retriever=retriever,
        user_id=user_id,
        user_role=user_role,
    )


def _retriever(settings):
    from backend.app.ai.embeddings import get_embedding_provider
    from backend.app.ai.retriever import KnowledgeRetriever
    from backend.app.ai.vector_store import get_vector_store

    return KnowledgeRetriever(
        settings=settings,
        embedder=get_embedding_provider(settings),
        store=get_vector_store(settings),
    )


def patient_id(client, patient_headers) -> int:
    me = client.get("/api/v1/auth/me", headers=patient_headers).json()
    return me["id"]


# --------------------------------------------------------------------------- #
# ToolRegistry basics
# --------------------------------------------------------------------------- #
def test_registry_exposes_all_expected_tools():
    registry = ToolRegistry()
    assert set(registry.names) == {
        "list_departments",
        "search_doctors",
        "check_availability",
        "book_appointment",
        "list_appointments",
        "reschedule_appointment",
        "cancel_appointment",
        "search_hospital_info",
    }
    # OpenAI function-calling schema shape
    for tool in registry.openai_tools():
        assert tool["type"] == "function"
        assert "name" in tool["function"]
        assert tool["function"]["parameters"]["type"] == "object"


def test_unknown_tool_returns_error_json():
    registry = ToolRegistry()
    result = registry.execute("make_coffee", {}, make_ctx())
    assert result["ok"] is False
    assert result["error"]["code"] == "unknown_tool"


def test_list_departments_tool():
    registry = ToolRegistry()
    result = registry.execute("list_departments", {}, make_ctx())
    assert result["ok"] is True
    assert len(result["departments"]) == 3


def test_search_doctors_by_department_tool():
    registry = ToolRegistry()
    result = registry.execute("search_doctors", {"department": "cardiology"}, make_ctx())
    assert result["ok"] is True
    assert len(result["doctors"]) == 2
    assert all(d["data_source"] for d in result["doctors"])


def test_check_availability_tool():
    registry = ToolRegistry()
    day = (datetime.utcnow() + timedelta(days=3)).date().isoformat()
    result = registry.execute(
        "check_availability", {"department": "cardiology", "date": day}, make_ctx()
    )
    assert result["ok"] is True
    assert result["date"] == day
    assert len(result["results"]) == 2
    assert all(r["available_count"] == 6 for r in result["results"])


# --------------------------------------------------------------------------- #
# Booking tools
# --------------------------------------------------------------------------- #
def test_book_tool_requires_login():
    registry = ToolRegistry()
    result = registry.execute(
        "book_appointment", {"doctor_id": 1, "date": "2030-01-01", "time": "10:00"}, make_ctx()
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "auth_required"


def test_book_then_list_then_cancel_via_tools(client, data, patient_headers):
    uid = patient_id(client, patient_headers)
    registry = ToolRegistry()
    ctx = make_ctx(user_id=uid, user_role="patient")

    slot = next(s for s in data.slots if s.start_time > datetime.utcnow())
    book = registry.execute(
        "book_appointment",
        {
            "doctor_id": slot.doctor_id,
            "date": slot.start_time.date().isoformat(),
            "time": slot.start_time.strftime("%H:%M"),
            "reason": "tool test",
        },
        ctx,
    )
    assert book["ok"] is True, book
    booking_id = book["appointment"]["booking_id"]
    assert booking_id.startswith("HA-")

    # double book -> tool error, not a fake success
    again = registry.execute(
        "book_appointment",
        {
            "doctor_id": slot.doctor_id,
            "date": slot.start_time.date().isoformat(),
            "time": slot.start_time.strftime("%H:%M"),
        },
        ctx,
    )
    assert again["ok"] is False
    assert again["error"]["code"] in ("slot_taken", "user_time_conflict")

    listing = registry.execute("list_appointments", {}, ctx)
    assert listing["ok"] is True
    assert listing["total"] == 1

    cancelled = registry.execute("cancel_appointment", {"booking_id": booking_id}, ctx)
    assert cancelled["ok"] is True
    assert cancelled["appointment"]["status"] == "cancelled"

    listing2 = registry.execute("list_appointments", {"status": "cancelled"}, ctx)
    assert listing2["total"] == 1


def test_cancel_tool_cannot_touch_other_users_booking(client, data, patient_headers):
    from tests.conftest import register_user

    uid = patient_id(client, patient_headers)
    registry = ToolRegistry()
    slot = next(s for s in data.slots if s.start_time > datetime.utcnow())
    book = registry.execute(
        "book_appointment",
        {
            "doctor_id": slot.doctor_id,
            "date": slot.start_time.date().isoformat(),
            "time": slot.start_time.strftime("%H:%M"),
        },
        make_ctx(user_id=uid),
    )
    booking_id = book["appointment"]["booking_id"]

    other = register_user(client)
    other_id = other["user"]["id"]
    result = registry.execute(
        "cancel_appointment", {"booking_id": booking_id}, make_ctx(user_id=other_id)
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "appointment_not_found"


def test_reschedule_tool(client, data, patient_headers):
    uid = patient_id(client, patient_headers)
    registry = ToolRegistry()
    ctx = make_ctx(user_id=uid)

    slots = [s for s in data.slots if s.start_time > datetime.utcnow()]
    slot_a, slot_b = slots[0], slots[1]
    book = registry.execute(
        "book_appointment",
        {"doctor_id": slot_a.doctor_id, "date": slot_a.start_time.date().isoformat(),
         "time": slot_a.start_time.strftime("%H:%M")},
        ctx,
    )
    assert book["ok"]
    booking_id = book["appointment"]["booking_id"]

    res = registry.execute(
        "reschedule_appointment",
        {
            "booking_id": booking_id,
            "date": slot_b.start_time.date().isoformat(),
            "time": slot_b.start_time.strftime("%H:%M"),
        },
        ctx,
    )
    assert res["ok"] is True, res
    assert res["appointment"]["reschedule_count"] == 1


def test_search_hospital_info_tool():
    registry = ToolRegistry()
    result = registry.execute(
        "search_hospital_info", {"query": "what documents should I bring"}, make_ctx()
    )
    assert result["ok"] is True
    assert len(result["hits"]) > 0
    assert result["hits"][0]["title"]


# --------------------------------------------------------------------------- #
# Offline agent end-to-end (natural language -> real booking)
# --------------------------------------------------------------------------- #
def test_agent_books_appointment_from_natural_language(client, data, patient_headers):
    uid = patient_id(client, patient_headers)
    settings = get_settings()
    agent = HospitalAgent(settings, ToolRegistry(), provider=OfflineRuleProvider())

    card_slots = [
        s for s in data.slots
        if s.doctor_id == data.doctors["Dr. Test Cardiologist"].id
        and s.start_time > datetime.utcnow()
    ]
    slot = card_slots[0]
    message = (
        f"book with Dr. Test Cardiologist on {slot.start_time.date().isoformat()} "
        f"at {slot.start_time.strftime('%H:%M')}"
    )

    result = agent.run(message, [], make_ctx(user_id=uid, user_role="patient"))
    assert "Booking ID" in result.content
    assert any(t.name == "book_appointment" and t.ok for t in result.tool_trace)

    # the booking must REALLY exist in the database
    db = SessionLocal()
    try:
        bookings = db.query(Appointment).filter(Appointment.user_id == uid).all()
        assert len(bookings) == 1
        assert bookings[0].booking_id in result.content
    finally:
        db.close()


def test_agent_without_login_asks_to_log_in(data):
    settings = get_settings()
    agent = HospitalAgent(settings, ToolRegistry(), provider=OfflineRuleProvider())
    slot = next(s for s in data.slots if s.start_time > datetime.utcnow())
    message = (
        f"book with Dr. Test Physician on {slot.start_time.date().isoformat()} "
        f"at {slot.start_time.strftime('%H:%M')}"
    )
    result = agent.run(message, [], make_ctx(user_id=None))
    # The tool must fail with auth_required and the reply must ask to log in —
    # never claim a booking was made.
    assert any(t.name == "book_appointment" and not t.ok for t in result.tool_trace)
    assert "log in" in result.content.lower()
    assert "booked" not in result.content.lower()


def test_agent_never_diagnoses_medical_questions():
    settings = get_settings()
    agent = HospitalAgent(settings, ToolRegistry(), provider=OfflineRuleProvider())
    result = agent.run(
        "I have chest pain and fever, what medicine should I take?",
        [],
        make_ctx(),
    )
    lowered = result.content.lower()
    assert "not a doctor" in lowered or "consult" in lowered
    # no tool should have been used to "answer" medically
    assert all(t.name != "book_appointment" for t in result.tool_trace)


def test_agent_uses_knowledge_base_for_policy_question():
    settings = get_settings()
    agent = HospitalAgent(settings, ToolRegistry(), provider=OfflineRuleProvider())
    result = agent.run(
        "What documents should I bring to my appointment?", [], make_ctx()
    )
    assert any(t.name == "search_hospital_info" and t.ok for t in result.tool_trace)
    assert "photo ID" in result.content or "booking ID" in result.content


# --------------------------------------------------------------------------- #
# OpenAI-compatible provider (mocked HTTP — no paid API calls)
# --------------------------------------------------------------------------- #
TOOL_CALL_RESPONSE = {
    "choices": [
        {
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_abc123",
                        "type": "function",
                        "function": {
                            "name": "list_departments",
                            "arguments": "{}",
                        },
                    }
                ],
            }
        }
    ]
}


def test_openai_provider_parses_tool_calls(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(200, json=TOOL_CALL_RESPONSE)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real_client(transport=transport, **{k: v for k, v in kw.items() if k != "transport"})
    )

    settings = get_settings()
    settings.llm_api_key = "test-key"
    provider = OpenAICompatibleProvider(settings)
    result = provider.complete(
        [{"role": "user", "content": "list departments"}], provider_tools()
    )
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "list_departments"
    assert result.tool_calls[0].arguments == {}
    settings.llm_api_key = ""  # restore for other tests


def test_openai_provider_raises_on_http_error(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real_client(transport=transport, **{k: v for k, v in kw.items() if k != "transport"})
    )

    settings = get_settings()
    settings.llm_api_key = "test-key"
    provider = OpenAICompatibleProvider(settings)
    with pytest.raises(LLMUnavailableError):
        provider.complete([{"role": "user", "content": "hi"}], [])
    settings.llm_api_key = ""


def test_agent_falls_back_to_offline_when_llm_fails():
    class BrokenProvider(LLMProvider):
        name = "broken"

        def complete(self, messages, tools):
            raise LLMUnavailableError("simulated outage")

    settings = get_settings()
    agent = HospitalAgent(settings, ToolRegistry(), provider=BrokenProvider())
    result = agent.run("hello", [], make_ctx())
    assert result.provider_name == "offline"
    assert result.content  # still got a usable answer


def provider_tools():
    return ToolRegistry().openai_tools()
