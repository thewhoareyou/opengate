"""ORM models. The schema mirrors what Gatekey charges $195/mo for:
units, residents, vehicles/credentials, pre-authorized guests, printed passes,
and a complete entry log.
"""

import secrets
import string
from datetime import datetime, time
from typing import Optional

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, localnow

ROLE_ADMIN = "admin"
ROLE_GUARD = "guard"
ROLE_RESIDENT = "resident"

GUEST_PERMANENT = "permanent"  # always authorized (housekeeper, family)
GUEST_TEMPORARY = "temporary"  # authorized within a date window
GUEST_EVENT = "event"  # attached to an event; the event's window governs
GUEST_DENIED = "denied"  # resident-set blocklist entry: never auto-authorized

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
    pets: Mapped[Optional[str]] = mapped_column(String(200))  # "2 dogs, friendly"
    resident_note: Mapped[Optional[str]] = mapped_column(Text)  # note from household to guard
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

    call_in_pin: Mapped[Optional[str]] = mapped_column(String(20))  # phone verification PIN
    must_change_password: Mapped[bool] = mapped_column(default=False)  # one-time temp passwords
    photo_filename: Mapped[Optional[str]] = mapped_column(String(200))  # resident photo for guard verification
    relation: Mapped[Optional[str]] = mapped_column(String(60))  # "spouse", "child" — additional residents
    # JSON dict of permission flags for additional residents; None = full access.
    # Keys: manage_visitors, manage_vehicles, manage_info, manage_contacts,
    #       manage_household, view_history
    permissions: Mapped[Optional[str]] = mapped_column(Text)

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

    def can(self, permission: str) -> bool:
        """Granular permission check for additional residents. None = full access."""
        if not self.permissions:
            return True
        import json

        try:
            return bool(json.loads(self.permissions).get(permission, False))
        except (ValueError, AttributeError):
            return True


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


class Event(Base):
    """A named gathering (party, barbecue) with its own guest list.

    The event carries the date/time window; guests attached to it inherit it.
    """

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    pass_type_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pass_types.id"))
    valid_from: Mapped[Optional[datetime]] = mapped_column()
    valid_until: Mapped[Optional[datetime]] = mapped_column()
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=localnow)

    unit: Mapped[Unit] = relationship()
    pass_type: Mapped[Optional["PassType"]] = relationship()
    guests: Mapped[list["Guest"]] = relationship(back_populates="event")

    def is_active_now(self, now: Optional[datetime] = None) -> bool:
        now = now or localnow()
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_until and now > self.valid_until:
            return False
        return True


class Guest(Base):
    """A visitor on a resident's list: pre-authorized, event-attached, or denied.

    Authorization composes independent constraints, all must hold:
    active, not denied, date window (temporary), event window (event guests),
    day-of-week mask, time-of-day window, and one-time use not yet consumed.
    """

    __tablename__ = "guests"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    event_id: Mapped[Optional[int]] = mapped_column(ForeignKey("events.id"), index=True)
    pass_type_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pass_types.id"))
    name: Mapped[str] = mapped_column(String(120), index=True)
    kind: Mapped[str] = mapped_column(String(20), default=GUEST_TEMPORARY)
    valid_from: Mapped[Optional[datetime]] = mapped_column()
    valid_until: Mapped[Optional[datetime]] = mapped_column()
    # time-of-day window, e.g. housekeeper admitted 08:00-12:00 only
    start_time: Mapped[Optional[time]] = mapped_column()
    end_time: Mapped[Optional[time]] = mapped_column()
    # 7 chars of '1'/'0', index 0 = Monday; None or all-ones means every day
    days_mask: Mapped[Optional[str]] = mapped_column(String(7))
    one_time: Mapped[bool] = mapped_column(default=False)  # consumed on first admission
    used_at: Mapped[Optional[datetime]] = mapped_column()
    plate: Mapped[Optional[str]] = mapped_column(String(20))
    license_number: Mapped[Optional[str]] = mapped_column(String(40))
    visitor_email: Mapped[Optional[str]] = mapped_column(String(200))  # receives e-passes
    notify: Mapped[bool] = mapped_column(default=True)  # mute recurring visitors
    # JSON list of Contact ids to notify on arrival; empty/null = household default routing
    notify_contact_ids: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=localnow)

    unit: Mapped[Unit] = relationship(back_populates="guests")
    event: Mapped[Optional[Event]] = relationship(back_populates="guests")
    pass_type: Mapped[Optional["PassType"]] = relationship()

    @property
    def is_denied(self) -> bool:
        return self.kind == GUEST_DENIED

    def _within_time_window(self, now: datetime) -> bool:
        if not self.start_time or not self.end_time:
            return True
        t = now.time()
        if self.end_time < self.start_time:  # overnight window, e.g. 20:00-06:00
            return t >= self.start_time or t <= self.end_time
        return self.start_time <= t <= self.end_time

    def _within_days(self, now: datetime) -> bool:
        if not self.days_mask or len(self.days_mask) != 7:
            return True
        return self.days_mask[now.weekday()] == "1"

    def is_authorized_now(self, now: Optional[datetime] = None) -> bool:
        now = now or localnow()
        if not self.active or self.is_denied:
            return False
        if self.one_time and self.used_at:
            return False
        if not self._within_days(now) or not self._within_time_window(now):
            return False
        if self.kind == GUEST_EVENT:
            return bool(self.event and self.event.is_active_now(now))
        if self.kind == GUEST_PERMANENT:
            return True
        # temporary
        if self.valid_from and now < self.valid_from:
            return False
        if self.valid_until and now > self.valid_until:
            return False
        return True


class Contact(Base):
    """An additional household contact method (Gatekey's "My Contacts").

    Email contacts can receive per-visitor arrival notifications; phone
    numbers are stored for guard reference (no SMS channel exists).
    """

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"), index=True)
    label: Mapped[str] = mapped_column(String(80))  # "Pat's mobile"
    kind: Mapped[str] = mapped_column(String(10), default="mobile")  # mobile / landline / email
    value: Mapped[str] = mapped_column(String(200))
    is_primary: Mapped[bool] = mapped_column(default=False)
    active: Mapped[bool] = mapped_column(default=True)

    unit: Mapped[Unit] = relationship()


class PushSubscription(Base):
    """A browser/device registered for Web Push notifications."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)  # browser push service URL
    keys_json: Mapped[str] = mapped_column(Text)  # {"p256dh": ..., "auth": ...}
    created_at: Mapped[datetime] = mapped_column(default=localnow)

    user: Mapped[User] = relationship()


class CommunitySettings(Base):
    """Single-row key/value store for community-wide feature lockdowns.

    Keys (values '1'/'0'): residents_edit_vehicles, residents_edit_visitors,
    residents_edit_info — all default to enabled when absent.
    """

    __tablename__ = "community_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), default="")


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
    visitor_license: Mapped[Optional[str]] = mapped_column(String(40))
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
    visitor_license: Mapped[Optional[str]] = mapped_column(String(40))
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
