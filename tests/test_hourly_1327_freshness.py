"""Hourly 13:27 audit: snapshot time must not pose as data freshness.

A publish run whose live sources all fail still packs a state
snapshot (publish_completed stays true so backfill/state progress
is preserved). Before this fix the manifest's generated_at -- the
packing time -- was the site banner's "data as of", so repeated
failed captures would keep the banner fresh forever and suppress
the stale warning. The manifest now carries
last_successful_capture_at (latest successful live-source
retrieval from source_registry) and the static export uses it.
"""
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

_spec = importlib.util.spec_from_file_location(
    "data_state_1327", ROOT / "scripts" / "data_state.py")
data_state = importlib.util.module_from_spec(_spec)
sys.modules["data_state_1327"] = data_state
_spec.loader.exec_module(data_state)

from export_static_site import export_site  # noqa: E402

T_SNAP = datetime(2026, 12, 24, 15, 17, tzinfo=timezone.utc)


def make_work(base: Path, registry_rows) -> Path:
    (base / "data" / "processed").mkdir(parents=True)
    conn = sqlite3.connect(base / "data" / "damascus_airport.db")
    for table in ("flight_events", "event_evidence", "ingestion_runs"):
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        conn.execute(f"INSERT INTO {table} VALUES (1)")
    conn.execute(
        "CREATE TABLE source_registry (source_id TEXT, source_type TEXT, "
        "access_status TEXT, last_successful_retrieval TEXT)")
    conn.executemany("INSERT INTO source_registry VALUES (?,?,?,?)",
                     registry_rows)
    conn.commit()
    conn.close()
    (base / "data" / "processed" / "events.csv").write_text(
        "id\n1\n", encoding="utf-8")
    return base


def test_manifest_carries_last_live_capture_not_packing_time(tmp_path):
    work = make_work(tmp_path / "work", [
        # Latest real live capture: yesterday evening.
        ("gaca_fr24_dam", "republished_commercial_feed", "available",
         "2026-12-23T20:50:59+00:00"),
        ("flightradar24", "commercial_api_feed", "available",
         "2026-12-23 15:17:00"),  # naive SQLite format = UTC
        # Archival seed stamped at packing time must not count.
        ("ourairports", "geospatial_open_data", "available",
         "2026-12-24T15:17:00+00:00"),
        # Blocked source must not count either.
        ("blocked_feed", "commercial_api_feed", "blocked_paywall",
         "2026-12-24T15:00:00+00:00"),
        # Future / unparseable stamps are ignored, never freshness.
        ("gaca_fr24_alp", "republished_commercial_feed", "available",
         "2027-01-01T00:00:00+00:00"),
        ("gaca_fr24_dez", "republished_commercial_feed", "available",
         "not-a-date"),
    ])
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(
        state, work, run_id="1", code_sha="x", generated_at=T_SNAP)
    assert manifest["generated_at"] == T_SNAP.isoformat()
    assert manifest["last_successful_capture_at"] == \
        "2026-12-23T20:50:59+00:00"
    on_disk = json.loads((state / "state" / "manifest.json").read_text())
    assert on_disk["last_successful_capture_at"] == \
        "2026-12-23T20:50:59+00:00"


def test_manifest_capture_unknown_without_live_success(tmp_path):
    work = make_work(tmp_path / "work", [
        ("gaca_fr24_dam", "republished_commercial_feed", "available", None),
    ])
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(
        state, work, run_id="1", code_sha="x", generated_at=T_SNAP)
    assert manifest["last_successful_capture_at"] is None


def test_export_banner_uses_capture_time_not_snapshot_time(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "generated_at": "2026-12-24T15:17:00+00:00",
        "last_successful_capture_at": "2026-12-23T20:50:59+00:00",
    }))
    out = tmp_path / "site"
    meta = export_site(out, manifest)
    assert meta["data_as_of"] == "2026-12-23T20:50:59+00:00"
    assert meta["snapshot_generated_at"] == "2026-12-24T15:17:00+00:00"
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "البيانات حتى: 2026-12-23T20:50:59+00:00" in html
    assert "البيانات حتى: 2026-12-24T15:17:00+00:00" not in html


def test_export_unknown_capture_never_falls_back_to_packing_time(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "generated_at": "2026-12-24T15:17:00+00:00",
        "last_successful_capture_at": None,
    }))
    out = tmp_path / "site"
    meta = export_site(out, manifest)
    assert meta["data_as_of"] is None
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "تاريخ البيانات غير معروف" in html
