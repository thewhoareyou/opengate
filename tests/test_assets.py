"""Cache-busting asset versioning: URLs carry content hashes, files still serve."""

import re

from opengate.templating import asset


def test_asset_url_has_content_hash():
    url = asset("app.css")
    assert re.fullmatch(r"/static/app\.css\?v=[0-9a-f]{10}", url), url


def test_asset_hash_is_content_addressed():
    # Same content -> same version, so identical deploys don't churn caches.
    assert asset("app.css") == asset("app.css")
    assert asset("guard.js") != asset("app.css")


def test_rendered_pages_use_versioned_assets(client):
    html = client.get("/login").text
    m = re.search(r'href="(/static/app\.css\?v=[0-9a-f]{10})"', html)
    assert m, "login page must reference a versioned stylesheet"
    resp = client.get(m.group(1))
    assert resp.status_code == 200
    assert "text/css" in resp.headers["content-type"]


def test_versioned_js_serves(client):
    login_html = client.get("/login").text  # warm the memoized versions
    del login_html
    resp = client.get(f"/static/guard.js?v={asset('guard.js').split('v=')[1]}")
    assert resp.status_code == 200


def test_manifest_uncached_with_versioned_icons(client):
    resp = client.get("/manifest.json")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"
    body = resp.json()
    for icon in body["icons"]:
        assert re.search(r"\?v=[0-9a-f]{10}$", icon["src"]), icon["src"]


def test_service_worker_uncached(client):
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"
