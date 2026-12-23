"""Regression tests for the first scheduled-ingestion trial run
(GitHub Actions run 51254309921):

1. Publish died with "table flight_events has no column named
   estimated_dep_time" — the tracked baseline DB predates the
   estimated_* columns the aggregator INSERT references, and nothing
   ran the column migrations on the daily path.
2. Official portals DAM/ALP/DEZ returned HTTP 404 on
   /api/flights.php (portals migrated to gaca.gov.sy); failures must
   be classified endpoint_gone, not generic errors.
3. A portal returning 200 with 0 flights (KAC) was counted as a
   success; it is EMPTY.
"""
import sqlite3
import urllib.error

import pytest

from src.adapters.base import classify_fetch_error
from src.aggregator import persist_all_to_database_and_exports
from src.database import ensure_column_migrations, init_db


def _event(**kw):
    base = {
        "event_id": "trial_event_01", "airport_id": "DAM",
        "source": "damairport_official", "source_record_id": "r1",
        "movement_type": "arrival", "airport_iata": "DAM",
        "airport_icao": "OSDI", "connected_airport_iata": "AMM",
        "connected_airport_icao": "OJAI",
        "connected_airport_name": "Queen Alia International",
        "connected_country": "Jordan", "connected_city": "Amman",
        "route_type": "international", "airline_name": "Royal Jordanian",
        "airline_iata": "RJ", "airline_icao": "RJA",
        "flight_number": "RJ435", "flight_date": "2026-10-09",
        "local_operational_date": "2026-10-09",
        "flight_status": "landed",
        "scheduled_dep_time": "2026-10-09T03:30:00Z",
        "estimated_dep_time": "2026-10-09T03:35:00Z",
        "actual_dep_time": None,
        "scheduled_arr_time": "2026-10-09T04:40:00Z",
        "estimated_arr_time": None, "actual_arr_time": None,
        "raw_scheduled_dep_time": "2026-10-09 06:30",
        "raw_estimated_dep_time": "2026-10-09 06:35",
        "raw_actual_dep_time": None,
        "raw_scheduled_arr_time": "2026-10-09 07:40",
        "raw_estimated_arr_time": None, "raw_actual_arr_time": None,
        "aircraft_model": None, "aircraft_registration": None,
        "aircraft_icao24": None, "record_nature": "scheduled_service",
        "operating_flight_number": "RJ435", "operating_carrier": "RJ",
        "observed_or_derived": "observed", "quality_flags": "clean",
        "normalization_version": "2.0", "raw_json": "{}",
    }
    base.update(kw)
    return base


@pytest.fixture()
def baseline_db(tmp_path, monkeypatch):
    """Temp DB downgraded to the tracked baseline schema (no
    estimated_* / validity_* columns)."""
    test_db = tmp_path / "baseline.db"
    for mod in ("src.aggregator", "src.database", "src.config"):
        monkeypatch.setattr(f"{mod}.DB_PATH", test_db)
    monkeypatch.setattr("src.aggregator.PROCESSED_DATA_DIR", tmp_path / "processed")
    monkeypatch.setattr("src.aggregator.REPORTS_DIR", tmp_path / "reports")
    init_db(drop_existing=True)
    conn = sqlite3.connect(test_db)
    for col in ("estimated_dep_time", "estimated_arr_time",
                "raw_estimated_dep_time", "raw_estimated_arr_time"):
        conn.execute(f"ALTER TABLE flight_events DROP COLUMN {col}")
    for col in ("validity_status", "retraction_reason", "superseded_by"):
        conn.execute(f"ALTER TABLE event_evidence DROP COLUMN {col}")
    conn.commit()
    conn.close()
    return test_db


def test_publish_works_on_baseline_schema(baseline_db):
    summary = persist_all_to_database_and_exports([_event()], [], [], [], [])
    assert summary["total_canonical_events"] >= 1
    conn = sqlite3.connect(baseline_db)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(flight_events)")]
    assert "estimated_dep_time" in cols
    row = conn.execute(
        "SELECT estimated_dep_time FROM flight_events WHERE event_id='trial_event_01'"
    ).fetchone()
    assert row[0] == "2026-10-09T03:35:00Z"
    conn.close()
    # Idempotent: a second publish adds nothing and still works.
    persist_all_to_database_and_exports([_event()], [], [], [], [])


def test_ensure_column_migrations_idempotent(baseline_db):
    conn = sqlite3.connect(baseline_db)
    added = ensure_column_migrations(conn)
    assert "flight_events.estimated_dep_time" in added
    assert "event_evidence.validity_status" in added
    assert ensure_column_migrations(conn) == []
    conn.close()


def test_classify_fetch_error():
    assert classify_fetch_error(404) == "endpoint_gone"
    assert classify_fetch_error(418) == "blocked"
    assert classify_fetch_error(403) == "blocked"
    assert classify_fetch_error(500) == "http_error"
    assert classify_fetch_error(0, "Name or service not known") == "unreachable"


def test_fetch_all_portal_404_and_empty_classified(monkeypatch):
    import scripts.fetch_all_syrian_airports as fa

    def fake_fetch(url, timeout, user_agent="Mozilla/5.0"):
        if "qamishli" in url:
            return {"flights": []}
        raise urllib.error.URLError("Name or service not known")

    def fake_urlopen(req, timeout=None):
        # GACA pages: DAM 404 (endpoint gone), ALP/DEZ unreachable.
        if req.full_url.endswith("/dam"):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(fa, "_fetch_json", fake_fetch)
    monkeypatch.setattr(fa.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fa, "save_payload", lambda fn, data: None)
    monkeypatch.setattr(fa, "save_html_snapshot", lambda html, airport: None)
    # AviationStack is never queried by fetch_all (ingestion only).
    monkeypatch.setattr(fa, "FR24_AIRPORT_CODES", [])
    summary = fa.fetch_all()
    cats = {f["source"]: f["error_category"] for f in summary["failures"]}
    assert cats["gaca_fr24_dam"] == "endpoint_gone"
    assert cats["gaca_fr24_alp"] == "unreachable"
    assert summary["sources_empty"] == 1  # KAC 200/0 flights, not success
    assert summary["sources_succeeded"] == 0
    assert summary["sources_failed"] == 3
