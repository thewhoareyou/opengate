"""Public install guide, printable flyer, and the post-sign-in alerts nudge."""

from tests.conftest import login


def test_get_app_is_public_and_covers_every_platform(client):
    resp = client.get("/get-app")
    assert resp.status_code == 200
    html = resp.text
    for panel in ("ga-android-chrome", "ga-android-other", "ga-ios-safari", "ga-ios-other", "ga-installed", "ga-desktop"):
        assert f'id="{panel}"' in html
    assert "<svg" in html, "desktop visitors need a QR code to scan"
    assert "package=com.android.chrome" in html, "Samsung/other Android browsers get an Open in Chrome hand-off"
    assert "beforeinstallprompt" in html


def test_get_app_works_when_signed_in(client):
    login(client, "smith")
    assert client.get("/get-app").status_code == 200


def test_flyer_is_printable_with_qr(client):
    html = client.get("/get-app/flyer").text
    assert "<svg" in html and "window.print()" in html
    assert "/get-app" in html


def test_login_links_to_get_app(client):
    assert 'href="/get-app"' in client.get("/login").text


def test_dashboard_has_alerts_nudge(client):
    login(client, "smith")
    html = client.get("/resident").text
    assert 'id="alerts-nudge"' in html and "/resident/account#push-block" in html


def test_qr_svg_renders_inline():
    """Regression: namespaced <svg:rect> output with no viewBox renders blank in HTML."""
    from opengate.qrcodes import qr_svg

    svg = qr_svg("https://example.test/get-app")
    assert svg.startswith("<svg") and "viewBox=" in svg and "<path" in svg
    assert "svg:" not in svg
