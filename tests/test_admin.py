"""Admin endpoints & role-based access tests."""

from __future__ import annotations

from datetime import date, timedelta


def test_admin_stats(client, admin_headers):
    resp = client.get("/api/v1/admin/stats", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["users"] >= 2
    assert body["doctors"] == 4
    assert body["departments"] == 3
    assert body["open_slots"] > 0
    assert set(body["appointments_by_status"]) >= {
        "confirmed",
        "cancelled",
        "pending",
        "completed",
        "no_show",
    }


def test_admin_stats_forbidden_for_patients(client, patient_headers):
    resp = client.get("/api/v1/admin/stats", headers=patient_headers)
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "admin_required"


def test_admin_stats_requires_auth(client):
    resp = client.get("/api/v1/admin/stats")
    assert resp.status_code == 401


def test_admin_create_department(client, admin_headers):
    resp = client.post(
        "/api/v1/departments",
        headers=admin_headers,
        json={"name": "Neurology", "description": "Nervous system (test)."},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["slug"] == "neurology"


def test_admin_duplicate_department_409(client, admin_headers):
    resp = client.post(
        "/api/v1/departments",
        headers=admin_headers,
        json={"name": "Cardiology", "description": "dup"},
    )
    assert resp.status_code == 409


def test_non_admin_cannot_create_department(client, patient_headers):
    resp = client.post(
        "/api/v1/departments",
        headers=patient_headers,
        json={"name": "Sneaky Dept", "description": "x"},
    )
    assert resp.status_code == 403


def test_admin_create_doctor_requires_valid_department(client, admin_headers):
    resp = client.post(
        "/api/v1/doctors",
        headers=admin_headers,
        json={"department_id": 999999, "name": "Dr. Nobody", "experience_years": 1},
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "department_not_found"


def test_admin_create_slots_batch(client, admin_headers, data):
    doctor = data.doctors["Dr. Test Physician"]
    start = (date.today() + timedelta(days=30)).isoformat()
    end = (date.today() + timedelta(days=32)).isoformat()
    resp = client.post(
        f"/api/v1/doctors/{doctor.id}/slots/batch",
        headers=admin_headers,
        json={
            "start_date": start,
            "end_date": end,
            "times": ["09:00", "09:30"],
            "duration_minutes": 30,
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["created"] == 6  # 3 days x 2 times


def test_non_admin_cannot_create_slots(client, patient_headers, data):
    doctor = data.doctors["Dr. Test Physician"]
    resp = client.post(
        f"/api/v1/doctors/{doctor.id}/slots",
        headers=patient_headers,
        json={"start_time": "2030-05-05T10:00:00"},
    )
    assert resp.status_code == 403


def test_admin_appointments_list(client, admin_headers, patient_headers, data):
    from datetime import datetime

    slot = next(s for s in data.slots if s.start_time > datetime.utcnow())
    client.post("/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id})
    resp = client.get("/api/v1/admin/appointments", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 1
    assert any(a["patient_name"] == "Test User" for a in body["items"])
