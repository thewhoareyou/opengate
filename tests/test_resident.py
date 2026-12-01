"""Resident interface: guest lists, vehicles, settings, ownership enforcement."""

from datetime import timedelta

from opengate.db import SessionLocal, localnow
from opengate.models import Guest, User, Vehicle, Visit
from sqlalchemy import select
from tests.conftest import csrf, login


def _guest(db, name):
    return db.scalar(select(Guest).where(Guest.name == name))


def test_add_permanent_guest(client):
    login(client, "smith")
    token = csrf(client, "/resident/guests")
    resp = client.post(
        "/resident/guests/add",
        data={"name": "New Neighbor", "kind": "permanent", "_csrf": token},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        guest = _guest(db, "New Neighbor")
        assert guest is not None
        assert guest.kind == "permanent"
        assert guest.is_authorized_now()


def test_add_temporary_guest_window(client):
    login(client, "smith")
    token = csrf(client, "/resident/guests")
    now = localnow()
    resp = client.post(
        "/resident/guests/add",
        data={
            "name": "Weekend Guest",
            "kind": "temporary",
            "valid_from": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            "valid_until": (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        guest = _guest(db, "Weekend Guest")
        assert guest.is_authorized_now()


def test_expired_guest_not_authorized():
    with SessionLocal() as db:
        assert not _guest(db, "Expired Eddie").is_authorized_now()
        assert _guest(db, "Alex Smith").is_authorized_now()
        assert _guest(db, "Sam Carter").is_authorized_now()


def test_toggle_and_delete_own_guest(client):
    login(client, "smith")
    token = csrf(client, "/resident/guests")
    with SessionLocal() as db:
        guest_id = _guest(db, "Alex Smith").id
    client.post(f"/resident/guests/{guest_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert not db.get(Guest, guest_id).active
    client.post(f"/resident/guests/{guest_id}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, guest_id) is None


def test_cannot_modify_other_units_guest(client):
    login(client, "smith")  # smith is unit 101; Lee Visitor belongs to 102
    token = csrf(client, "/resident/guests")
    with SessionLocal() as db:
        lees_guest = _guest(db, "Lee Visitor").id
    client.post(f"/resident/guests/{lees_guest}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, lees_guest) is not None, "cross-unit delete must not work"


def test_vehicle_registration(client):
    login(client, "smith")
    token = csrf(client, "/resident/vehicles")
    client.post(
        "/resident/vehicles/add",
        data={"plate": "new555", "description": "White van", "_csrf": token},
    )
    with SessionLocal() as db:
        v = db.scalar(select(Vehicle).where(Vehicle.plate == "NEW555"))
        assert v is not None, "plate should be uppercased"
        assert v.description == "White van"


def test_settings_update_and_password_change(client):
    login(client, "smith")
    token = csrf(client, "/resident/settings")
    client.post(
        "/resident/settings",
        data={
            "email": "new@example.com",
            "phone": "555-0100",
            "ntfy_topic": "random-topic-xyz",
            "directory_opt_out": "yes",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        smith = db.scalar(select(User).where(User.username == "smith"))
        assert smith.email == "new@example.com"
        assert smith.ntfy_topic == "random-topic-xyz"
        assert smith.directory_opt_out is True
        assert smith.notify_email is False  # checkbox unchecked -> off

    # password change with wrong current password fails
    client.post(
        "/resident/settings/password",
        data={"current_password": "nope", "new_password": "brand-new-pass-1", "_csrf": token},
    )
    # and with correct one succeeds
    client.post(
        "/resident/settings/password",
        data={"current_password": "test-password-123", "new_password": "brand-new-pass-1", "_csrf": token},
    )
    client.post("/logout", data={"_csrf": token})
    login(client, "smith", password="brand-new-pass-1")


def test_history_page_lists_visits(client):
    with SessionLocal() as db:
        smith_unit = db.scalar(select(User).where(User.username == "smith")).unit_id
        db.add(Visit(unit_id=smith_unit, decision="admitted", method="preauthorized", visitor_name="Past Visitor"))
        db.commit()
    login(client, "smith")
    resp = client.get("/resident/history")
    assert "Past Visitor" in resp.text


def test_directory_respects_opt_out(client):
    login(client, "smith")
    token = csrf(client, "/resident/settings")
    client.post(
        "/resident/settings",
        data={"email": "x@example.com", "directory_opt_out": "yes", "_csrf": token},
    )
    resp = client.get("/resident/directory")
    # "Pat Smith" still appears once in the page topbar (logged-in user), but
    # must not appear a second time as a directory row
    assert resp.text.count("Pat Smith") == 1
    assert "Jordan Lee" in resp.text
