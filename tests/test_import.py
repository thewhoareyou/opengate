"""CSV import: migration path off Gatekey."""

import io

from opengate.db import SessionLocal
from opengate.models import Unit, User
from sqlalchemy import select
from tests.conftest import csrf, login


def _upload(client, csv_text: str):
    login(client, "admin")
    token = csrf(client, "/admin/import")
    return client.post(
        "/admin/import",
        files={"file": ("residents.csv", io.BytesIO(csv_text.encode()), "text/csv")},
        data={"_csrf": token},
    )


def test_import_creates_units_and_users():
    csv_text = "unit,name,email,phone\n201 Elm St,Alexa Doe,alexa@example.com,555-1\n201 Elm St,Bob Doe,bob@example.com,\n"
    with SessionLocal() as db:
        pass  # ensure fixture seeded
    result = _upload_with_client(csv_text)
    assert "201 Elm St" in result.text
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "201 Elm St"))
        assert unit is not None
        users = db.scalars(select(User).where(User.unit_id == unit.id)).all()
        assert len(users) == 2
        names = {u.display_name for u in users}
        assert names == {"Alexa Doe", "Bob Doe"}


def _upload_with_client(csv_text):
    # small helper because fixtures inject client per-test
    from fastapi.testclient import TestClient
    from opengate.main import app
    with TestClient(app) as c:
        return _upload(c, csv_text)


def test_import_skips_existing_usernames(client):
    csv_text = "unit,name,username\n101 Oak Ln,Copycat Smith,smith\n"
    resp = _upload(client, csv_text)
    assert "skipped" in resp.text.lower() or "Skipped" in resp.text
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.username == "smith")).all()) == 1


def test_import_requires_unit_and_name_columns(client):
    resp = _upload(client, "foo,bar\n1,2\n")
    assert "must have at least" in resp.text


def test_import_shows_passwords_once(client):
    resp = _upload(client, "unit,name\n301 Pine Ct,Temporary Tim\n")
    assert "Save these passwords now" in resp.text
    assert "Temporary Tim" in resp.text


def test_import_page_requires_admin(client):
    login(client, "guard")
    assert client.get("/admin/import").status_code == 403
