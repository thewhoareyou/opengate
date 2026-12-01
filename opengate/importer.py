"""CSV import for migrating resident data off Gatekey (or spreadsheets).

Expected columns (header row required, case-insensitive, order irrelevant):
    unit, name, email, phone, username

- `unit` and `name` are required per row; the rest optional.
- Missing units are created automatically.
- Missing usernames are derived from the name; collisions get a numeric suffix.
- Every created account gets a random temporary password, returned to the admin
  exactly once in the import result.
- Rows whose username already exists are skipped, never overwritten.
"""

import csv
import io
import re
import secrets
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ROLE_RESIDENT, Unit, User
from .security import hash_password


@dataclass
class ImportResult:
    created_units: int = 0
    created_users: list[dict] = field(default_factory=list)  # username, name, temp password
    skipped: list[str] = field(default_factory=list)  # human-readable reasons
    errors: list[str] = field(default_factory=list)


def _username_from_name(name: str) -> str:
    base = re.sub(r"[^a-z0-9]", "", name.lower().replace(" ", "."))[:20]
    return base or secrets.token_hex(4)


def import_residents_csv(db: Session, content: bytes) -> ImportResult:
    result = ImportResult()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        result.errors.append("File is not valid UTF-8 text")
        return result

    reader = csv.DictReader(io.StringIO(text))
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    if "unit" not in headers or "name" not in headers:
        result.errors.append("CSV must have at least 'unit' and 'name' columns")
        return result

    for lineno, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        unit_label, name = row.get("unit", ""), row.get("name", "")
        if not unit_label or not name:
            result.skipped.append(f"line {lineno}: missing unit or name")
            continue

        unit = db.scalar(select(Unit).where(Unit.label == unit_label))
        if not unit:
            unit = Unit(label=unit_label)
            db.add(unit)
            db.flush()
            result.created_units += 1

        username = row.get("username", "").lower() or _username_from_name(name)
        candidate = username
        suffix = 2
        while db.scalar(select(User).where(User.username == candidate)):
            if row.get("username"):
                # explicit username collision: skip rather than rename
                candidate = None
                break
            candidate = f"{username}{suffix}"
            suffix += 1
        if candidate is None:
            result.skipped.append(f"line {lineno}: username {username} already exists")
            continue

        password = secrets.token_urlsafe(9)
        db.add(
            User(
                username=candidate,
                password_hash=hash_password(password),
                display_name=name,
                role=ROLE_RESIDENT,
                unit_id=unit.id,
                email=row.get("email") or None,
                phone=row.get("phone") or None,
            )
        )
        result.created_users.append({"username": candidate, "name": name, "password": password, "unit": unit_label})

    db.commit()
    return result
