"""Hourly 2026-12-24 12:27 combined fixes (A1-A3).

A1: GACA source_registry rows seeded operationally (INSERT OR IGNORE).
A2: AviationStack per-source freshness SLA 50h (quota-planned cadence).
A3: licensed raw payloads excluded from the public data/daily snapshot.
"""

import hashlib
import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.database import ensure_source_registry_rows
from src.freshness import assess_source, sla_hours_for_source

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "data_state", ROOT / "scripts" / "data_state.py"
)
data_state = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("data_state", data_state)
_spec.loader.exec_module(data_state)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
T0 = datetime(2026, 12, 24, 15, 17, tzinfo=timezone.utc)


# --- A1 -------------------------------------------------------------------

def _registry_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE source_registry (
            source_id TEXT PRIMARY KEY, provider_name TEXT NOT NULL,
            source_type TEXT NOT NULL, scope TEXT NOT NULL,
            supported_airports TEXT NOT NULL, date_ranges_covered TEXT,
            data_nature TEXT NOT NULL, source_url TEXT, data_type TEXT NOT NULL,
            licensing TEXT NOT NULL, access_status TEXT NOT NULL,
            verification_status TEXT NOT NULL, last_successful_retrieval TIMESTAMP,
            last_available_event_timestamp TEXT, authentication_restrictions TEXT,
            known_limitations TEXT, freshness_indicator TEXT,
            reliability_indicator TEXT, notes TEXT,
            last_checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    return conn


def test_gaca_rows_seeded_when_missing():
    conn = _registry_conn()
    inserted = ensure_source_registry_rows(conn)
    assert inserted == ["gaca_fr24_dam", "gaca_fr24_alp", "gaca_fr24_dez"]
    rows = conn.execute(
        "SELECT source_type, freshness_indicator, last_successful_retrieval "
        "FROM source_registry ORDER BY source_id"
    ).fetchall()
    assert rows == [("republished_commercial_feed", "never_succeeded", None)] * 3


def test_gaca_seed_preserves_existing_freshness_and_is_idempotent():
    conn = _registry_conn()
    ensure_source_registry_rows(conn)
    conn.execute(
        "UPDATE source_registry SET last_successful_retrieval='2026-12-24 03:17:00',"
        " freshness_indicator='fresh' WHERE source_id='gaca_fr24_dam'"
    )
    conn.commit()
    assert ensure_source_registry_rows(conn) == []
    row = conn.execute(
        "SELECT last_successful_retrieval, freshness_indicator FROM source_registry"
        " WHERE source_id='gaca_fr24_dam'"
    ).fetchone()
    assert row == ("2026-12-24 03:17:00", "fresh")
    assert conn.execute("SELECT COUNT(*) FROM source_registry").fetchone()[0] == 3


def test_gaca_seed_skips_missing_table():
    assert ensure_source_registry_rows(sqlite3.connect(":memory:")) == []


# --- A2 -------------------------------------------------------------------

def _assessed(source_id, source_type, hours_ago):
    source = {
        "source_id": source_id,
        "source_type": source_type,
        "access_status": "available",
        "freshness_indicator": "fresh",
        "last_successful_retrieval": (NOW - timedelta(hours=hours_ago)).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
    }
    source.update(assess_source(source, now=NOW))
    return source


def test_aviationstack_sla_is_50h_not_26h():
    assert sla_hours_for_source(
        "commercial_api_feed", "available", "aviationstack_live"
    ) == 50.0
    # Type-level SLA unchanged for any other commercial feed.
    assert sla_hours_for_source("commercial_api_feed") == 26.0
    # Blocked still wins over the override.
    assert sla_hours_for_source(
        "commercial_api_feed", "blocked_paywall", "aviationstack_live"
    ) is None


def test_aviationstack_planned_two_day_gap_is_fresh_then_stale():
    assert _assessed("aviationstack_live", "commercial_api_feed", 49)[
        "computed_freshness"
    ] == "fresh"
    assert _assessed("aviationstack_live", "commercial_api_feed", 51)[
        "computed_freshness"
    ] == "stale"


def test_daily_sources_keep_26h_sla():
    for source_id, source_type in [
        ("gaca_fr24_dam", "republished_commercial_feed"),
        ("flightradar24", "terrestrial_adsb_radar"),
    ]:
        assessed = _assessed(source_id, source_type, 30)
        assert assessed["sla_hours"] == 26.0
        assert assessed["computed_freshness"] == "stale"


# --- A3 -------------------------------------------------------------------

LICENSED = [
    "flightradar24_dam_arrivals_raw.json",
    "aviationstack_dam_departures_raw.json",
    "gaca_fr24_dam_flights_raw.json",
    "damairport_official_flights_raw.json",
    "alpairport_official_flights_raw.json",
]


def _work_tree(base: Path) -> Path:
    (base / "data" / "processed").mkdir(parents=True)
    (base / "data" / "raw").mkdir(parents=True)
    conn = sqlite3.connect(base / "data" / "damascus_airport.db")
    for table in ("flight_events", "event_evidence", "ingestion_runs"):
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        conn.execute(f"INSERT INTO {table} VALUES (1)")
    conn.commit()
    conn.close()
    (base / "data" / "processed" / "events.csv").write_text("id\n1\n")
    (base / "data" / "raw" / "wayback_cdx_cache.json").write_text("{}")
    for name in LICENSED:
        (base / "data" / "raw" / name).write_text('{"licensed": true}')
    return base


def test_snapshot_excludes_licensed_raw_keeps_rest(tmp_path):
    work = _work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(
        state, work, run_id="1", code_sha="x", generated_at=T0
    )
    paths = {f["path"] for f in manifest["files"]}
    for name in LICENSED:
        assert f"data/raw/{name}" not in paths
        assert not (state / "state" / "data" / "raw" / name).exists()
    assert "data/raw/wayback_cdx_cache.json" in paths
    assert "data/damascus_airport.db" in paths


def test_old_manifest_with_licensed_raw_transitions_cleanly(tmp_path):
    """Pre-exclusion state (licensed raw in manifest) must restore and
    then snapshot without the licensed files -- no shrink refusal."""
    work = _work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(
        state, work, run_id="1", code_sha="x", generated_at=T0
    )
    # Simulate a pre-exclusion manifest: add a licensed raw file back.
    legacy = state / "state" / "data" / "raw" / "gaca_fr24_dam_flights_raw.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text('{"licensed": true}')
    manifest["files"].append(
        {
            "path": "data/raw/gaca_fr24_dam_flights_raw.json",
            "sha256": hashlib.sha256(legacy.read_bytes()).hexdigest(),
            "size": legacy.stat().st_size,
        }
    )
    (state / "state" / "manifest.json").write_text(json.dumps(manifest))

    work2 = _work_tree(tmp_path / "work2")
    assert data_state.restore(state, work2) == "restored"
    manifest2 = data_state.snapshot(
        state, work2, run_id="2", code_sha="y",
        generated_at=T0 + timedelta(days=1),
    )
    paths = {f["path"] for f in manifest2["files"]}
    assert "data/raw/gaca_fr24_dam_flights_raw.json" not in paths
    assert not legacy.exists()


def test_is_licensed_raw_patterns():
    for name in LICENSED:
        assert data_state.is_licensed_raw(f"data/raw/{name}")
    assert not data_state.is_licensed_raw("data/raw/wayback_cdx_cache.json")
    assert not data_state.is_licensed_raw("data/processed/events.csv")
    assert not data_state.is_licensed_raw("data/raw/snapshots/x_raw.json")


def test_gaca_seed_skips_legacy_registry_schema():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE source_registry (source_id TEXT PRIMARY KEY, name TEXT)"
    )
    assert ensure_source_registry_rows(conn) == []
