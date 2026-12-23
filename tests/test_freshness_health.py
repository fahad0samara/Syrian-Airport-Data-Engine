"""Regression tests for honest source freshness / ingestion health.

Previously /api/ingestion/health hardcoded overall_status="OPERATIONAL"
and stored freshness_indicator values never aged, so weeks-old data
presented as live.  These tests pin the derived behaviour: old data or
a failed latest run must never report OPERATIONAL.
"""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from src.api import app
from src.freshness import (
    assess_source,
    compute_source_freshness,
    derive_overall_status,
    sla_hours_for_source,
)

client = TestClient(app)
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def _source(source_id, *, hours_ago, source_type="official_portal",
            access_status="available", freshness_indicator="fresh"):
    last_success = None
    if hours_ago is not None:
        last_success = (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")
    source = {
        "source_id": source_id,
        "source_type": source_type,
        "access_status": access_status,
        "freshness_indicator": freshness_indicator,
        "last_successful_retrieval": last_success,
    }
    source.update(assess_source(source, now=NOW))
    return source


# --- compute_source_freshness -------------------------------------------------

def test_recent_success_is_fresh():
    assert compute_source_freshness(NOW - timedelta(hours=1), now=NOW) == "fresh"


def test_success_beyond_sla_is_stale():
    assert compute_source_freshness(NOW - timedelta(hours=72), now=NOW, sla_hours=26) == "stale"


def test_never_succeeded():
    assert compute_source_freshness(None, now=NOW) == "never_succeeded"
    assert compute_source_freshness("not-a-timestamp", now=NOW) == "never_succeeded"


def test_archival_source_never_goes_stale():
    ancient = NOW - timedelta(days=3650)
    assert compute_source_freshness(ancient, now=NOW, sla_hours=None) == "archival"


def test_sqlite_naive_timestamp_is_treated_as_utc():
    stored = (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
    assert compute_source_freshness(stored, now=NOW) == "fresh"


# --- SLA policy ---------------------------------------------------------------

def test_sla_policy_by_source_type():
    assert sla_hours_for_source("official_portal") == 26.0
    assert sla_hours_for_source("terrestrial_adsb_radar") == 26.0
    assert sla_hours_for_source("commercial_api_feed") == 26.0
    assert sla_hours_for_source("geospatial_open_data") is None
    assert sla_hours_for_source("research_aggregate") is None
    # Blocked sources carry no SLA whatever their type.
    assert sla_hours_for_source("official_portal", "blocked_paywall") is None
    # Unknown available types default to the daily SLA, never to "fresh forever".
    assert sla_hours_for_source("some_future_live_feed") == 26.0


def test_assess_source_reports_age_and_data_as_of():
    assessed = _source("damairport_official", hours_ago=100)
    assert assessed["computed_freshness"] == "stale"
    assert assessed["age_hours"] == 100.0
    assert assessed["sla_hours"] == 26.0
    assert assessed["data_as_of"] is not None


def test_assess_blocked_source():
    assessed = _source(
        "flightaware_aeroapi", hours_ago=None,
        source_type="commercial_proprietary_api",
        access_status="blocked_paywall", freshness_indicator="blocked",
    )
    assert assessed["computed_freshness"] == "blocked"
    assert assessed["age_hours"] is None
    assert assessed["data_as_of"] is None


# --- derive_overall_status: the anti-hardcoding regressions -------------------

def test_all_fresh_sources_are_operational():
    sources = [_source("a", hours_ago=1), _source("b", hours_ago=20)]
    assert derive_overall_status(sources, [{"status": "SUCCESS"}]) == "OPERATIONAL"


def test_old_data_is_never_operational():
    # Mirrors the real registry in Dec 2026: last success weeks earlier,
    # stored indicator still claiming "fresh".
    sources = [
        _source("damairport_official", hours_ago=24 * 60),
        _source("flightradar24", hours_ago=24 * 60,
                source_type="terrestrial_adsb_radar"),
    ]
    assert all(s["freshness_indicator"] == "fresh" for s in sources)
    assert derive_overall_status(sources, [{"status": "FAILED"}]) == "STALE"


def test_some_stale_sources_are_degraded():
    sources = [_source("a", hours_ago=1), _source("b", hours_ago=72)]
    assert derive_overall_status(sources, [{"status": "SUCCESS"}]) == "DEGRADED"


def test_never_succeeded_source_blocks_operational():
    sources = [_source("a", hours_ago=1), _source("b", hours_ago=None)]
    assert derive_overall_status(sources, []) == "DEGRADED"


def test_failed_latest_run_blocks_operational_even_when_fresh():
    sources = [_source("a", hours_ago=1)]
    assert derive_overall_status(sources, [{"status": "FAILED"}]) == "DEGRADED"


def test_stale_error_indicator_blocks_operational_even_when_fresh():
    sources = [_source("a", hours_ago=1, freshness_indicator="stale_error")]
    assert derive_overall_status(sources, [{"status": "SUCCESS"}]) == "DEGRADED"


def test_archival_and_blocked_sources_do_not_drag_status():
    sources = [
        _source("a", hours_ago=1),
        _source("ourairports", hours_ago=24 * 365,
                source_type="geospatial_open_data",
                freshness_indicator="authoritative_static"),
        _source("opensky_network", hours_ago=None,
                source_type="academic_adsb_archive",
                access_status="blocked_institutional",
                freshness_indicator="blocked"),
    ]
    assert derive_overall_status(sources, [{"status": "SUCCESS"}]) == "OPERATIONAL"


def test_no_sla_sources_is_unknown():
    sources = [_source("ourairports", hours_ago=10,
                       source_type="geospatial_open_data")]
    assert derive_overall_status(sources, []) == "UNKNOWN"


# --- endpoint shape / backward compatibility ----------------------------------

def test_health_endpoint_shape_and_consistency():
    res = client.get("/api/ingestion/health")
    assert res.status_code == 200
    data = res.json()

    # Pre-existing fields are preserved.
    for field in ("overall_status", "summary", "recent_runs", "sources_health"):
        assert field in data
    for source in data["sources_health"]:
        for field in ("freshness_indicator", "reliability_indicator",
                      "known_limitations"):
            assert field in source
        # New computed fields are additive.
        for field in ("computed_freshness", "age_hours", "sla_hours", "data_as_of"):
            assert field in source

    assert "latest_flight_date" in data["data_as_of"]
    assert "last_successful_retrieval" in data["data_as_of"]

    # The headline status must agree with the per-source computed values
    # in the same payload — the exact inconsistency this fix removes.
    assert data["overall_status"] == derive_overall_status(
        data["sources_health"], data["recent_runs"]
    )
    sla_sources = [s for s in data["sources_health"] if s["sla_hours"] is not None]
    if any(s["computed_freshness"] != "fresh" for s in sla_sources):
        assert data["overall_status"] != "OPERATIONAL"


# --- daily_refresh exit behaviour ---------------------------------------------

def _stub_daily_refresh(monkeypatch, sources_failed):
    import scripts.daily_refresh as daily_refresh

    monkeypatch.setattr(daily_refresh, "run_ingestion_pipeline", lambda: {
        "sources_succeeded": 3,
        "sources_failed": sources_failed,
        "total_records_fetched": 10,
    })
    monkeypatch.setattr(daily_refresh, "fetch_all", lambda: None)
    monkeypatch.setattr(daily_refresh, "load_and_normalize_all_events", lambda: (
        [], [], {"merged_verified_count": 0, "flagged_ambiguous_count": 0,
                 "split_distinct_leg_count": 0},
    ))
    monkeypatch.setattr(daily_refresh, "aggregate_daily_airport_movements", lambda events: [])
    monkeypatch.setattr(daily_refresh, "aggregate_damascus_daily_movements", lambda events: [])
    monkeypatch.setattr(daily_refresh, "load_historical_sem_series", lambda: [])
    monkeypatch.setattr(
        daily_refresh, "persist_all_to_database_and_exports",
        lambda **kwargs: {"total_canonical_events": 0},
    )
    monkeypatch.setattr(daily_refresh, "run_quality_audit", lambda **kwargs: {
        "overall_status": "PASSED", "passed_checks": 1, "total_checks": 1,
    })
    monkeypatch.setattr(
        daily_refresh, "build_historical_coverage_matrix",
        lambda: {"total_matrix_cells": 0},
    )
    monkeypatch.setattr(daily_refresh, "build_coverage_reports", lambda: None)
    return daily_refresh


def test_daily_refresh_reports_failure_when_a_source_failed(monkeypatch):
    daily_refresh = _stub_daily_refresh(monkeypatch, sources_failed=1)
    assert daily_refresh.run_daily_refresh() is False


def test_daily_refresh_reports_success_when_all_sources_succeed(monkeypatch):
    daily_refresh = _stub_daily_refresh(monkeypatch, sources_failed=0)
    assert daily_refresh.run_daily_refresh() is True
