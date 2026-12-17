"""Appointment workflow tests: booking, double-booking, cancel, reschedule."""

from __future__ import annotations

from datetime import datetime, timedelta


def _future_slot(data, doctor_name="Dr. Test Physician", skip_active=True):
    """Return an open, unbooked future slot for a doctor."""
    doctor = data.doctors[doctor_name]
    slots = [
        s
        for s in data.slots
        if s.doctor_id == doctor.id and s.start_time > datetime.utcnow()
    ]
    return slots[0]


# --------------------------------------------------------------------------- #
# Booking
# --------------------------------------------------------------------------- #
def test_book_appointment_by_slot_id(client, data, patient_headers):
    slot = _future_slot(data)
    resp = client.post(
        "/api/v1/appointments",
        headers=patient_headers,
        json={"slot_id": slot.id, "reason": "annual checkup"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "confirmed"
    assert body["booking_id"].startswith("HA-")
    assert len(body["booking_id"]) == 9
    assert body["slot_id"] == slot.id
    assert body["doctor_name"] == "Dr. Test Physician"
    assert body["reason"] == "annual checkup"


def test_book_appointment_by_doctor_date_time(client, data, patient_headers):
    slot = _future_slot(data, "Dr. Test Cardiologist")
    day = slot.start_time.date().isoformat()
    time = slot.start_time.strftime("%H:%M")
    resp = client.post(
        "/api/v1/appointments",
        headers=patient_headers,
        json={
            "doctor_id": data.doctors["Dr. Test Cardiologist"].id,
            "date": day,
            "time": time,
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["start_time"].startswith(day)


def test_double_booking_same_slot_rejected(client, data, patient_headers, patient):
    slot = _future_slot(data)
    first = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    )
    assert first.status_code == 201

    # second user tries the same slot
    from tests.conftest import auth_header, register_user

    other = register_user(client)
    second = client.post(
        "/api/v1/appointments", headers=auth_header(other), json={"slot_id": slot.id}
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "slot_taken"


def test_double_booking_same_slot_by_doctor_time_rejected(client, data, patient_headers):
    slot = _future_slot(data)
    payload = {
        "doctor_id": slot.doctor_id,
        "date": slot.start_time.date().isoformat(),
        "time": slot.start_time.strftime("%H:%M"),
    }
    assert client.post("/api/v1/appointments", headers=patient_headers, json=payload).status_code == 201
    resp = client.post("/api/v1/appointments", headers=patient_headers, json=payload)
    # same user, same start time -> either user conflict or slot taken
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] in ("slot_taken", "user_time_conflict")


def test_user_cannot_double_book_same_start_time_different_doctor(client, data, patient_headers):
    slot_a = _future_slot(data, "Dr. Test Physician")
    slot_b = _future_slot(data, "Dr. Second Cardiologist")
    assert slot_a.start_time == slot_b.start_time  # fixtures share time grid

    first = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot_a.id}
    )
    assert first.status_code == 201
    second = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot_b.id}
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "user_time_conflict"


def test_book_invalid_doctor_404(client, patient_headers):
    resp = client.post(
        "/api/v1/appointments",
        headers=patient_headers,
        json={"doctor_id": 999999, "date": "2030-01-01", "time": "10:00"},
    )
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "doctor_not_found"


def test_book_nonexistent_slot_404_with_available_times(client, data, patient_headers):
    doctor = data.doctors["Dr. Test Physician"]
    resp = client.post(
        "/api/v1/appointments",
        headers=patient_headers,
        json={"doctor_id": doctor.id, "date": "2030-01-01", "time": "10:00"},
    )
    assert resp.status_code == 404
    err = resp.json()["error"]
    assert err["code"] == "slot_not_found"
    assert err["details"]["available_times"] == []  # no slots that far out


def test_book_past_slot_rejected(client, data, patient_headers):
    past = AppointmentSlotFactory.create_past(data.doctors["Dr. Test Physician"].id)
    resp = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": past.id}
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "slot_past"


def test_book_blocked_slot_rejected(client, data, patient_headers):
    blocked = AppointmentSlotFactory.create_blocked(data.doctors["Dr. Test Physician"].id)
    resp = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": blocked.id}
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "slot_blocked"


def test_book_requires_authentication(client, data):
    slot = _future_slot(data)
    resp = client.post("/api/v1/appointments", json={"slot_id": slot.id})
    assert resp.status_code == 401


def test_book_missing_both_slot_and_doctor_422(client, patient_headers):
    resp = client.post("/api/v1/appointments", headers=patient_headers, json={})
    assert resp.status_code == 201 or resp.status_code == 422
    # {} passes pydantic (all optional) but service raises a domain validation error
    if resp.status_code == 201:
        # service-level error is returned as 422 domain error; if it somehow
        # created something the test would be invalid — ensure it did not.
        raise AssertionError("appointment should not be created without slot/doctor")
    assert resp.json()["error"]["code"] in ("validation_error", "missing_slot_identifier")


# --------------------------------------------------------------------------- #
# Cancellation
# --------------------------------------------------------------------------- #
def test_cancel_appointment_frees_slot(client, data, patient_headers, patient):
    slot = _future_slot(data)
    booked = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()
    booking_id = booked["booking_id"]

    cancelled = client.post(
        f"/api/v1/appointments/{booking_id}/cancel", headers=patient_headers
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancelled_at"] is not None

    # the slot must now be bookable by someone else
    from tests.conftest import auth_header, register_user

    other = register_user(client)
    retry = client.post(
        "/api/v1/appointments", headers=auth_header(other), json={"slot_id": slot.id}
    )
    assert retry.status_code == 201


def test_cancel_twice_rejected(client, data, patient_headers):
    slot = _future_slot(data)
    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()["booking_id"]
    assert client.post(f"/api/v1/appointments/{booking_id}/cancel", headers=patient_headers).status_code == 200
    resp = client.post(f"/api/v1/appointments/{booking_id}/cancel", headers=patient_headers)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "invalid_status"


def test_cancel_unknown_booking_404(client, patient_headers):
    resp = client.post("/api/v1/appointments/HA-ZZZZZZ/cancel", headers=patient_headers)
    assert resp.status_code == 404


def test_other_users_appointment_invisible(client, data, patient_headers):
    """A different patient must get 404 (no existence leak) for someone else's booking."""
    from tests.conftest import auth_header, register_user

    slot = _future_slot(data)
    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()["booking_id"]

    stranger = auth_header(register_user(client))
    assert client.get(f"/api/v1/appointments/{booking_id}", headers=stranger).status_code == 404
    assert (
        client.post(f"/api/v1/appointments/{booking_id}/cancel", headers=stranger).status_code
        == 404
    )
    # and it does not show up in their list
    mine = client.get("/api/v1/appointments/me", headers=stranger).json()
    assert all(a["booking_id"] != booking_id for a in mine["items"])


# --------------------------------------------------------------------------- #
# Rescheduling
# --------------------------------------------------------------------------- #
def test_reschedule_moves_appointment(client, data, patient_headers):
    slot = _future_slot(data)
    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()["booking_id"]

    doctor = data.doctors["Dr. Test Physician"]
    other_slot = next(
        s
        for s in data.slots
        if s.doctor_id == doctor.id and s.id != slot.id and s.start_time > datetime.utcnow()
    )
    resp = client.post(
        f"/api/v1/appointments/{booking_id}/reschedule",
        headers=patient_headers,
        json={"slot_id": other_slot.id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["slot_id"] == other_slot.id
    assert body["reschedule_count"] == 1
    assert body["status"] == "confirmed"

    # old slot is free again
    from tests.conftest import auth_header, register_user

    other = auth_header(register_user(client))
    assert (
        client.post("/api/v1/appointments", headers=other, json={"slot_id": slot.id}).status_code
        == 201
    )


def test_reschedule_to_taken_slot_rejected(client, data, patient_headers):
    from tests.conftest import auth_header, register_user

    slots = [s for s in data.slots if s.start_time > datetime.utcnow()]
    slot_a, slot_b = slots[0], slots[1]
    # someone else takes slot_b
    other = auth_header(register_user(client))
    assert client.post("/api/v1/appointments", headers=other, json={"slot_id": slot_b.id}).status_code == 201

    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot_a.id}
    ).json()["booking_id"]
    resp = client.post(
        f"/api/v1/appointments/{booking_id}/reschedule",
        headers=patient_headers,
        json={"slot_id": slot_b.id},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "slot_taken"


def test_reschedule_cancelled_appointment_rejected(client, data, patient_headers):
    slot = _future_slot(data)
    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()["booking_id"]
    client.post(f"/api/v1/appointments/{booking_id}/cancel", headers=patient_headers)
    resp = client.post(
        f"/api/v1/appointments/{booking_id}/reschedule",
        headers=patient_headers,
        json={"date": "2030-01-01", "time": "10:00"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "invalid_status"


def test_reschedule_same_slot_rejected(client, data, patient_headers):
    slot = _future_slot(data)
    booking_id = client.post(
        "/api/v1/appointments", headers=patient_headers, json={"slot_id": slot.id}
    ).json()["booking_id"]
    resp = client.post(
        f"/api/v1/appointments/{booking_id}/reschedule",
        headers=patient_headers,
        json={"slot_id": slot.id},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "same_slot"


# --------------------------------------------------------------------------- #
# Reads & filters
# --------------------------------------------------------------------------- #
def test_list_my_appointments_and_status_filter(client, data, patient_headers):
    slots = [s for s in data.slots if s.start_time > datetime.utcnow()]
    for s in slots[:3]:
        assert (
            client.post(
                "/api/v1/appointments", headers=patient_headers, json={"slot_id": s.id}
            ).status_code
            == 201
        )
    # cancel one
    all_resp = client.get("/api/v1/appointments/me", headers=patient_headers)
    assert all_resp.status_code == 200
    assert all_resp.json()["total"] == 3
    client.post(
        f"/api/v1/appointments/{all_resp.json()['items'][0]['booking_id']}/cancel",
        headers=patient_headers,
    )
    confirmed = client.get(
        "/api/v1/appointments/me", params={"status": "confirmed"}, headers=patient_headers
    ).json()
    assert confirmed["total"] == 2
    cancelled = client.get(
        "/api/v1/appointments/me", params={"status": "cancelled"}, headers=patient_headers
    ).json()
    assert cancelled["total"] == 1


def test_list_appointments_invalid_status_422(client, patient_headers):
    resp = client.get(
        "/api/v1/appointments/me", params={"status": "banana"}, headers=patient_headers
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_status_filter"


def test_booking_ids_are_unique(client, data, patient_headers):
    slots = [s for s in data.slots if s.start_time > datetime.utcnow()]
    ids = set()
    for s in slots[:5]:
        resp = client.post(
            "/api/v1/appointments", headers=patient_headers, json={"slot_id": s.id}
        )
        assert resp.status_code == 201
        ids.add(resp.json()["booking_id"])
    assert len(ids) == 5


class AppointmentSlotFactory:
    """Helper to create synthetic slots for edge-case tests."""

    @staticmethod
    def create_past(doctor_id: int):
        from backend.app.db.session import SessionLocal
        from backend.app.models import AppointmentSlot

        db = SessionLocal()
        try:
            slot = AppointmentSlot(
                doctor_id=doctor_id,
                start_time=datetime.utcnow() - timedelta(days=1),
                duration_minutes=30,
                status="open",
            )
            db.add(slot)
            db.commit()
            db.refresh(slot)
            return slot
        finally:
            db.close()

    @staticmethod
    def create_blocked(doctor_id: int):
        from backend.app.db.session import SessionLocal
        from backend.app.models import AppointmentSlot

        db = SessionLocal()
        try:
            slot = AppointmentSlot(
                doctor_id=doctor_id,
                start_time=datetime.utcnow() + timedelta(days=2),
                duration_minutes=30,
                status="blocked",
            )
            db.add(slot)
            db.commit()
            db.refresh(slot)
            return slot
        finally:
            db.close()
