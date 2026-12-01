"""Test fixtures: isolated database, seeded community, logged-in clients."""

import os
import re
import tempfile

# Environment MUST be set before any opengate import (settings read at import time).
_TMPDIR = tempfile.mkdtemp(prefix="opengate-test-")
os.environ["OPENGATE_DB_PATH"] = os.path.join(_TMPDIR, "test.db")
os.environ["OPENGATE_DEV_MODE"] = "1"
os.environ["OPENGATE_COMMUNITY_NAME"] = "Test Community"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from opengate.db import Base, SessionLocal, engine, localnow  # noqa: E402
from opengate.main import app  # noqa: E402
from opengate.models import (  # noqa: E402
    GUEST_PERMANENT,
    GUEST_TEMPORARY,
    ROLE_ADMIN,
    ROLE_GUARD,
    ROLE_RESIDENT,
    Guest,
    PassType,
    Unit,
    User,
    Vehicle,
)
from opengate.security import hash_password  # noqa: E402

from datetime import timedelta  # noqa: E402

PASSWORD = "test-password-123"

CSRF_RE = re.compile(r'name="_csrf" value="([^"]+)"')


def csrf_from(html: str) -> str:
    match = CSRF_RE.search(html)
    assert match, "no csrf token found in page"
    return match.group(1)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def fresh_db(client):
    # every test starts anonymous and with a clean, freshly-seeded database
    client.cookies.clear()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    now = localnow()
    with SessionLocal() as db:
        u1 = Unit(label="101 Oak Ln", directions="First left.")
        u2 = Unit(label="102 Oak Ln")
        db.add_all([u1, u2])
        db.flush()
        db.add_all([
            User(username="admin", password_hash=hash_password(PASSWORD),
                 display_name="Admin", role=ROLE_ADMIN, email="admin@example.com"),
            User(username="guard", password_hash=hash_password(PASSWORD),
                 display_name="Gary Guard", role=ROLE_GUARD),
            User(username="smith", password_hash=hash_password(PASSWORD),
                 display_name="Pat Smith", role=ROLE_RESIDENT, unit_id=u1.id, email="smith@example.com"),
            User(username="lee", password_hash=hash_password(PASSWORD),
                 display_name="Jordan Lee", role=ROLE_RESIDENT, unit_id=u2.id),
        ])
        db.flush()
        db.add(PassType(name="Guest Pass", validity_hours=24, pass_text="Display on dashboard."))
        db.add_all([
            Guest(unit_id=u1.id, name="Alex Smith", kind=GUEST_PERMANENT),
            Guest(unit_id=u1.id, name="Sam Carter", kind=GUEST_TEMPORARY,
                  valid_from=now - timedelta(hours=1), valid_until=now + timedelta(days=1)),
            Guest(unit_id=u1.id, name="Expired Eddie", kind=GUEST_TEMPORARY,
                  valid_from=now - timedelta(days=2), valid_until=now - timedelta(days=1)),
            Guest(unit_id=u2.id, name="Lee Visitor", kind=GUEST_PERMANENT),
        ])
        db.add(Vehicle(unit_id=u1.id, plate="ABC123", description="Silver Honda", decal="D-1"))
        db.commit()
    yield


def login(client: TestClient, username: str, password: str = PASSWORD) -> TestClient:
    page = client.get("/login")
    token = csrf_from(page.text)
    resp = client.post(
        "/login",
        data={"username": username, "password": password, "_csrf": token, "next": "/"},
        follow_redirects=False,
    )
    assert resp.status_code == 303, f"login failed for {username}: {resp.status_code}"
    return client


def csrf(client: TestClient, url: str) -> str:
    return csrf_from(client.get(url).text)
