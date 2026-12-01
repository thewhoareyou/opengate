"""Authentication, session, CSRF, and role-based access control."""

from tests.conftest import PASSWORD, csrf, csrf_from, login


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_login_page_renders(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert 'name="username"' in resp.text


def test_unauthenticated_redirects_to_login(client):
    for url in ["/resident", "/guard", "/admin", "/api/search?q=ab"]:
        resp = client.get(url, follow_redirects=False)
        assert resp.status_code in (303, 307), url
        assert "/login" in resp.headers.get("location", ""), url


def test_login_success_redirects_by_role(client):
    login(client, "guard")
    resp = client.get("/guard")
    assert resp.status_code == 200


def test_login_wrong_password(client):
    page = client.get("/login")
    token = csrf_from(page.text)
    resp = client.post("/login", data={"username": "guard", "password": "wrong", "_csrf": token})
    assert resp.status_code == 401


def test_csrf_required_on_post(client):
    login(client, "smith")
    resp = client.post("/resident/visitors/add", data={"name": "No Token"})
    assert resp.status_code == 403


def test_csrf_wrong_token_rejected(client):
    login(client, "smith")
    resp = client.post(
        "/resident/visitors/add",
        data={"name": "Bad Token", "_csrf": "not-the-real-token"},
    )
    assert resp.status_code == 403


def test_resident_cannot_reach_guard_or_admin(client):
    login(client, "smith")
    assert client.get("/guard").status_code == 403
    assert client.get("/admin").status_code == 403


def test_guard_cannot_reach_admin_or_resident(client):
    login(client, "guard")
    assert client.get("/admin").status_code == 403
    assert client.get("/resident").status_code == 403


def test_admin_can_use_guard_interface_but_not_resident(client):
    login(client, "admin")
    assert client.get("/guard").status_code == 200
    assert client.get("/resident").status_code == 403


def test_logout(client):
    login(client, "smith")
    token = csrf(client, "/resident")
    client.post("/logout", data={"_csrf": token})
    resp = client.get("/resident", follow_redirects=False)
    assert resp.status_code in (303, 307)


def test_disabled_user_cannot_login(client):
    login(client, "admin")
    token = csrf(client, "/admin/users")
    # disable smith
    from opengate.db import SessionLocal
    from opengate.models import User as UserModel
    from sqlalchemy import select
    with SessionLocal() as db:
        smith = db.scalar(select(UserModel).where(UserModel.username == "smith"))
        smith_id = smith.id
    client.post(f"/admin/users/{smith_id}/toggle", data={"_csrf": token})
    # now smith can't log in (fresh login attempt)
    client.post("/logout", data={"_csrf": csrf(client, "/admin/users")})
    page = client.get("/login")
    resp = client.post(
        "/login",
        data={"username": "smith", "password": PASSWORD, "_csrf": csrf_from(page.text)},
    )
    assert resp.status_code == 401


def test_pwa_manifest_serves_community_name(client):
    resp = client.get("/manifest.json")
    assert resp.status_code == 200
    data = resp.json()
    assert "Test Community" in data["name"]
    assert data["display"] == "standalone"
    assert len(data["icons"]) == 2


def test_pwa_icons_exist(client):
    for path in ["/static/icons/icon-192.png", "/static/icons/icon-512.png", "/static/icons/apple-touch-icon.png"]:
        resp = client.get(path)
        assert resp.status_code == 200
        assert resp.content[:4] == b"\x89PNG", "icons must be valid PNGs"


def test_head_has_install_tags(client):
    resp = client.get("/login")
    assert 'rel="manifest"' in resp.text
    assert "apple-touch-icon" in resp.text
    assert "theme-color" in resp.text
