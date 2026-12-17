"""Chat API tests: sessions, persistence, access control."""

from __future__ import annotations


def test_anonymous_chat_works(client):
    resp = client.post("/api/v1/chat/messages", json={"message": "hello"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reply"]
    assert body["llm_provider"] == "offline"
    assert isinstance(body["tool_trace"], list)
    assert body["session_id"] > 0


def test_chat_persists_messages(client):
    resp = client.post("/api/v1/chat/messages", json={"message": "what can you do?"})
    session_id = resp.json()["session_id"]

    messages = client.get(f"/api/v1/chat/sessions/{session_id}/messages").json()
    roles = [m["role"] for m in messages]
    assert "user" in roles
    assert "assistant" in roles
    # chronological order
    assert roles.index("user") < roles.index("assistant")


def test_multi_turn_conversation_in_one_session(client):
    first = client.post("/api/v1/chat/messages", json={"message": "hello"})
    session_id = first.json()["session_id"]
    second = client.post(
        "/api/v1/chat/messages",
        json={"message": "which departments do you have?", "session_id": session_id},
    )
    assert second.status_code == 200
    assert second.json()["session_id"] == session_id
    assert len(second.json()["tool_trace"]) >= 1  # list_departments called

    messages = client.get(f"/api/v1/chat/sessions/{session_id}/messages").json()
    assert len(messages) >= 4  # 2 user + 2 assistant


def test_chat_session_ownership(client, patient_headers, patient):
    # patient creates a session via chat
    resp = client.post(
        "/api/v1/chat/messages",
        headers=patient_headers,
        json={"message": "hi"},
    )
    session_id = resp.json()["session_id"]

    # a different logged-in user must not read it
    from tests.conftest import auth_header, register_user

    other = auth_header(register_user(client))
    denied = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=other)
    assert denied.status_code == 404

    # anonymous access denied too
    anon = client.get(f"/api/v1/chat/sessions/{session_id}/messages")
    assert anon.status_code == 404

    # owner can read it
    allowed = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages", headers=patient_headers
    )
    assert allowed.status_code == 200


def test_chat_sessions_list_requires_login_for_history(client, patient_headers):
    listed = client.get("/api/v1/chat/sessions", headers=patient_headers)
    assert listed.status_code == 200
    assert isinstance(listed.json(), list)


def test_chat_empty_message_422(client):
    resp = client.post("/api/v1/chat/messages", json={"message": ""})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_chat_availability_question_uses_tools(client):
    resp = client.post(
        "/api/v1/chat/messages",
        json={"message": "which doctors are available in cardiology?"},
    )
    assert resp.status_code == 200
    body = resp.json()
    names = [t["name"] for t in body["tool_trace"]]
    assert "check_availability" in names
    assert "Cardiology" in body["reply"] or "cardiology" in body["reply"].lower()


def test_chat_knowledge_question_uses_retrieval(client, data):
    resp = client.post(
        "/api/v1/chat/messages",
        json={"message": "What are the visiting hours?"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert any(t["name"] == "search_hospital_info" for t in body["tool_trace"])
    assert "16:00" in body["reply"] or "09:00" in body["reply"]
