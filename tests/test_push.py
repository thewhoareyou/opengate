"""Web Push: key stability, subscription lifecycle, send path, pruning, wiring."""

import json

import opengate.notifications as notif
from opengate.db import SessionLocal
from opengate.models import Guest, PushSubscription, Unit, User, Visit
from sqlalchemy import select
from tests.conftest import csrf, login


def test_public_key_stable_and_wellformed(client):
    login(client, "smith")
    k1 = client.get("/api/push/public-key").json()["publicKey"]
    k2 = client.get("/api/push/public-key").json()["publicKey"]
    assert k1 == k2, "VAPID keypair must be stable — rotation invalidates subscriptions"
    assert len(k1) == 87, "uncompressed P-256 point in urlsafe b64 is 87 chars"


def test_public_key_requires_login(client):
    assert client.get("/api/push/public-key", follow_redirects=False).status_code in (303, 401, 403)


def _subscribe(client, endpoint="https://push.example.com/sub1"):
    token = csrf(client, "/resident/account")
    return client.post(
        "/api/push/subscribe",
        json={"endpoint": endpoint, "keys": {"p256dh": "BP" + "x" * 85, "auth": "abc123"}, "csrf": token},
    )


def test_subscribe_and_unsubscribe(client):
    login(client, "smith")
    assert _subscribe(client).json()["ok"] is True
    with SessionLocal() as db:
        sub = db.scalar(select(PushSubscription))
        assert sub is not None
        assert sub.endpoint == "https://push.example.com/sub1"
        smith_id = db.scalar(select(User).where(User.username == "smith")).id
        assert sub.user_id == smith_id
    token = csrf(client, "/resident/account")
    client.post("/api/push/unsubscribe", json={"endpoint": "https://push.example.com/sub1", "keys": {}, "csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(PushSubscription)) is None


def test_subscribe_requires_csrf(client):
    login(client, "smith")
    resp = client.post(
        "/api/push/subscribe",
        json={"endpoint": "https://push.example.com/sub1", "keys": {"p256dh": "x", "auth": "y"}, "csrf": "wrong"},
    )
    assert resp.status_code == 403


def test_unsubscribe_cannot_remove_others(client):
    login(client, "smith")
    _subscribe(client)
    client.cookies.clear()
    login(client, "lee")
    token = csrf(client, "/resident/account")
    client.post("/api/push/unsubscribe", json={"endpoint": "https://push.example.com/sub1", "keys": {}, "csrf": token})
    with SessionLocal() as db:
        assert db.scalar(select(PushSubscription)) is not None, "lee must not delete smith's subscription"


def test_send_webpush_counts_and_prunes(client, monkeypatch):
    calls = []
    import pywebpush

    class FakeResponse:
        status_code = 410

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, **kwargs):
        calls.append(subscription_info["endpoint"])
        # regression guard: pywebpush defaults to TTL 0 ("deliver now or discard"),
        # which silently drops pushes to dozing phones — sends must override it
        assert kwargs.get("ttl", 0) >= 300, "push TTL must allow brief unreachability"
        assert kwargs.get("headers", {}).get("Urgency") == "high", "gate alerts are time-critical"
        if "dead" in subscription_info["endpoint"]:
            raise pywebpush.WebPushException("gone", response=FakeResponse())

    # webpush is imported from the pywebpush module at call time inside
    # send_webpush, so patching the module attribute is sufficient
    monkeypatch.setattr(pywebpush, "webpush", fake_webpush)

    login(client, "smith")
    _subscribe(client, "https://push.example.com/live")
    _subscribe(client, "https://push.example.com/dead")
    with SessionLocal() as db:
        smith_id = db.scalar(select(User).where(User.username == "smith")).id

    sent = notif.send_webpush(smith_id, "Test", "Body")
    assert sent == 1, f"only the live subscription should succeed; got {sent} (calls: {calls})"
    with SessionLocal() as db:
        endpoints = [s.endpoint for s in db.scalars(select(PushSubscription)).all()]
        assert "https://push.example.com/dead" not in endpoints, "410 subscriptions must be pruned"
        assert "https://push.example.com/live" in endpoints


def test_notify_arrival_sends_push(client, monkeypatch):
    pushes = []
    monkeypatch.setattr(notif, "send_webpush", lambda *a, **kw: pushes.append(a) or 1)
    monkeypatch.setattr(notif, "send_email", lambda *a: True)
    monkeypatch.setattr(notif, "send_ntfy", lambda *a: True)
    with SessionLocal() as db:
        unit = db.scalar(select(Unit).where(Unit.label == "101 Oak Ln"))
        v = Visit(unit_id=unit.id, decision="admitted", method="preauthorized", visitor_name="Test Visitor")
        db.add(v)
        db.commit()
        visit_id = v.id
    notif.notify_arrival(visit_id)
    assert len(pushes) >= 1, "arrival must attempt webpush for unit residents"
    assert "Test Visitor" in pushes[0][2]


def test_service_worker_served_at_root(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    assert "push" in resp.text
    assert "no-cache" in resp.headers.get("cache-control", ""), "sw.js itself must never be cached stale"


def test_sw_has_no_caching(client):
    """Regression guard: the service worker must never implement response caching."""
    sw = client.get("/sw.js").text
    assert "caches.open" not in sw and "cache.add" not in sw


def test_vapid_key_passed_as_vapid_object(client, monkeypatch):
    """Regression: webpush() crashes on raw PEM bytes — it falls through to
    Vapid.from_string() which calls .encode() on them. The key must arrive as
    a Vapid instance, which pywebpush uses directly. Mocks in the other tests
    replace webpush entirely, so they can't see this contract."""
    from py_vapid import Vapid01

    login(client, "smith")
    assert _subscribe(client).json()["ok"] is True
    captured = {}

    def spy_webpush(**kwargs):
        captured.update(kwargs)
        return None

    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", spy_webpush)
    # send_webpush imports webpush inside the function — patch at source module
    monkeypatch.setattr("pywebpush.webpush", spy_webpush)
    with SessionLocal() as db:
        smith_id = db.scalar(select(User).where(User.username == "smith")).id
    notif.send_webpush(smith_id, "t", "b")
    assert isinstance(captured.get("vapid_private_key"), Vapid01), (
        f"key passed as {type(captured.get('vapid_private_key'))} — pywebpush will crash on it"
    )


def test_stored_pem_roundtrips_into_signing_vapid(client):
    """The PEM material stored in the DB must load into a signing Vapid object."""
    from py_vapid import Vapid, Vapid01
    from opengate.pushkeys import get_or_create_keypair

    with SessionLocal() as db:
        priv_pem, pub_b64 = get_or_create_keypair(db)
    v = Vapid.from_pem(priv_pem)
    assert isinstance(v, Vapid01)
    assert v.sign({"sub": "mailto:x@example.com", "aud": "https://push.example.com"})


def test_push_receipt_logged_and_requires_login(client, caplog):
    import logging

    assert client.post("/api/push/receipt", json={"id": "x", "stage": "received"}, follow_redirects=False).status_code in (303, 401, 403)
    login(client, "smith")
    with caplog.at_level(logging.INFO, logger="opengate.push"):
        r = client.post("/api/push/receipt", json={"id": "abc123", "stage": "shown", "detail": "\x1b[31mevil\n"})
    assert r.json()["ok"] is True
    line = next(m for m in caplog.messages if "push receipt" in m)
    assert "id=abc123" in line and "stage=shown" in line and "\n" not in line and "\x1b" not in line


def test_sw_reports_receipts_and_payload_has_id(client, monkeypatch):
    sw = client.get("/sw.js").text
    assert "/api/push/receipt" in sw and "show-failed" in sw
    assert "notificationclose" in sw and "active-after-2s" in sw
    import pywebpush

    payloads = []
    monkeypatch.setattr(pywebpush, "webpush", lambda **kw: payloads.append(json.loads(kw["data"])))
    login(client, "smith")
    _subscribe(client)
    with SessionLocal() as db:
        smith_id = db.scalar(select(User).where(User.username == "smith")).id
    notif.send_webpush(smith_id, "t", "b")
    assert len(payloads[0]["id"]) == 12
