"""Mobile drawer nav + resident test-notification endpoint."""

import opengate.notifications as notif
from opengate.db import SessionLocal
from opengate.models import User
from sqlalchemy import select
from tests.conftest import csrf, login


def test_resident_page_has_hamburger_and_drawer_items(client):
    login(client, "smith")
    html = client.get("/resident").text
    assert 'id="nav-toggle"' in html, "hamburger button must exist for mobile"
    assert 'id="nav-backdrop"' in html
    assert "nav-toggle" in html and "nav-open" in html, "toggle JS must be wired"
    # every nav item visible in the vertical drawer — nothing hidden behind scrolling
    for label in ("Home", "Account", "My Contacts", "Temporary Visitors", "Access History", "Additional Residents"):
        assert label in html


def test_guard_and_admin_get_mobile_drawer_nav(client):
    login(client, "guard")
    html = client.get("/guard").text
    assert "sidebar mobile-only" in html, "guard nav must render as mobile drawer markup"
    assert "Scan pass" in html and "Daily log" in html

    login(client, "admin")
    html = client.get("/admin").text
    assert "sidebar mobile-only" in html
    assert "Pass types" in html and "Settings" in html


def test_login_page_has_no_hamburger(client):
    html = client.get("/login").text
    assert 'id="nav-toggle"' not in html, "no nav before authentication"


def test_resident_bottom_tabbar(client):
    login(client, "smith")
    html = client.get("/resident").text
    assert 'class="tabbar"' in html, "residents get a bottom tab bar on mobile"
    for label in ("Home", "Add Visitor", "Alerts", "Menu"):
        assert label in html
    assert 'href="/resident/visitors/temporary"' in html, "Add Visitor goes straight to the add form"
    assert 'href="/resident/notifications"' in html
    assert 'id="tabbar-menu"' in html, "Menu tab opens the drawer"
    script = html.split("<script>")[-1]
    assert "tabbar-menu" in script, "Menu tab must be wired into the drawer toggle"


def test_no_tabbar_for_guard_admin_or_anonymous(client):
    assert 'class="tabbar"' not in client.get("/login").text
    login(client, "guard")
    assert 'class="tabbar"' not in client.get("/guard").text, "tab bar is resident-only for now"
    login(client, "admin")
    assert 'class="tabbar"' not in client.get("/admin").text


def test_test_notification_fires_push_and_email(client, monkeypatch):
    login(client, "smith")
    with SessionLocal() as db:
        smith = db.scalar(select(User).where(User.username == "smith"))
        smith.notify_email = True
        db.commit()
    calls = {"push": [], "email": []}
    monkeypatch.setattr(notif, "send_webpush", lambda *a, **kw: calls["push"].append(a) or 2)
    monkeypatch.setattr(notif, "send_email", lambda *a: calls["email"].append(a) or True)
    token = csrf(client, "/resident/account")
    resp = client.post("/resident/account/test-notification", data={"_csrf": token}, follow_redirects=False)
    assert resp.status_code == 303
    assert len(calls["push"]) == 1, "exactly one push batch for the resident"
    assert "test alert" in calls["push"][0][1].lower()
    assert len(calls["email"]) == 1
    assert calls["email"][0][0] == "smith@example.com"


def test_test_notification_without_email_optin_skips_email(client, monkeypatch):
    login(client, "smith")
    with SessionLocal() as db:
        smith = db.scalar(select(User).where(User.username == "smith"))
        smith.notify_email = False
        db.commit()
    monkeypatch.setattr(notif, "send_webpush", lambda *a, **kw: 0)
    sent = []
    monkeypatch.setattr(notif, "send_email", lambda *a: sent.append(a) or True)
    token = csrf(client, "/resident/account")
    resp = client.post("/resident/account/test-notification", data={"_csrf": token}, follow_redirects=True)
    assert resp.status_code == 200
    assert not sent, "no email when the resident hasn't opted in"
    assert "no push devices registered" in resp.text, "flash should guide the resident to enable push"


def test_test_notification_requires_auth_and_csrf(client):
    assert client.post("/resident/account/test-notification", follow_redirects=False).status_code in (303, 401, 403)
    login(client, "smith")
    assert client.post("/resident/account/test-notification", data={"_csrf": "wrong"}, follow_redirects=False).status_code in (400, 403)


def test_account_page_warns_samsung_internet_users(client):
    login(client, "smith")
    html = client.get("/resident/account").text
    assert "SamsungBrowser" in html and "Chrome" in html
