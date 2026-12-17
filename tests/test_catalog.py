"""Departments / doctors / slots endpoint tests."""

from __future__ import annotations


def test_list_departments(client, data):
    resp = client.get("/api/v1/departments")
    assert resp.status_code == 200
    names = [d["name"] for d in resp.json()]
    assert "Cardiology" in names
    assert "General Medicine" in names


def test_get_department_404(client):
    resp = client.get("/api/v1/departments/999999")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "department_not_found"


def test_doctors_filtered_by_department(client, data):
    resp = client.get("/api/v1/doctors", params={"department": "cardiology"})
    assert resp.status_code == 200
    doctors = resp.json()
    assert len(doctors) == 2
    assert all("Cardiology" in d["department_name"] for d in doctors)


def test_doctor_detail(client, data):
    doctor = data.doctors["Dr. Test Cardiologist"]
    resp = client.get(f"/api/v1/doctors/{doctor.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Dr. Test Cardiologist"
    assert body["consultation_fee"] == 1000.0


def test_doctor_404(client):
    resp = client.get("/api/v1/doctors/424242")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "doctor_not_found"


def test_department_doctors_endpoint(client, data):
    dept = data.departments["Cardiology"]
    resp = client.get(f"/api/v1/departments/{dept.id}/doctors")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_doctor_slots_listed_with_booked_flag(client, data, patient_headers):
    doctor = data.doctors["Dr. Test Physician"]
    slots = client.get(
        f"/api/v1/doctors/{doctor.id}/slots",
        params={"date": data.slots[0].start_time.date().isoformat()},
    ).json()
    assert len(slots) == 6
    assert all(s["is_booked"] is False for s in slots)

    # book the first slot, then confirm the flag flips
    resp = client.post(
        "/api/v1/appointments",
        headers=patient_headers,
        json={"slot_id": slots[0]["id"]},
    )
    assert resp.status_code == 201
    slots_after = client.get(
        f"/api/v1/doctors/{doctor.id}/slots",
        params={"date": data.slots[0].start_time.date().isoformat()},
    ).json()
    booked = [s for s in slots_after if s["is_booked"]]
    assert len(booked) == 1
    assert booked[0]["id"] == slots[0]["id"]


def test_slots_for_unknown_doctor_404(client):
    resp = client.get("/api/v1/doctors/123456/slots")
    assert resp.status_code == 404
