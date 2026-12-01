"""Notification routing: per-visitor mute, denied-list alerts, e-pass fail-soft."""

import opengate.notifications as notif
from opengate.db import SessionLocal
from opengate.models import Guest, Unit, Visit
from sqlalchemy import select


def _make_visit(visitor_name, guest=None, decision="admitted"):
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        visit = Visit(
            unit_id=unit.id,
            guest_id=guest,
            decision=decision,
            method="preauthorized",
            visitor_name=visitor_name,
        )
        db.add(visit)
        db.commit()
        return visit.id


def _capture(monkeypatch):
    calls = {"email": [], "ntfy": []}
    monkeypatch.setattr(notif, "send_email", lambda *a: calls["email"].append(a) or True)
    monkeypatch.setattr(notif, "send_ntfy", lambda *a: calls["ntfy"].append(a) or True)
    return calls


def test_normal_admission_notifies(monkeypatch):
    calls = _capture(monkeypatch)
    visit_id = _make_visit("Normal Ned")
    notif.notify_arrival(visit_id)
    assert len(calls["email"]) == 1  # smith has email + notify_email default on


def test_muted_visitor_skips_notification(monkeypatch):
    calls = _capture(monkeypatch)
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        guest = Guest(unit_id=unit.id, name="Weekly Housekeeper", kind="permanent", notify=False)
        db.add(guest)
        db.commit()
        guest_id = guest.id
    visit_id = _make_visit("Weekly Housekeeper", guest=guest_id)
    notif.notify_arrival(visit_id)
    assert calls["email"] == [], "muted visitors must not trigger notifications"


def test_denied_visitor_notifies_even_when_denied_entry(monkeypatch):
    calls = _capture(monkeypatch)
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        guest = Guest(unit_id=unit.id, name="Blocked Bob", kind="denied")
        db.add(guest)
        db.commit()
        guest_id = guest.id
    visit_id = _make_visit("Blocked Bob", guest=guest_id, decision="denied")
    notif.notify_arrival(visit_id)
    assert len(calls["email"]) == 1, "denied-list visitors notify regardless of outcome"
    assert "DENIED" in calls["email"][0][1]


def test_denied_entry_of_normal_visitor_does_not_notify(monkeypatch):
    calls = _capture(monkeypatch)
    visit_id = _make_visit("Random Denied", decision="denied")
    notif.notify_arrival(visit_id)
    assert calls["email"] == []


def test_epass_email_fails_soft_when_smtp_disabled():
    # no SMTP configured in tests — must return False, never raise
    assert notif.send_pass_email("v@example.com", "Vendor", "101 Oak Ln", "ABC12345", None) is False
