"""ORM models. The schema mirrors what Gatekey charges $195/mo for:
units, residents, vehicles/credentials, pre-authorized guests, printed passes,
and a complete entry log.
"""

import secrets
import string
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, localnow

ROLE_ADMIN = "admin"
ROLE_GUARD = "guard"
ROLE_RESIDENT = "resident"

GUEST_PERMANENT = "permanent"  # always authorized (housekeeper, family)
GUEST_TEMPORARY = "temporary"  # authorized within a date window

PASS_ACTIVE = "active"
PASS_VOID = "void"

DECISION_ADMITTED = "admitted"
DECISION_DENIED = "denied"

# Unambiguous alphabet for human-typed pass codes (no 0/O/1/I/L).
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def new_pass_code(length: int = 8) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))


def new_username_token(length: int = 10) -> str:
    return "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(length))


class Unit(Base):
    """A household / lot / address in the community."""

    __tablename__ = "units"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(120), unique=True, index=True)  # "1042 Oak Ln" or "Unit 12B"
    directions: Mapped[Optional[str]] = mapped_column(Text)  # printed on guest passes
    secret_word: Mapped[Optional[str]] = mapped_column(String(120))  # guard verification for callers
    health_info: Mapped[Optional[str]] = mapped_column(Text)  # e.g. "elderly resident, check in"
    emergency_contact: Mapped[Optional[str]] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(default=True)

    residents: Mapped[list["User"]] = relationship(back_populates="unit")
    guests: Mapped[list["Guest"]] = relationship(back_populates="unit")
    vehicles: Mapped[list["Vehicle"]] = relationship(back_populates="unit")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), index=True)
    unit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("units.id"))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    phone: Mapped[Optional[str]] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=localnow)

    # Notification preferences (residents)
    notify_email: Mapped[bool] = mapped_column(default=True)
    ntfy_topic: Mapped[Optional[str]] = mapped_column(String(200))  # personal ntfy.sh topic
    directory_opt_out: Mapped[bool] = mapped_column(default=False)

    unit: Mapped[Optional[Unit]] = relationship(back_populates="residents")

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def is_guard(self) -> bool:
        return self.role in (ROLE_GUARD, ROLE_ADMIN)

    @property
    def is_resident(self) -> bool:
        return self.role == ROLE_RESIDENT


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    plate: Mapped[str] = mapped_column(String(20), index=True)
    description: Mapped[Optional[str]] = mapped_column(String(200))  # "Silver Honda CR-V"
    decal: Mapped[Optional[str]] = mapped_column(String(40), index=True)  # windshield decal number
    transponder: Mapped[Optional[str]] = mapped_column(String(40))  # RFID/transponder id
    active: Mapped[bool] = mapped_column(default=True)

    unit: Mapped[Unit] = relationship(back_populates="vehicles")


class Guest(Base):
    """A pre-authorized visitor on a resident's guest list."""

    __tablename__ = "guests"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    kind: Mapped[str] = mapped_column(String(20), default=GUEST_TEMPORARY)
    valid_from: Mapped[Optional[datetime]] = mapped_column()
    valid_until: Mapped[Optional[datetime]] = mapped_column()
    notes: Mapped[Optional[str]] = mapped_column(Text)  # "dog walker, has own key"
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=localnow)

    unit: Mapped[Unit] = relationship(back_populates="guests")

    def is_authorized_now(self, now: Optional[datetime] = None) -> bool:
        now = now or localnow()
        if not self.active:
            return False
        if self.kind == GUEST_PERMANENT:
            return True
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_until and now > self.valid_until:
            return False
        return True


class PassType(Base):
    """Admin-defined pass templates, e.g. 'Guest Pass', 'Contractor Pass'."""

    __tablename__ = "pass_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    validity_hours: Mapped[int] = mapped_column(default=24)
    pass_text: Mapped[Optional[str]] = mapped_column(Text)  # printed language on the pass
    active: Mapped[bool] = mapped_column(default=True)


class EntryPass(Base):
    """A printed/emailed pass with a scannable code."""

    __tablename__ = "entry_passes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, index=True, default=new_pass_code)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey("guests.id"))
    visitor_name: Mapped[str] = mapped_column(String(120))
    visitor_plate: Mapped[Optional[str]] = mapped_column(String(20))
    pass_type_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pass_types.id"))
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(default=localnow)
    expires_at: Mapped[Optional[datetime]] = mapped_column()
    status: Mapped[str] = mapped_column(String(10), default=PASS_ACTIVE)

    unit: Mapped[Unit] = relationship()
    guest: Mapped[Optional[Guest]] = relationship()
    pass_type: Mapped[Optional[PassType]] = relationship()

    def is_valid_now(self, now: Optional[datetime] = None) -> bool:
        now = now or localnow()
        if self.status != PASS_ACTIVE:
            return False
        if self.expires_at and now > self.expires_at:
            return False
        return True


class Visit(Base):
    """The entry log: every admit/deny decision at the gate."""

    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(default=localnow, index=True)
    unit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("units.id"), index=True)
    guest_id: Mapped[Optional[int]] = mapped_column(ForeignKey("guests.id"))
    pass_id: Mapped[Optional[int]] = mapped_column(ForeignKey("entry_passes.id"))
    guard_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(10))  # admitted / denied
    method: Mapped[str] = mapped_column(String(20))  # preauthorized / pass / override / manual
    visitor_name: Mapped[str] = mapped_column(String(120))
    visitor_plate: Mapped[Optional[str]] = mapped_column(String(20))
    notes: Mapped[Optional[str]] = mapped_column(Text)

    unit: Mapped[Optional[Unit]] = relationship()
    guest: Mapped[Optional[Guest]] = relationship()


Index("ix_visits_unit_ts", Visit.unit_id, Visit.ts)


class Blast(Base):
    """Record of a community-wide message blast."""

    __tablename__ = "blasts"

    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(default=localnow)
    recipient_count: Mapped[int] = mapped_column(default=0)
    failed_count: Mapped[int] = mapped_column(default=0)
