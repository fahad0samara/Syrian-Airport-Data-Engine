"""Tests for production hardening: XSS escaping in the dashboards,
security/cache headers, gzip, and least-privilege CORS.

No payload shapes are changed by the hardening; these tests pin the
headers and the presence of escapeHtml usage in both static pages.
"""
from pathlib import Path

from fastapi.testclient import TestClient

from src.api import app

client = TestClient(app)
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
ALLOWED_ORIGIN = "http://localhost:8000"


def test_security_headers_on_api_and_dashboard():
    for path in ("/health", "/"):
        res = client.get(path)
        assert res.status_code == 200
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["referrer-policy"] == "same-origin"
        assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
        assert "object-src 'none'" in res.headers["content-security-policy"]


def test_hsts_only_over_https():
    res = client.get("/health", headers={"x-forwarded-proto": "https"})
    assert "max-age=31536000" in res.headers["strict-transport-security"]
    res = client.get("/health")
    assert "strict-transport-security" not in res.headers


def test_gzip_for_large_dashboard_but_not_small_health():
    res = client.get("/", headers={"accept-encoding": "gzip"})
    assert res.status_code == 200
    assert res.headers.get("content-encoding") == "gzip"

    res = client.get("/health", headers={"accept-encoding": "gzip"})
    assert res.status_code == 200
    assert res.headers.get("content-encoding") != "gzip"
    assert res.json() == {"status": "ok"}


def test_cache_control_policy():
    res = client.get("/static/index.html")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=3600"

    res = client.get("/")
    assert res.headers["cache-control"] == "no-cache"

    res = client.get("/health")
    assert res.headers["cache-control"] == "no-store"

    res = client.get("/api/airports")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=60"


def test_cors_allows_get_preflight_from_allowed_origin():
    res = client.options(
        "/api/airports",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    allow_methods = res.headers["access-control-allow-methods"]
    assert "GET" in allow_methods
    assert "POST" not in allow_methods
    assert "DELETE" not in allow_methods


def test_cors_rejects_write_preflight():
    res = client.options(
        "/api/airports",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )
    # Read-only API: write preflights must not be granted.
    assert res.status_code == 400
    assert "POST" not in res.headers.get("access-control-allow-methods", "")


def test_cors_no_wildcard_and_no_credentials():
    res = client.get("/api/airports", headers={"Origin": ALLOWED_ORIGIN})
    assert res.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert res.headers.get("access-control-allow-credentials") != "true"


def test_escape_html_defined_and_used_in_dashboard():
    # The legacy air_traffic_monitor.html was deleted (misleading
    # titles/claims); it must not come back.
    assert not (STATIC_DIR / "air_traffic_monitor.html").exists()
    for name in ("index.html",):
        html = (STATIC_DIR / name).read_text(encoding="utf-8")
        if name == "index.html":
            html += (STATIC_DIR / "redesign.js").read_text(encoding="utf-8")
        assert "function escapeHtml(value)" in html, name
        # Definition plus many call sites wrapping dynamic values.
        assert html.count("escapeHtml(") > 10, name
        # The classic unescaped error-message injection must be gone.
        assert "${err.message}" not in html, name


def test_index_escapes_external_fields_and_validates_portal_url():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8") + (STATIC_DIR / "redesign.js").read_text(encoding="utf-8")
    assert "escapeHtml(f.airline_name" in html
    assert "escapeHtml(f.flight_number)" in html
    assert "function safeHttpUrl(value)" in html
    assert "safeHttpUrl(a.official_portal_url)" in html
    assert "'<a href=\"' + a.official_portal_url" not in html
