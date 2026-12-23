"""Static GitHub Pages export: mapping, allowlist, workflow shape."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from export_static_site import export_site, export_urls, static_relpath  # noqa: E402


def test_static_relpath_mirrors_js_mapping():
    assert static_relpath("/api/airports") == Path("api/airports.json")
    assert static_relpath(
        "/api/movements/daily?airport_id=DAM") == Path(
        "api/movements/daily__airport_id-DAM.json")
    # Query params sorted regardless of order (JS sorts keys too).
    a = static_relpath("/api/coverage/matrix?limit=100&airport_id=ALP")
    b = static_relpath("/api/coverage/matrix?airport_id=ALP&limit=100")
    assert a == b


def test_export_urls_cover_dashboard_controls():
    urls = export_urls()
    assert len(urls) == len(set(urls)) >= 90
    for needle in ("/api/geo/routes?record_nature=physical_movement",
                   "/api/movements/daily?airport_id=all",
                   "/api/archived-fids/summary?start_date=2026-07-05"
                   "&end_date=2026-09-09&direction=arrival"):
        assert needle in urls


def test_export_site_allowlist_and_banner_meta(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"created_at": "2026-12-23T03:17:00Z"}))
    out = tmp_path / "site"
    meta = export_site(out, manifest)
    assert meta["failed"] == []
    assert meta["data_as_of"] == "2026-12-23T03:17:00Z"
    assert meta["site_bytes"] < 20_000_000
    # Strict allowlist: no database/raw ever published.
    assert not list(out.rglob("*.db"))
    assert not list(out.rglob("*.sqlite*"))
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "window.STATIC_MODE=true" in html
    assert 'src="static-mode.js"' in html
    assert "/static/static-mode.js" not in html
    flights = json.loads((out / "api/flights-all.json").read_text())
    assert flights["total_matching"] == len(flights["flights"]) > 1000


def test_live_dashboard_static_mode_inert_by_default():
    html = (ROOT / "static/index.html").read_text(encoding="utf-8")
    assert "STATIC_MODE=true" not in html
    js = (ROOT / "static/static-mode.js").read_text(encoding="utf-8")
    assert "if (!window.STATIC_MODE) return;" in js


def test_pages_workflows_split_permissions_no_gh_pages():
    daily = (ROOT / "docs/workflows/daily-refresh.yml").read_text()
    pages = (ROOT / "docs/workflows/pages.yml").read_text()
    for text in (daily, pages):
        assert "actions/deploy-pages@" in text
        assert "actions/upload-pages-artifact@" in text
        assert "pages: write" in text and "id-token: write" in text
        assert "gh-pages" not in text.replace("no `gh-pages`", "")
    # Daily build: same verified bundle, only after publish + push.
    assert "needs: [fetch, push-state]" in daily
    assert "publish_completed == 'true'" in daily
    assert "state-bundle-${{ github.run_id }}" in daily
