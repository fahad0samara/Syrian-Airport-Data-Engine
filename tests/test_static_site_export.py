"""Static GitHub Pages export: mapping, allowlist, workflow shape."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from export_static_site import (  # noqa: E402
    DOWNLOAD_FILES, export_site, export_urls, static_relpath)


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
    # Freshness date must be static text, not JS-only (audit 23:27).
    assert 'id="data-as-of">البيانات حتى: 2026-12-23T03:17:00Z</p>' in html
    assert "DATA_AS_OF" not in html
    assert 'src="static-mode.js"' in html
    assert "/static/static-mode.js" not in html
    flights = json.loads((out / "api/flights-all.json").read_text())
    assert flights["total_matching"] == len(flights["flights"]) > 1000
    # Download links must resolve to exported files, never live /api
    # paths (which 404 on GitHub Pages).
    for url, rel in DOWNLOAD_FILES.items():
        assert f'href="{url}"' not in html
        assert f'href="{rel}" download' in html
        payload = json.loads((out / rel).read_text())
        assert payload
    routes = json.loads((out / "downloads/routes.geojson").read_text())
    assert routes["type"] == "FeatureCollection" and routes["features"]
    sidecar = json.loads(
        (out / "downloads/damascus_flight_events.metadata.json").read_text())
    assert sidecar["record_count"] > 1000
    assert sidecar["generation_timestamp"] > "2026-10-11"
    assert "CC BY 4.0" in sidecar["license"]
    assert "not an independent" in sidecar["source_provenance"]
    # Coverage/quality are derived from the DB at export time, so the
    # exported totals match the exported flight list, not the frozen
    # October baseline reports.
    coverage = json.loads((out / "api/coverage.json").read_text())
    # Coverage counts operating records; marketing listings are
    # reported separately and together they equal the flight list.
    assert sum(r["total_observed_records"] + r["marketing_codeshare_records"]
               for r in coverage) == flights["total_matching"]
    quality = json.loads((out / "api/quality.json").read_text())
    assert quality["total_checks"] == 10
    assert (quality["passed_checks"] + quality["failed_checks"]
            + quality["not_evaluable_checks"]) == 10
    assert quality["audit_timestamp"] > "2026-10-11"
    assert all(r["generated_at"] > "2026-10-11" for r in coverage)
    # No absolute href/src may survive the export: on a project Pages
    # site they resolve to the domain root and 404.
    assert 'href="/' not in html and 'src="/' not in html
    # English edition: same artifact, same JSON tree, no en/api copy.
    en = (out / "en" / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en" dir="ltr">' in en
    assert 'window.STATIC_BASE="../"' in en
    assert 'id="data-as-of">Data as of: 2026-12-23T03:17:00Z</p>' in en
    assert 'src="../static-mode.js"' in en
    assert 'href="../redesign.css"' in en
    assert 'src="../redesign.js"' in en
    assert not (out / "en" / "api").exists()
    assert not (out / "en" / "downloads").exists()
    for url, rel in DOWNLOAD_FILES.items():
        assert f'href="{url}"' not in en
        assert f'href="../{rel}" download' in en
    assert 'href="/' not in en and 'src="/' not in en
    # Four counts, never added up; no unique-movement claim while the
    # deduplication check can fail; twice-daily capture wording.
    for needle in ("four counts", "never added up",
                   "twice a day, at 06:17 and 18:17",
                   "not an independent source",
                   "English edition launched"):
        assert needle in en
    assert "Unique observed" not in en
    assert "fetched daily" not in en
    # Language switch + hreflang both ways.
    assert 'hreflang="en"' in html and 'id="lang-switch"' in html
    assert 'hreflang="ar"' in en and 'id="lang-switch"' in en
    assert "ثلاثة أعداد" not in html
    assert "تُجلب يومياً" not in html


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
