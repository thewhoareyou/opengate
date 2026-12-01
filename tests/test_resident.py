"""Resident interface: visitors by kind, recurrence windows, events, ownership, account."""

from datetime import timedelta

from opengate.db import SessionLocal, localnow
from opengate.models import Event, Guest, User, Vehicle, Visit
from sqlalchemy import select
from tests.conftest import csrf, login


def _guest(db, name):
    return db.scalar(select(Guest).where(Guest.name == name))


def test_add_permanent_visitor(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/permanent")
    resp = client.post(
        "/resident/visitors/add",
        data={"name": "New Neighbor", "kind": "permanent", "notify": "yes", "_csrf": token},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        guest = _guest(db, "New Neighbor")
        assert guest is not None
        assert guest.kind == "permanent"
        assert guest.is_authorized_now()


def test_add_temporary_visitor_window(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/temporary")
    now = localnow()
    resp = client.post(
        "/resident/visitors/add",
        data={
            "name": "Weekend Guest",
            "kind": "temporary",
            "valid_from": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            "valid_until": (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
            "notify": "yes",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        assert _guest(db, "Weekend Guest").is_authorized_now()


def test_recurring_time_and_day_windows(client):
    """Housekeeper model: weekdays only, 8am-noon."""
    login(client, "smith")
    token = csrf(client, "/resident/visitors/permanent")
    client.post(
        "/resident/visitors/add",
        data={
            "name": "Housekeeper",
            "kind": "permanent",
            "start_time": "08:00",
            "end_time": "12:00",
            "day_mon": "on", "day_tue": "on", "day_wed": "on", "day_thu": "on", "day_fri": "on",
            "notify": "yes",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        guest = _guest(db, "Housekeeper")
        assert guest.days_mask == "1111100"
        weekday_morning = localnow().replace(hour=9, minute=0)
        while weekday_morning.weekday() >= 5:  # find a weekday
            weekday_morning -= timedelta(days=1)
        assert guest.is_authorized_now(weekday_morning)
        weekday_afternoon = weekday_morning.replace(hour=15)
        assert not guest.is_authorized_now(weekday_afternoon)
        saturday = weekday_morning + timedelta(days=(5 - weekday_morning.weekday()))
        assert not guest.is_authorized_now(saturday)


def test_one_time_visitor_consumed_blocks_reuse():
    with SessionLocal() as db:
        guest = Guest(unit_id=1, name="Delivery", kind="temporary", one_time=True)
        db.add(guest)
        db.flush()
        assert guest.is_authorized_now()
        guest.used_at = localnow()
        assert not guest.is_authorized_now()


def test_denied_visitor_never_authorized():
    with SessionLocal() as db:
        guest = Guest(unit_id=1, name="Bad Actor", kind="denied")
        db.add(guest)
        db.flush()
        assert not guest.is_authorized_now()
        assert guest.is_denied


def test_expired_visitor_not_authorized():
    with SessionLocal() as db:
        assert not _guest(db, "Expired Eddie").is_authorized_now()
        assert _guest(db, "Alex Smith").is_authorized_now()
        assert _guest(db, "Sam Carter").is_authorized_now()


def test_toggle_and_delete_own_visitor(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/permanent")
    with SessionLocal() as db:
        guest_id = _guest(db, "Alex Smith").id
    client.post(f"/resident/visitors/{guest_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert not db.get(Guest, guest_id).active
    client.post(f"/resident/visitors/{guest_id}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, guest_id) is None


def test_cannot_modify_other_units_visitor(client):
    login(client, "smith")  # smith is unit 101; Lee Visitor belongs to 102
    token = csrf(client, "/resident/visitors/permanent")
    with SessionLocal() as db:
        lees_guest = _guest(db, "Lee Visitor").id
    client.post(f"/resident/visitors/{lees_guest}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, lees_guest) is not None, "cross-unit delete must not work"


# ---------- events ----------

def test_create_event_with_pasted_guest_list(client):
    login(client, "smith")
    token = csrf(client, "/resident/events")
    now = localnow()
    resp = client.post(
        "/resident/events/add",
        data={
            "name": "Birthday BBQ",
            "valid_from": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            "valid_until": (now + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M"),
            "guest_names": "Jamie Rivera\nSam Carter\n\nAlex Morgan\n",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        event = db.scalar(select(Event).where(Event.name == "Birthday BBQ"))
        assert event is not None
        guests = db.scalars(select(Guest).where(Guest.event_id == event.id)).all()
        assert len(guests) == 3  # blank line skipped
        assert all(g.kind == "event" for g in guests)
        assert guests[0].is_authorized_now(), "event guests inherit the event window"


def test_event_guest_not_authorized_outside_window():
    now = localnow()
    with SessionLocal() as db:
        event = Event(unit_id=1, name="Past Party",
                      valid_from=now - timedelta(days=2), valid_until=now - timedelta(days=1))
        db.add(event)
        db.flush()
        guest = Guest(unit_id=1, event_id=event.id, name="Party Guest", kind="event")
        db.add(guest)
        db.flush()
        assert not guest.is_authorized_now()


def test_cannot_touch_other_units_event(client):
    login(client, "lee")  # unit 102
    token = csrf(client, "/resident/events")
    now = localnow()
    with SessionLocal() as db:
        event = Event(unit_id=1, name="Smith Party", valid_from=now, valid_until=now + timedelta(hours=3))
        db.add(event)
        db.commit()
        event_id = event.id
    resp = client.post(f"/resident/events/{event_id}/delete", data={"_csrf": token}, follow_redirects=False)
    assert resp.status_code == 303
    with SessionLocal() as db:
        assert db.get(Event, event_id) is not None, "cross-unit event delete must not work"


# ---------- vehicles, information, account ----------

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


def test_household_information_saves(client):
    login(client, "smith")
    token = csrf(client, "/resident/information")
    client.post(
        "/resident/information",
        data={
            "secret_word": "opal",
            "health_info": "elderly resident",
            "emergency_contact": "Pat 555-0199",
            "pets": "2 dogs",
            "resident_note": "call before admitting",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        smith_unit = db.scalar(select(User).where(User.username == "smith")).unit
        assert smith_unit.secret_word == "opal"
        assert smith_unit.pets == "2 dogs"
        assert smith_unit.resident_note == "call before admitting"


def test_account_update_and_password_change(client):
    login(client, "smith")
    token = csrf(client, "/resident/account")
    client.post(
        "/resident/account",
        data={
            "email": "new@example.com",
            "phone": "555-0100",
            "call_in_pin": "4421",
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
        assert smith.call_in_pin == "4421"

    # bad PIN rejected
    client.post(
        "/resident/account",
        data={"call_in_pin": "12", "_csrf": token},
    )
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == "smith")).call_in_pin == "4421"

    client.post(
        "/resident/account/password",
        data={"current_password": "nope", "new_password": "brand-new-pass-1", "_csrf": token},
    )
    client.post(
        "/resident/account/password",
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
    token = csrf(client, "/resident/account")
    client.post(
        "/resident/account",
        data={"email": "x@example.com", "directory_opt_out": "yes", "_csrf": token},
    )
    resp = client.get("/resident/directory")
    # "Pat Smith" still appears once in the page topbar (logged-in user), but
    # must not appear a second time as a directory row
    assert resp.text.count("Pat Smith") == 1
    assert "Jordan Lee" in resp.text


def test_notifications_feed_renders(client):
    login(client, "smith")
    with SessionLocal() as db:
        smith_unit = db.scalar(select(User).where(User.username == "smith")).unit_id
        db.add(Visit(unit_id=smith_unit, decision="admitted", method="preauthorized", visitor_name="Feed Fred"))
        db.commit()
    resp = client.get("/resident/notifications")
    assert "Feed Fred" in resp.text
    assert "was admitted at the gate" in resp.text


def test_denied_visitors_page_renders(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/denied")
    client.post(
        "/resident/visitors/add",
        data={"kind": "denied", "name": "Banned Barry", "notes": "threatened guard", "_csrf": token},
    )
    resp = client.get("/resident/visitors/denied")
    assert resp.status_code == 200
    assert "Banned Barry" in resp.text


def test_event_detail_add_guests_and_delete_event(client):
    login(client, "smith")
    token = csrf(client, "/resident/events")
    client.post("/resident/events/add", data={"name": "Graduation", "guest_names": "Alice", "_csrf": token})
    with SessionLocal() as db:
        from opengate.models import Event
        event = db.scalar(select(Event).where(Event.name == "Graduation"))
        event_id = event.id
    # detail page renders
    resp = client.get(f"/resident/events/{event_id}")
    assert resp.status_code == 200 and "Alice" in resp.text
    # add more guests after creation
    token = csrf(client, f"/resident/events/{event_id}")
    client.post(f"/resident/events/{event_id}/guests/add", data={"guest_names": "Bob\nCarol", "_csrf": token})
    with SessionLocal() as db:
        names = [g.name for g in db.scalars(select(Guest).where(Guest.event_id == event_id)).all()]
        assert "Bob" in names and "Carol" in names and "Alice" in names
    # delete the event removes its guests
    client.post(f"/resident/events/{event_id}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        from opengate.models import Event
        assert db.get(Event, event_id) is None
        assert db.scalars(select(Guest).where(Guest.event_id == event_id)).all() == []


def test_vehicle_delete(client):
    login(client, "smith")
    token = csrf(client, "/resident/vehicles")
    client.post(
        "/resident/vehicles/add",
        data={"plate": "DEL-999", "make": "Honda", "model": "Civic", "_csrf": token},
    )
    with SessionLocal() as db:
        from opengate.models import Vehicle
        vid = db.scalar(select(Vehicle).where(Vehicle.plate == "DEL-999")).id
    client.post(f"/resident/vehicles/{vid}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        from opengate.models import Vehicle
        assert db.get(Vehicle, vid) is None


def test_cannot_delete_other_units_vehicle(client):
    login(client, "lee")
    token = csrf(client, "/resident/vehicles")
    with SessionLocal() as db:
        from opengate.models import Vehicle, Unit
        smith_unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        foreign = Vehicle(unit_id=smith_unit.id, plate="FOREIGN1")
        db.add(foreign)
        db.commit()
        fid = foreign.id
    client.post(f"/resident/vehicles/{fid}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        from opengate.models import Vehicle
        assert db.get(Vehicle, fid) is not None, "cross-unit deletes must not succeed"
