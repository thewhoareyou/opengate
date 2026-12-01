"""Admin interface: units, users, pass types, blasts, reports, CSV exports."""

from opengate.db import SessionLocal
from opengate.models import Blast, PassType, Unit, User
from sqlalchemy import select
from tests.conftest import csrf, login


def test_create_unit(client):
    login(client, "admin")
    token = csrf(client, "/admin/units")
    client.post("/admin/units/add", data={"label": "303 Birch Ave", "_csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(Unit).where(Unit.label == "303 Birch Ave")) is not None


def test_duplicate_unit_rejected(client):
    login(client, "admin")
    token = csrf(client, "/admin/units")
    client.post("/admin/units/add", data={"label": "101 Oak Ln", "_csrf": token})
    with SessionLocal() as db:
        count = len(db.scalars(select(Unit).where(Unit.label == "101 Oak Ln")).all())
        assert count == 1


def test_edit_unit_details(client):
    login(client, "admin")
    token = csrf(client, "/admin/units")
    with SessionLocal() as db:
        unit_id = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln")).id
    client.post(
        f"/admin/units/{unit_id}/edit",
        data={
            "label": "101 Oak Ln",
            "directions": "First left after gate",
            "secret_word": "opal",
            "health_info": "",
            "emergency_contact": "Pat 555-0199",
            "active": "yes",
            "_csrf": token,
        },
    )
    with SessionLocal() as db:
        unit = db.get(Unit, unit_id)
        assert unit.secret_word == "opal"
        assert unit.directions == "First left after gate"


def test_create_resident_user_generates_password(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    with SessionLocal() as db:
        unit_id = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln")).id
    resp = client.post(
        "/admin/users/add",
        data={
            "username": "newbie",
            "display_name": "New Resident",
            "role": "resident",
            "unit_id": unit_id,
            "email": "new@example.com",
            "_csrf": token,
        },
        follow_redirects=True,
    )
    assert "Save this password now" in resp.text
    with SessionLocal() as db:
        newbie = db.scalar(select(User).where(User.username == "newbie"))
        assert newbie is not None
        assert newbie.role == "resident"
        assert newbie.unit_id == unit_id


def test_resident_requires_unit(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    client.post(
        "/admin/users/add",
        data={"username": "orphan", "display_name": "No Unit", "role": "resident", "_csrf": token},
    )
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == "orphan")) is None


def test_duplicate_username_rejected(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    client.post(
        "/admin/users/add",
        data={"username": "smith", "display_name": "Copycat", "role": "guard", "_csrf": token},
    )
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.username == "smith")).all()) == 1


def test_admin_cannot_disable_self(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    with SessionLocal() as db:
        admin_id = db.scalar(select(User).where(User.username == "admin")).id
    client.post(f"/admin/users/{admin_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(User, admin_id).active is True


def test_pass_type_creation(client):
    login(client, "admin")
    token = csrf(client, "/admin/pass-types")
    client.post(
        "/admin/pass-types/add",
        data={"name": "Contractor Pass", "validity_hours": 12, "pass_text": "Exit by 6PM", "_csrf": token},
    )
    with SessionLocal() as db:
        pt = db.scalar(select(PassType).where(PassType.name == "Contractor Pass"))
        assert pt.validity_hours == 12


def test_blast_records_result(client):
    login(client, "admin")
    token = csrf(client, "/admin/blasts")
    client.post(
        "/admin/blasts/send",
        data={"subject": "Pool closed", "body": "The pool is closed Tuesday.", "audience": "residents", "_csrf": token},
    )
    with SessionLocal() as db:
        blast = db.scalar(select(Blast))
        assert blast.subject == "Pool closed"
        # smith has email but SMTP is disabled in tests, so nothing is deliverable
        # (send_email returns False when disabled) — either way a Blast row must exist.
        assert blast.recipient_count + blast.failed_count >= 1


def test_csv_exports(client):
    login(client, "admin")
    for path, header in [
        ("/admin/export/visits.csv", "timestamp,visitor,unit"),
        ("/admin/export/guests.csv", "unit,guest,kind"),
        ("/admin/export/directory.csv", "unit,resident,email"),
    ]:
        resp = client.get(path)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        assert resp.text.splitlines()[0].startswith(header)


def test_reports_page_renders(client):
    login(client, "admin")
    resp = client.get("/admin/reports")
    assert resp.status_code == 200
    assert "last 30 days" in resp.text


def test_admin_dashboard_renders(client):
    login(client, "admin")
    resp = client.get("/admin")
    assert resp.status_code == 200
    assert "Units" in resp.text


def test_csv_export_guard_forbidden(client):
    login(client, "guard")
    assert client.get("/admin/export/visits.csv").status_code == 403


def test_pass_type_toggle_disables(client):
    login(client, "admin")
    token = csrf(client, "/admin/pass-types")
    with SessionLocal() as db:
        from opengate.models import PassType
        pt = db.scalar(select(PassType))
        pt_id = pt.id
    client.post(f"/admin/pass-types/{pt_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        from opengate.models import PassType
        assert db.get(PassType, pt_id).active is False
    client.post(f"/admin/pass-types/{pt_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        from opengate.models import PassType
        assert db.get(PassType, pt_id).active is True


def test_reset_password_generates_new_temp_password(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    with SessionLocal() as db:
        target = db.scalar(select(User).where(User.username == "smith"))
        old_hash = target.password_hash
        target_id = target.id
    resp = client.post(f"/admin/users/{target_id}/reset-password", data={"_csrf": token}, follow_redirects=True)
    assert resp.status_code == 200
    with SessionLocal() as db:
        target = db.get(User, target_id)
        assert target.password_hash != old_hash, "password must be rotated"
    # the generated one-time password is shown once on the users page
    assert "smith" in resp.text


def test_toggle_user_disable_enable(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    with SessionLocal() as db:
        target_id = db.scalar(select(User).where(User.username == "lee")).id
    client.post(f"/admin/users/{target_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(User, target_id).active is False
    # disabled user cannot log in
    c2 = client
    page = c2.get("/login")
    t2 = csrf(client, "/login")
    resp = c2.post("/login", data={"username": "lee", "password": "test-password-123", "_csrf": t2}, follow_redirects=False)
    assert resp.status_code == 401
    client.post(f"/admin/users/{target_id}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(User, target_id).active is True
