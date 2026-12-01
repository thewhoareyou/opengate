"""Tests for the audit-gap features: e-pass sending, visitor editing, forced
password change, previous visitors, contacts + routing, household permissions,
photos, and community lockdowns."""

import io
import json
import re

import opengate.notifications as notif
from opengate.db import SessionLocal
from opengate.models import Contact, EntryPass, Guest, Unit, User, Vehicle
from sqlalchemy import select
from tests.conftest import csrf, csrf_from, login


def _unit_id(label="101 Oak Ln"):
    with SessionLocal() as db:
        return db.scalar(select(Unit).where(Unit.label == label)).id


def _guest_id(name):
    with SessionLocal() as db:
        return db.scalar(select(Guest).where(Guest.name == name)).id


# ---------- e-pass sending (#3) ----------

def test_send_pass_requires_visitor_email(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/permanent")
    gid = _guest_id("Alex Smith")  # no visitor_email in seed
    client.post(f"/resident/visitors/{gid}/send-pass", data={"_csrf": token}, follow_redirects=True)
    with SessionLocal() as db:
        assert db.scalar(select(EntryPass).where(EntryPass.guest_id == gid)) is None


def test_send_pass_creates_pass_and_reports_code_when_email_unconfigured(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/permanent")
    with SessionLocal() as db:
        g = db.scalar(select(Guest).where(Guest.name == "Alex Smith"))
        g.visitor_email = "alex@example.com"
        db.commit()
        gid = g.id
    resp = client.post(f"/resident/visitors/{gid}/send-pass", data={"_csrf": token}, follow_redirects=True)
    assert resp.status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(EntryPass).where(EntryPass.guest_id == gid))
        assert p is not None and p.visitor_name == "Alex Smith"
        assert p.code in resp.text, "no SMTP in tests — resident must see the code to share manually"


def test_send_pass_denied_visitor_rejected(client):
    login(client, "smith")
    token = csrf(client, "/resident/visitors/denied")
    client.post("/resident/visitors/add", data={"kind": "denied", "name": "Bad Bob", "_csrf": token})
    gid = _guest_id("Bad Bob")
    token = csrf(client, "/resident/visitors/denied")
    client.post(f"/resident/visitors/{gid}/send-pass", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(EntryPass).where(EntryPass.guest_id == gid)) is None


# ---------- visitor editing (#4) ----------

def test_edit_visitor_in_place(client):
    login(client, "smith")
    gid = _guest_id("Alex Smith")
    token = csrf(client, f"/resident/visitors/{gid}/edit")
    client.post(
        f"/resident/visitors/{gid}/edit",
        data={
            "name": "Alex Smith-Jones", "plate": "xyz999", "notes": "son — new car",
            "start_time": "08:00", "end_time": "20:00", "_csrf": token,
        },
    )
    with SessionLocal() as db:
        g = db.get(Guest, gid)
        assert g.name == "Alex Smith-Jones"
        assert g.plate == "XYZ999"
        assert g.notes == "son — new car"
        assert g.start_time is not None


def test_edit_visitor_form_prefilled(client):
    login(client, "smith")
    gid = _guest_id("Sam Carter")
    resp = client.get(f"/resident/visitors/{gid}/edit")
    assert resp.status_code == 200
    assert 'value="Sam Carter"' in resp.text


def test_cannot_edit_other_units_visitor(client):
    login(client, "lee")
    gid = _guest_id("Alex Smith")
    token = csrf(client, "/resident/visitors/permanent")
    client.post(f"/resident/visitors/{gid}/edit", data={"name": "Hijacked", "_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, gid).name == "Alex Smith"


# ---------- forced password change (#6) ----------

def _create_user_and_get_password(client, username="newbie"):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    with SessionLocal() as db:
        unit_id = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln")).id
    resp = client.post(
        "/admin/users/add",
        data={"username": username, "display_name": "New Person", "role": "resident",
              "unit_id": str(unit_id), "_csrf": token},
        follow_redirects=True,
    )
    m = re.search(r'password <code[^>]*>([^<]+)</code>', resp.text)
    assert m, f"no generated password found in users page: {resp.text[:500]}"
    return m.group(1)


def test_generated_password_forces_change(client):
    password = _create_user_and_get_password(client)
    client.cookies.clear()
    login(client, "newbie", password=password)
    # any normal page redirects to the password change form
    resp = client.get("/resident", follow_redirects=False)
    assert resp.status_code == 303 and "/change-password" in resp.headers["location"]
    # change it
    page = client.get("/change-password")
    token = csrf_from(page.text)
    client.post("/change-password", data={"new_password": "my-own-password-9", "_csrf": token})
    # now normal access works
    resp = client.get("/resident", follow_redirects=False)
    assert resp.status_code == 200
    # old generated password no longer works
    client.cookies.clear()
    page = client.get("/login")
    token = csrf_from(page.text)
    resp = client.post("/login", data={"username": "newbie", "password": password, "_csrf": token})
    assert resp.status_code == 401


def test_seeded_users_not_forced(client):
    login(client, "smith")
    resp = client.get("/resident", follow_redirects=False)
    assert resp.status_code == 200


# ---------- previous visitors (#7a) ----------

def test_previous_visitors_lists_expired_and_used(client):
    login(client, "smith")
    resp = client.get("/resident/visitors/previous")
    assert resp.status_code == 200
    assert "Expired Eddie" in resp.text, "expired temporary visitors must appear"
    assert "Alex Smith" not in resp.text, "active permanent visitors must not appear"


# ---------- contacts (#7b) ----------

def test_contacts_crud(client):
    login(client, "smith")
    token = csrf(client, "/resident/contacts")
    client.post("/resident/contacts/add",
                data={"label": "Pat mobile", "kind": "mobile", "value": "555-0100", "is_primary": "on", "_csrf": token})
    client.post("/resident/contacts/add",
                data={"label": "Pat email", "kind": "email", "value": "pat@example.com", "_csrf": token})
    with SessionLocal() as db:
        contacts = db.scalars(select(Contact)).all()
        assert len(contacts) == 2
        primary = [c for c in contacts if c.is_primary]
        assert len(primary) == 1 and primary[0].label == "Pat mobile"
        cid = contacts[0].id
    token = csrf(client, "/resident/contacts")
    client.post(f"/resident/contacts/{cid}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Contact, cid).active is False


def test_contact_routing_overrides_default_notification(client, monkeypatch):
    calls = {"email": []}
    monkeypatch.setattr(notif, "send_email", lambda *a: calls["email"].append(a) or True)
    monkeypatch.setattr(notif, "send_ntfy", lambda *a: True)
    login(client, "smith")
    token = csrf(client, "/resident/contacts")
    client.post("/resident/contacts/add",
                data={"label": "House email", "kind": "email", "value": "house@example.com", "_csrf": token})
    with SessionLocal() as db:
        contact = db.scalar(select(Contact).where(Contact.kind == "email"))
        guest = db.scalar(select(Guest).where(Guest.name == "Alex Smith"))
        guest.notify_contact_ids = json.dumps([contact.id])
        unit_id = guest.unit_id
        db.commit()
        guest_id = guest.id
        from opengate.models import Visit
        v = Visit(unit_id=unit_id, guest_id=guest_id, decision="admitted", method="preauthorized", visitor_name="Alex Smith")
        db.add(v)
        db.commit()
        visit_id = v.id
    notif.notify_arrival(visit_id)
    assert len(calls["email"]) == 1
    assert calls["email"][0][0] == "house@example.com", "routed contact must receive it, not the default resident email"


# ---------- additional residents + permissions (#7c) ----------

def test_household_add_member_and_permission_enforcement(client):
    login(client, "smith")
    token = csrf(client, "/resident/household")
    resp = client.post(
        "/resident/household/add",
        data={"username": "alexsmith", "display_name": "Alex Smith", "relation": "son",
              "perm_view_history": "on", "_csrf": token},  # manage_visitors deliberately absent
        follow_redirects=True,
    )
    assert resp.status_code == 200
    m = re.search(r'<strong>([A-Za-z0-9_-]{10,})</strong>', resp.text)
    assert m, "one-time password must be shown"
    member_password = m.group(1)
    with SessionLocal() as db:
        member = db.scalar(select(User).where(User.username == "alexsmith"))
        assert member.relation == "son"
        assert member.can("view_history") is True
        assert member.can("manage_visitors") is False
        assert member.must_change_password is True

    # log in as the member, get through forced password change, then test enforcement
    client.cookies.clear()
    login(client, "alexsmith", password=member_password)
    token = csrf_from(client.get("/change-password").text)
    client.post("/change-password", data={"new_password": "alex-pass-123", "_csrf": token})
    # member without manage_visitors gets 403 on visitor add
    token = csrf(client, "/resident/visitors/temporary")
    resp = client.post("/resident/visitors/add",
                       data={"kind": "temporary", "name": "Sneaky Pete", "_csrf": token})
    assert resp.status_code == 403
    with SessionLocal() as db:
        assert db.scalar(select(Guest).where(Guest.name == "Sneaky Pete")) is None
    # but can view history (permitted)
    assert client.get("/resident/history").status_code == 200


def test_full_permission_users_unaffected(client):
    """Residents with null permissions (existing accounts) keep full access."""
    login(client, "smith")
    token = csrf(client, "/resident/visitors/temporary")
    resp = client.post("/resident/visitors/add",
                       data={"kind": "temporary", "name": "Allowed Alice", "_csrf": token}, follow_redirects=False)
    assert resp.status_code == 303
    with SessionLocal() as db:
        assert db.scalar(select(Guest).where(Guest.name == "Allowed Alice")) is not None


def test_household_toggle_deactivates_member(client):
    login(client, "smith")
    token = csrf(client, "/resident/household")
    client.post("/resident/household/add",
                data={"username": "kid", "display_name": "Kid Smith", "_csrf": token})
    with SessionLocal() as db:
        mid = db.scalar(select(User).where(User.username == "kid")).id
    client.post(f"/resident/household/{mid}/toggle", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(User, mid).active is False


# ---------- photos (#7d) ----------

def _tiny_png() -> bytes:
    # 1x1 transparent PNG
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )


def test_photo_upload_and_guard_access(client):
    login(client, "smith")
    token = csrf(client, "/resident/account")
    resp = client.post(
        "/resident/account/photo",
        data={"_csrf": token},
        files={"photo": ("me.png", io.BytesIO(_tiny_png()), "image/png")},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with SessionLocal() as db:
        smith = db.scalar(select(User).where(User.username == "smith"))
        assert smith.photo_filename
        smith_id = smith.id
    # self can view
    assert client.get(f"/photos/{smith_id}").status_code == 200
    # guard can view
    client.cookies.clear()
    login(client, "guard")
    assert client.get(f"/photos/{smith_id}").status_code == 200
    # search result carries the photo url
    hits = client.get("/api/search?q=smith").json()["results"]
    res = next((h for h in hits if h["type"] == "resident"), None)
    assert res and res["photo_url"] == f"/photos/{smith_id}"


def test_photo_rejects_bad_type(client):
    login(client, "smith")
    token = csrf(client, "/resident/account")
    client.post(
        "/resident/account/photo",
        data={"_csrf": token},
        files={"photo": ("evil.txt", io.BytesIO(b"not an image"), "text/plain")},
    )
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == "smith")).photo_filename is None


# ---------- community lockdowns (#7e) ----------

def test_lockdown_blocks_vehicle_add(client):
    login(client, "admin")
    token = csrf(client, "/admin/settings")
    # uncheck vehicles, keep others checked
    client.post("/admin/settings",
                data={"residents_edit_visitors": "on", "residents_edit_info": "on", "_csrf": token})
    client.cookies.clear()
    login(client, "smith")
    token = csrf(client, "/resident/vehicles")
    client.post("/resident/vehicles/add", data={"plate": "NOPE123", "_csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(Vehicle).where(Vehicle.plate == "NOPE123")) is None
    # page shows the Gatekey-style notice and hides the form
    resp = client.get("/resident/vehicles")
    assert "disabled by your community" in resp.text


def test_lockdown_blocks_visitor_add_but_allows_delete(client):
    login(client, "admin")
    token = csrf(client, "/admin/settings")
    client.post("/admin/settings",
                data={"residents_edit_vehicles": "on", "residents_edit_info": "on", "_csrf": token})
    client.cookies.clear()
    login(client, "smith")
    token = csrf(client, "/resident/visitors/temporary")
    client.post("/resident/visitors/add", data={"kind": "temporary", "name": "Blocked Betty", "_csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(Guest).where(Guest.name == "Blocked Betty")) is None
    # delete still works — residents can always clean up their own list
    gid = _guest_id("Alex Smith")
    token = csrf(client, "/resident/visitors/permanent")
    client.post(f"/resident/visitors/{gid}/delete", data={"_csrf": token})
    with SessionLocal() as db:
        assert db.get(Guest, gid) is None


def test_lockdown_default_is_enabled(client):
    login(client, "smith")
    resp = client.get("/resident/vehicles")
    assert "disabled by your community" not in resp.text
