#!/usr/bin/env python3
"""Export a fully static copy of the dashboard for GitHub Pages.

Runs the FastAPI app in-process (TestClient) and writes every response
the dashboard can request to JSON files under <out>/api/, plus an
index.html with STATIC_MODE injected (see static/static-mode.js).
The output directory is a strict allowlist: HTML + JS + exported JSON
only -- never the SQLite database, raw snapshots, or reports.

Usage:
    python scripts/export_static_site.py --out site \
        [--manifest state/manifest.json]

--manifest points at the data/daily state manifest so the banner can
show "data as of" from the ingestion state, not the build clock.
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AIRPORTS = ["DAM", "ALP", "DEZ", "LTK", "KAC", "PMS"]
NATURES = ["", "scheduled_service", "physical_movement",
           "marketing_codeshare", "unverified_movement"]
FIDS_DEFAULT = "start_date=2026-07-05&end_date=2026-09-09"

# Every URL shape static/index.html can fetch, with the parameter
# combinations its controls actually offer. Free-text/date filters on
# /api/flights are handled client-side from flights-all.json; archived
# FIDS free filters are disabled in static mode (see static-mode.js).
def export_urls() -> list[str]:
    urls = [
        "/api/movements/stats",
        "/api/movements/observed?limit=1",
        "/api/movements/scheduled?limit=1",
        "/api/movements/unverified?limit=1",
        "/api/historical-coverage/timeline",
        "/api/ingestion/health",
        "/api/airports",
        "/api/witness/flyitaly-damascus",
        "/api/coverage",
        "/api/quality",
        "/api/archived-fids/duplicate-candidates",
        "/api/historical-archive/captures",
        "/api/historical-archive/coverage",
        "/api/historical-archive/snapshots",
        "/api/historical-archive/comparisons",
    ]
    urls += [f"/api/movements/comparison?airport_id={a}"
             for a in ["all"] + AIRPORTS]
    urls += [f"/api/movements/daily?airport_id={a}"
             for a in ["all", "DAM", "ALP", "DEZ", "LTK", "KAC"]]
    urls += [f"/api/geo/{kind}" + (f"?record_nature={n}" if n else "")
             for kind in ("airports", "routes") for n in NATURES]
    urls += ["/api/movements/historical-2024"] + [
        f"/api/movements/historical-2024?movement_type={d}"
        for d in ("arrival", "departure")]
    urls += [f"/api/coverage/matrix?limit=100"
             + (f"&airport_id={a}" if a else "")
             + (f"&classification={c}" if c else "")
             for a in ["", "DAM", "ALP", "LTK", "DEZ", "KAC"]
             for c in ["", "verified_coverage", "commercial_schedule_only",
                       "source_checked_no_records", "unverified_data_gap",
                       "future_schedule"]]
    urls += ["/api/deduplication?limit=100"] + [
        f"/api/deduplication?limit=100&resolution={r}"
        for r in ("MERGED_VERIFIED", "AMBIGUOUS_KEPT_SEPARATE",
                  "DISTINCT_ROTATION")]
    urls += [f"/api/archived-fids/{kind}?{FIDS_DEFAULT}"
             + (f"&direction={d}" if d else "")
             for kind in ("summary", "daily", "airlines", "routes",
                          "hourly", "weekly")
             for d in ("", "arrival", "departure")]
    return urls


# Download links in static/index.html point at live API paths
# (/api/export/.../sidecar, /api/geo/*.geojson) that do not exist on
# GitHub Pages -- clicking them 404'd. Export them as real files and
# rewrite the hrefs to relative paths in the exported HTML.
DOWNLOAD_FILES = {
    "/api/export/damascus_flight_events/sidecar":
        "downloads/damascus_flight_events.metadata.json",
    "/api/export/historical_2024/sidecar":
        "downloads/historical_2024.metadata.json",
    "/api/geo/routes.geojson": "downloads/routes.geojson",
    "/api/geo/airports.geojson": "downloads/airports.geojson",
    # Separate CC BY-SA 4.0 witness file; never merged into the
    # CC BY 4.0 derived downloads above.
    "/api/witness/flyitaly-damascus":
        "downloads/flyitaly_damascus_witness.json",
}


def _sanitize(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)


def static_relpath(url: str) -> Path:
    """Mirror of staticPath() in static/static-mode.js."""
    parsed = urlparse(url)
    params = sorted(parse_qsl(parsed.query))
    suffix = "__".join(f"{_sanitize(k)}-{_sanitize(v)}" for k, v in params)
    name = parsed.path.lstrip("/") + (f"__{suffix}" if suffix else "")
    return Path(name + ".json")


def export_site(out: Path, manifest_path: Path | None = None) -> dict:
    from fastapi.testclient import TestClient
    from src.api import app

    client = TestClient(app)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    exported, failed = [], []
    for url in export_urls():
        resp = client.get(url)
        if resp.status_code != 200:
            failed.append({"url": url, "status": resp.status_code})
            continue
        dest = out / static_relpath(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        exported.append(url)

    # Full flight list, paginated at the API's 500 cap, for client-side
    # filtering (free airline/date inputs cannot be precomputed).
    flights, offset = [], 0
    while True:
        resp = client.get(f"/api/flights?limit=500&offset={offset}")
        resp.raise_for_status()
        page = resp.json()["flights"]
        flights.extend(page)
        if len(page) < 500:
            break
        offset += 500
    if not flights:
        raise RuntimeError(
            "static export aborted: zero flight records; refusing "
            "to publish an empty site that reads as no flights")
    flights_dest = out / "api" / "flights-all.json"
    flights_dest.parent.mkdir(parents=True, exist_ok=True)
    flights_dest.write_text(json.dumps(
        {"total_matching": len(flights), "flights": flights},
        ensure_ascii=False), encoding="utf-8")
    exported.append(f"/api/flights (all {len(flights)}, client-filtered)")

    for url, rel in DOWNLOAD_FILES.items():
        resp = client.get(url)
        if resp.status_code != 200:
            failed.append({"url": url, "status": resp.status_code})
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(resp.content)
        exported.append(url)

    exported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # Never stamp export time as data freshness: without a state
    # manifest the data age is unknown and the banner must say so
    # (a stale baseline otherwise looks freshly captured).
    data_as_of = None
    snapshot_generated_at = None
    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        snapshot_generated_at = manifest.get("generated_at")
        if "last_successful_capture_at" in manifest:
            # Current manifests: freshness is the last successful live
            # capture, NOT when the snapshot was packed. A publish run
            # whose sources all failed still packs a snapshot; using
            # generated_at there would call stale data fresh and
            # suppress the stale banner. Null means unknown -- say so.
            data_as_of = manifest.get("last_successful_capture_at")
        else:
            # Legacy manifest (pre-capture-field): snapshot time is
            # the only stamp available.
            data_as_of = (manifest.get("generated_at") or manifest.get("run_date")
                          or manifest.get("created_at") or manifest.get("date"))
    digest = hashlib.sha256()
    for path in sorted(out.rglob("*.json")):
        digest.update(path.relative_to(out).as_posix().encode())
        digest.update(path.read_bytes())
    # UI assets are part of the published version: a JS/CSS-only fix
    # must change the version stamp instead of hiding behind it.
    for asset in ("index.html", "en/index.html", "static-mode.js",
                  "redesign.css", "redesign.js"):
        asset_path = ROOT / "static" / asset
        if asset_path.exists():
            digest.update(asset.encode())
            digest.update(asset_path.read_bytes())
    meta = {"exported_at": exported_at, "data_as_of": data_as_of,
            "snapshot_generated_at": snapshot_generated_at,
            "version": digest.hexdigest()[:12],
            "exported": exported, "failed": failed}
    (out / "static-meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    def render_page(source: Path, base: str, unknown_label: str) -> str:
        """One language edition of the dashboard, same snapshot.

        base is '' for the Arabic root page and '../' for en/, so the
        English page reads the identical exported JSON (one api/ tree,
        one data_as_of) and updates with every twice-daily capture in
        the same artifact. No en/api copy exists to drift.
        """
        html = source.read_text(encoding="utf-8")
        inject = ("<script>window.STATIC_MODE=true;window.STATIC_BASE="
                  + json.dumps(base)
                  + ";window.STATIC_META="
                  + json.dumps({k: meta[k] for k in
                                ("exported_at", "data_as_of", "version")})
                  + ";</script>\n  ")
        # Freshness date as static text (visible even if JS fails), not
        # only inside the STATIC_META script / JS-built banner.
        html = re.sub(r"<!--DATA_AS_OF-->.*?<!--/DATA_AS_OF-->",
                      html_lib.escape(str(data_as_of or unknown_label)),
                      html, count=1)
        html = html.replace(
            '<script src="/static/static-mode.js"></script>',
            inject + f'<script src="{base}static-mode.js"></script>', 1)
        html = html.replace('href="/static/redesign.css"',
                            f'href="{base}redesign.css"')
        html = html.replace('src="/static/redesign.js"',
                            f'src="{base}redesign.js"')
        for url, rel in DOWNLOAD_FILES.items():
            html = html.replace(f'href="{url}"',
                                f'href="{base}{rel}" download')
        return html

    (out / "index.html").write_text(
        render_page(ROOT / "static" / "index.html", "",
                    "تاريخ البيانات غير معروف"), encoding="utf-8")
    en_dir = out / "en"
    en_dir.mkdir(parents=True, exist_ok=True)
    (en_dir / "index.html").write_text(
        render_page(ROOT / "static" / "en" / "index.html", "../",
                    "data-as-of date unknown"), encoding="utf-8")
    shutil.copy(ROOT / "static" / "static-mode.js", out / "static-mode.js")
    for asset in ("redesign.css", "redesign.js"):
        shutil.copy(ROOT / "static" / asset, out / asset)
    (out / ".nojekyll").write_text("", encoding="utf-8")

    meta["site_bytes"] = sum(p.stat().st_size
                             for p in out.rglob("*") if p.is_file())
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="site")
    parser.add_argument("--manifest", default=None,
                        help="data/daily state manifest.json for data-as-of")
    args = parser.parse_args()
    meta = export_site(Path(args.out),
                       Path(args.manifest) if args.manifest else None)
    print(f"exported {len(meta['exported'])} responses, "
          f"{len(meta['failed'])} failed, site {meta['site_bytes']} bytes, "
          f"data as of {meta['data_as_of']}")
    for failure in meta["failed"]:
        print(f"  FAILED {failure['status']} {failure['url']}")
    return 1 if meta["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
