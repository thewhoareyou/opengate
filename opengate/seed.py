"""Bootstrap and demo seeding.

bootstrap_if_empty: on a brand-new database, create the first admin account with
a random password printed once to the server log. There is no other way to get
the first admin in, and the password is never stored in plaintext.

seed_demo: populate a small demo community for evaluation/testing.
"""

import logging
import secrets
from datetime import timedelta

from .db import SessionLocal, localnow
from .models import (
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
from .security import hash_password

log = logging.getLogger("opengate.seed")


def bootstrap_if_empty() -> None:
    with SessionLocal() as db:
        if db.query(User).count() > 0:
            return
        password = secrets.token_urlsafe(9)
        db.add(
            User(
                username="admin",
                password_hash=hash_password(password),
                display_name="Administrator",
                role=ROLE_ADMIN,
            )
        )
        db.commit()
        log.warning("=" * 60)
        log.warning("FIRST RUN: created admin account")
        log.warning("  username: admin")
        log.warning("  password: %s", password)
        log.warning("Log in, create your own admin account, then deactivate this one.")
        log.warning("=" * 60)


def seed_demo() -> None:
    """Populate demo data. Run: python3 -m opengate.seed"""
    with SessionLocal() as db:
        if db.query(Unit).count() > 0:
            print("Database already has data; refusing to seed demo.")
            return

        pass_types = [
            PassType(name="Guest Pass", validity_hours=24, pass_text="Display on dashboard. Valid for the named visitor only."),
            PassType(name="Contractor Pass", validity_hours=12, pass_text="Contractor access. Must exit by 6 PM."),
            PassType(name="Vendor Pass", validity_hours=8),
        ]
        db.add_all(pass_types)

        units = [Unit(label="101 Oak Ln", directions="First left after the gate, second house on the right."),
                 Unit(label="102 Oak Ln"),
                 Unit(label="205 Pine Ct", directions="Straight through the gate to the end.")]
        db.add_all(units)
        db.flush()

        residents = [
            User(username="smith", password_hash=hash_password("demo-password-1"), display_name="Pat Smith",
                 role=ROLE_RESIDENT, unit_id=units[0].id, email="smith@example.com"),
            User(username="lee", password_hash=hash_password("demo-password-1"), display_name="Jordan Lee",
                 role=ROLE_RESIDENT, unit_id=units[1].id, email="lee@example.com"),
        ]
        guards = [User(username="guard", password_hash=hash_password("demo-password-1"), display_name="Gate Guard",
                       role=ROLE_GUARD)]
        db.add_all(residents + guards)
        db.flush()

        now = localnow()
        db.add_all([
            Guest(unit_id=units[0].id, name="Alex Smith (son)", kind=GUEST_PERMANENT),
            Guest(unit_id=units[0].id, name="Maria's Cleaning", kind=GUEST_PERMANENT, notes="Tuesdays and Fridays"),
            Guest(unit_id=units[0].id, name="Sam Carter", kind=GUEST_TEMPORARY,
                  valid_from=now - timedelta(hours=2), valid_until=now + timedelta(days=2)),
            Guest(unit_id=units[1].id, name="Riley Johnson", kind=GUEST_TEMPORARY,
                  valid_from=now + timedelta(days=1), valid_until=now + timedelta(days=3)),
        ])
        db.add_all([
            Vehicle(unit_id=units[0].id, plate="ABC123", description="Silver Honda CR-V", decal="D-101"),
            Vehicle(unit_id=units[1].id, plate="XYZ789", description="Blue Tesla Model 3", decal="D-102"),
        ])
        db.commit()
        print("Demo data seeded. Logins: admin (see first-run log), smith / lee / guard with password 'demo-password-1'")


if __name__ == "__main__":
    from .db import init_db

    init_db()
    bootstrap_if_empty()
    seed_demo()
