"""Partner review 2026-12-24: of 2,258 captured records only ~240 were
actually observed and the rest mostly scheduled, yet the headline
merged them and days were labelled ``complete_verified``.

These tests pin the separation: stats expose the nature split at the
top level and per airport, misleading "verified" names are gone, the
observed endpoint is canonical, legacy daily coverage labels are
restated honestly at read time, and the homepage renders observed /
scheduled / unverified as separate numbers and stacked bars.
"""
from pathlib import Path

from fastapi.testclient import TestClient

from src.api import app
from src.database import get_connection

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_stats_separate_observed_from_scheduled():
    stats = client.get("/api/movements/stats").json()
    by_nature = stats["record_nature_breakdown"]
    assert set(by_nature) == {
        "physical_movement", "scheduled_service",
        "unverified_movement", "marketing_codeshare"}
    assert sum(by_nature.values()) == stats["total_record_count"]
    assert stats["observed_physical_movement_count"] == \
        by_nature["physical_movement"]
    assert stats["scheduled_service_count"] == \
        by_nature["scheduled_service"]
    assert stats["unverified_movement_count"] == \
        by_nature["unverified_movement"]
    assert stats["marketing_codeshare_count"] == \
        by_nature["marketing_codeshare"]
    assert stats["operating_record_count"] == \
        stats["total_record_count"] - stats["marketing_codeshare_count"]
    # The observed minority must not be presented as the total.
    assert stats["observed_physical_movement_count"] < \
        stats["scheduled_service_count"]
    assert "total_verified_flights" not in stats
    assert "total_verified_flights" in stats["deprecated_metrics"]


def test_stats_per_airport_split_sums_to_totals():
    stats = client.get("/api/movements/stats").json()
    rows = stats["airport_events_breakdown"]
    assert rows
    for row in rows:
        assert (row["observed_physical_movement_count"]
                + row["scheduled_service_count"]
                + row["unverified_movement_count"]
                + row["marketing_codeshare_count"]) == row["cnt"]
    assert sum(r["observed_physical_movement_count"] for r in rows) == \
        stats["observed_physical_movement_count"]
    assert sum(r["scheduled_service_count"] for r in rows) == \
        stats["scheduled_service_count"]


def test_observed_endpoint_canonical_verified_deprecated_alias():
    observed = client.get("/api/movements/observed?limit=1").json()
    legacy = client.get("/api/movements/verified?limit=1").json()
    assert observed["total"] == legacy["total"] > 0
    assert observed["canonical_endpoint"] == "/api/movements/observed"
    assert "/api/movements/verified" in observed["deprecated_aliases"]
    stats = client.get("/api/movements/stats").json()
    assert observed["total"] == stats["observed_physical_movement_count"]


def test_daily_legacy_complete_verified_label_is_restated():
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO daily_airport_movements (airport_id, flight_date,"
            " arrival_count, departure_count, completed_movements,"
            " scheduled_movements, total_movements, landed_count,"
            " departed_count, cancelled_count, diverted_count,"
            " scheduled_count, active_count, domestic_count,"
            " international_count, unique_aircraft_count,"
            " unique_airlines_count, source_id, coverage_status)"
            " VALUES ('DAM', '2026-01-01', 5, 0, 0, 5, 5, 0, 0, 0, 0,"
            " 5, 0, 0, 5, 0, 2, 'test', 'complete_verified')")
        conn.commit()
    try:
        rows = client.get(
            "/api/movements/daily?airport_id=DAM&start_date=2026-01-01&end_date=2026-01-01").json()["daily_movements"]
        assert len(rows) == 1
        # Five scheduled arrivals prove neither completeness nor
        # verification: only that one direction is present.
        assert rows[0]["coverage_status"] == "single_direction_only"
    finally:
        with get_connection() as conn:
            conn.execute(
                "DELETE FROM daily_airport_movements"
                " WHERE airport_id = 'DAM'"
                " AND flight_date = '2026-01-01'")
            conn.commit()


def test_daily_response_never_claims_complete_verified():
    body = client.get("/api/movements/daily?airport_id=all").json()
    labels = {r["coverage_status"] for r in body["daily_movements"]}
    assert "complete_verified" not in labels
    assert "observed" not in labels
    assert "scheduled" in body["counting_note"]


def test_comparison_exposes_explicit_nature_counts():
    rows = client.get(
        "/api/movements/comparison?airport_id=all").json()["comparison"]
    assert rows
    for row in rows:
        assert row["observed_physical_movement_count"] == \
            row["commercial_operational_event_count"]
        assert row["unverified_movement_count"] == \
            row["unverified_count"]
        assert row["marketing_codeshare_count"] == \
            row["codeshare_record_count"]


def test_homepage_renders_split_not_merged_headline():
    js = (ROOT / "static" / "redesign.js").read_text(encoding="utf-8")
    assert "حركة مرصودة تجارياً" in js
    assert "سجل مجدول منشور" in js
    assert "حركة غير مؤكدة" in js
    assert "هذا المجموع عدّ سجلات لا رحلات" in js
    assert "لا تُقرأ مجموع رحلات واحداً" in js
    # The old merged headline is gone.
    assert "سجل رحلة تشغيلي" not in js
    # Daily chart is stacked by nature, not one mixed total bar.
    assert "seg-obs" in js and "seg-sched" in js and "seg-unv" in js
    assert "مجدول ومرصود معاً" not in js
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "مرصود ومجدول منفصلان" in html


def test_static_export_uses_observed_and_comparison_all():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from export_static_site import export_urls
    urls = export_urls()
    assert "/api/movements/observed?limit=1" in urls
    assert "/api/movements/verified?limit=1" not in urls
    assert "/api/movements/comparison?airport_id=all" in urls
