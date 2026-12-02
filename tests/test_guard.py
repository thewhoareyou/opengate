"""Guard workflows: search, admit/deny, override enforcement, pass lifecycle, scanning."""

from datetime import timedelta

from opengate.db import SessionLocal, localnow
from opengate.models import EntryPass, Guest, Unit, User, Visit
from sqlalchemy import select
from tests.conftest import csrf, login


def _ids():
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        guests = {g.name: g.id for g in db.scalars(select(Guest)).all()}
        return unit.id, guests


def test_search_api_finds_authorized_guest(client):
    login(client, "guard")
    resp = client.get("/api/search?q=alex")
    assert resp.status_code == 200
    hits = resp.json()["results"]
    guest_hit = next(h for h in hits if h["type"] == "guest")
    assert guest_hit["visitor_name"] == "Alex Smith"
    assert guest_hit["authorized"] is True


def test_search_api_flags_unauthorized_guest(client):
    login(client, "guard")
    hits = client.get("/api/search?q=expired").json()["results"]
    hit = next(h for h in hits if h["type"] == "guest")
    assert hit["authorized"] is False
    assert "NOT" in hit["sublabel"]


def test_search_includes_unit_verification_details(client):
    """Guards see secret word / health / emergency info when a hit is selected."""
    login(client, "guard")
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        unit.secret_word = "opal"
        unit.emergency_contact = "Pat 555-0199"
        db.commit()
    hits = client.get("/api/search?q=alex").json()["results"]
    hit = next(h for h in hits if h["type"] == "guest")
    assert hit["unit_info"]["secret_word"] == "opal"
    assert hit["unit_info"]["emergency_contact"] == "Pat 555-0199"


def test_search_api_finds_plate_and_unit(client):
    login(client, "guard")
    plate_hits = client.get("/api/search?q=abc123").json()["results"]
    assert any(h["type"] == "vehicle" for h in plate_hits)
    unit_hits = client.get("/api/search?q=oak").json()["results"]
    assert any(h["type"] == "unit" for h in unit_hits)


def test_search_requires_guard(client):
    login(client, "smith")
    assert client.get("/api/search?q=alex").status_code == 403


def test_admit_preauthorized_guest(client):
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Alex Smith"],
            "visitor_name": "Alex Smith",
            "decision": "admitted",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        visit = db.scalar(select(Visit).order_by(Visit.id.desc()))
        assert visit.method == "preauthorized"
        assert visit.decision == "admitted"
        assert visit.guest_id == guests["Alex Smith"]


def test_admit_unknown_visitor_requires_override(client):
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    # without override: rejected, no visit recorded
    resp = client.post(
        "/guard/admit",
        data={"unit_id": unit_id, "visitor_name": "Random Stranger", "decision": "admitted", "_csrf": token},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "Random Stranger")) is None
    # with override: admitted and logged as override
    client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "visitor_name": "Random Stranger",
            "decision": "admitted",
            "override": "yes",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        visit = db.scalar(select(Visit).where(Visit.visitor_name == "Random Stranger"))
        assert visit is not None
        assert visit.method == "override"


def test_expired_guest_treated_as_unauthorized(client):
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Expired Eddie"],
            "visitor_name": "Expired Eddie",
            "decision": "admitted",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "Expired Eddie")) is None


def test_cross_unit_guest_reference_ignored(client):
    """A forged form posting another unit's guest must not authorize entry."""
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    # Lee Visitor belongs to 102, but we post unit 101 — guest ref must be dropped,
    # making this an unauthorized admit that requires override.
    client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Lee Visitor"],
            "visitor_name": "Lee Visitor",
            "decision": "admitted",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "Lee Visitor")) is None


def test_deny_records_denial_without_override(client):
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={"unit_id": unit_id, "visitor_name": "Pushy Salesman", "decision": "denied", "_csrf": token},
    )
    with SessionLocal() as db:
        visit = db.scalar(select(Visit).where(Visit.visitor_name == "Pushy Salesman"))
        assert visit.decision == "denied"


def test_pass_lifecycle_scan_valid_void_then_invalid(client):
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    # admit with pass creation -> redirect to print page
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Sam Carter"],
            "visitor_name": "Sam Carter",
            "decision": "admitted",
            "create_pass": "yes",
            "pass_type_id": 1,
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert "/guard/pass/" in resp.headers["location"]

    with SessionLocal() as db:
        entry_pass = db.scalar(select(EntryPass))
        assert entry_pass is not None
        code = entry_pass.code

    # scan the valid pass -> ADMIT
    token = csrf(client, "/guard/scan")
    resp = client.post("/guard/scan", data={"code": code.lower(), "_csrf": token})
    assert "ADMIT" in resp.text, "lowercase code should normalize and validate"
    with SessionLocal() as db:
        scan_visit = db.scalar(select(Visit).where(Visit.method == "pass"))
        assert scan_visit is not None
        assert scan_visit.visitor_name == "Sam Carter"

    # void it -> scan now fails
    resp = client.post(f"/guard/pass/{entry_pass.id}/void", data={"_csrf": token}, follow_redirects=False)
    assert resp.status_code == 303
    resp = client.post("/guard/scan", data={"code": code, "_csrf": token})
    assert "ADMIT" not in resp.text
    assert "VOID" in resp.text.upper()


def test_scan_unknown_code(client):
    login(client, "guard")
    token = csrf(client, "/guard/scan")
    resp = client.post("/guard/scan", data={"code": "ZZZZZZZZ", "_csrf": token})
    assert "Unknown code" in resp.text


def test_scan_expired_pass_rejected(client):
    login(client, "guard")
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        expired = EntryPass(
            unit_id=unit.id,
            visitor_name="Late Larry",
            expires_at=localnow() - timedelta(hours=1),
        )
        db.add(expired)
        db.commit()
        code = expired.code
    token = csrf(client, "/guard/scan")
    resp = client.post("/guard/scan", data={"code": code, "_csrf": token})
    assert "EXPIRED" in resp.text.upper()
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "Late Larry")) is None


def test_print_pass_page_renders_qr(client):
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Sam Carter"],
            "visitor_name": "Sam Carter",
            "decision": "admitted",
            "create_pass": "yes",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    print_page = client.get(resp.headers["location"])
    assert print_page.status_code == 200
    assert "<svg" in print_page.text, "QR SVG should render inline"
    assert "Sam Carter" in print_page.text
    assert "101 Oak Ln" in print_page.text


def test_day_log_page(client):
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={"unit_id": unit_id, "visitor_name": "Logged Larry", "decision": "denied", "_csrf": token},
    )
    resp = client.get("/guard/log")
    assert "Logged Larry" in resp.text


def test_browser_form_posts_empty_strings(client):
    """Real browsers submit '' for unset inputs — must not 422."""
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": str(unit_id),
            "guest_id": "",  # empty hidden input, exactly as browsers send it
            "visitor_name": "Walk Up Wendy",
            "visitor_plate": "",
            "decision": "admitted",
            "override": "yes",
            "pass_type_id": "",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303, "empty-string form fields must be handled"
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "Walk Up Wendy")) is not None


def test_gate_add_creates_visitor_record(client):
    """Guards can add unknown visitors to the resident's list at admission."""
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": str(unit_id),
            "guest_id": "",
            "visitor_name": "Gate Added Gina",
            "decision": "admitted",
            "add_to_list": "yes",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303, "add_to_list must not require a separate override"
    with SessionLocal() as db:
        guest = db.scalar(select(Guest).where(Guest.name == "Gate Added Gina"))
        assert guest is not None, "visitor record should be created"
        assert guest.kind == "temporary"
        assert guest.is_authorized_now(), "valid until end of today"
        visit = db.scalar(select(Visit).where(Visit.visitor_name == "Gate Added Gina"))
        assert visit.method == "gate-added"
        assert visit.guest_id == guest.id


def test_driver_license_captured_through_admission(client):
    """DL keyed at the gate lands on the visit, the gate-added guest, and the printed pass."""
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": str(unit_id),
            "guest_id": "",
            "visitor_name": "License Larry",
            "visitor_license": "D242050404000",
            "decision": "admitted",
            "add_to_list": "yes",
            "create_pass": "yes",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    with SessionLocal() as db:
        visit = db.scalar(select(Visit).where(Visit.visitor_name == "License Larry"))
        assert visit.visitor_license == "D242050404000", "visit log must carry the license number"
        guest = db.scalar(select(Guest).where(Guest.name == "License Larry"))
        assert guest.license_number == "D242050404000", "gate-added guest record must carry it too"
        ep = db.scalar(select(EntryPass).where(EntryPass.visitor_name == "License Larry"))
        assert ep is not None and ep.visitor_license == "D242050404000", "printed pass must carry it"


def test_add_to_list_not_checked_still_requires_override(client):
    login(client, "guard")
    unit_id, _ = _ids()
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={"unit_id": str(unit_id), "guest_id": "", "visitor_name": "No List Larry",
              "decision": "admitted", "_csrf": token},
    )
    with SessionLocal() as db:
        assert db.scalar(select(Visit).where(Visit.visitor_name == "No List Larry")) is None


def test_one_time_visitor_consumed_on_admission(client):
    login(client, "guard")
    unit_id, _ = _ids()
    with SessionLocal() as db:
        guest = Guest(unit_id=unit_id, name="One Time Otto", kind="temporary", one_time=True)
        db.add(guest)
        db.commit()
        guest_id = guest.id
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={"unit_id": str(unit_id), "guest_id": str(guest_id), "visitor_name": "One Time Otto",
              "decision": "admitted", "_csrf": token},
    )
    with SessionLocal() as db:
        guest = db.get(Guest, guest_id)
        assert guest.used_at is not None, "one-time pass must be consumed"
        assert not guest.is_authorized_now(), "consumed passes no longer authorize"


def test_denied_visitor_flagged_in_search(client):
    login(client, "guard")
    unit_id, _ = _ids()
    with SessionLocal() as db:
        db.add(Guest(unit_id=unit_id, name="Blocked Bob", kind="denied"))
        db.commit()
    hits = client.get("/api/search?q=blocked").json()["results"]
    hit = next(h for h in hits if h["type"] == "guest")
    assert hit["denied"] is True
    assert hit["authorized"] is False
    assert "DENIED" in hit["sublabel"]


def test_event_guest_authorized_during_event(client):
    login(client, "guard")
    unit_id, _ = _ids()
    now = localnow()
    with SessionLocal() as db:
        from opengate.models import Event
        event = Event(unit_id=unit_id, name="BBQ", valid_from=now - timedelta(hours=1),
                      valid_until=now + timedelta(hours=5))
        db.add(event)
        db.flush()
        guest = Guest(unit_id=unit_id, event_id=event.id, name="Party Paula", kind="event")
        db.add(guest)
        db.commit()
        guest_id = guest.id
    hits = client.get("/api/search?q=paula").json()["results"]
    hit = next(h for h in hits if h["type"] == "guest")
    assert hit["authorized"] is True
    assert "BBQ" in hit["sublabel"]
    token = csrf(client, "/guard")
    client.post(
        "/guard/admit",
        data={"unit_id": str(unit_id), "guest_id": str(guest_id), "visitor_name": "Party Paula",
              "decision": "admitted", "_csrf": token},
    )
    with SessionLocal() as db:
        visit = db.scalar(select(Visit).where(Visit.visitor_name == "Party Paula"))
        assert visit.method == "preauthorized"


def test_notify_arrival_runs_without_error(client):
    """Admission triggers the notification background task; with no SMTP/ntfy it must fail soft."""
    login(client, "guard")
    unit_id, guests = _ids()
    token = csrf(client, "/guard")
    resp = client.post(
        "/guard/admit",
        data={
            "unit_id": unit_id,
            "guest_id": guests["Alex Smith"],
            "visitor_name": "Alex Smith",
            "decision": "admitted",
            "_csrf": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303  # background task executes inline in tests; no exception


def test_search_exposes_call_in_pin(client):
    login(client, "guard")
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        smith = db.scalar(select(User).where(User.username == "smith"))
        smith.call_in_pin = "4471"
        db.commit()
    hits = client.get("/api/search?q=oak").json()["results"]
    hit = next(h for h in hits if h.get("unit_info"))
    assert "4471" in hit["unit_info"]["call_in_pins"][0]
