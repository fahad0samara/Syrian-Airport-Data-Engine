"""Final audit list (airport): headline split, honest names, scope,
airline normalisation, legacy page removal, coverage-break marks,
2024 composition/partial month, scheduled composition, declared
overlap. Numbers recomputed from the DB, not frozen."""
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from src.airline_names import count_unique_airlines, normalize_airline_name
from src.api import app
from src.config import DB_PATH, STATIC_DIR

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]


def _db_counts():
    conn = sqlite3.connect(DB_PATH)
    try:
        return dict(conn.execute(
            "SELECT record_nature, COUNT(*) FROM flight_events "
            "GROUP BY record_nature").fetchall())
    finally:
        conn.close()


def test_headline_split_three_counts_never_one_total():
    s = client.get("/api/movements/stats").json()
    counts = _db_counts()
    assert s["observed_commercially_reported_count"] == counts.get(
        "physical_movement", 0)
    assert s["scheduled_record_count"] == counts.get(
        "scheduled_service", 0)
    assert s["unverified_record_count"] == counts.get(
        "unverified_movement", 0)
    assert s["marketing_codeshare_record_count"] == counts.get(
        "marketing_codeshare", 0)
    # dates split: latest observed is not the furthest schedule
    assert s["latest_observed_date"] <= s["furthest_scheduled_date"]
    assert s["observed_dates_count"] >= 1
    assert set(s["airports_with_records"]) <= {
        "DAM", "ALP", "DEZ", "LTK", "KAC", "PMS"}
    # scheduled bucket composition declared, sums to the bucket
    assert sum(s["scheduled_status_composition"].values()) == \
        s["scheduled_record_count"]
    # misleading names deprecated with honest replacements beside them
    assert "total_verified_flights" in s["deprecated_metrics"]
    assert "total_verified_flights" not in s  # removed, not renamed
    assert s["dam_commercially_reported_movement_count"] >= 0


def test_airline_names_normalised_before_counting():
    names = ["AJet", "Ajet", "Syrian Air", "Syrian Airlines",
             "SyrianAir", "empty", "UN", None, "", "Fly Dubai",
             "flydubai", "Kuwait Airline", "Kuwait Airways",
             "DAN AIR", "Dan Air", "Turkish Airlines"]
    assert count_unique_airlines(names) == 6
    assert normalize_airline_name("empty") is None
    assert normalize_airline_name("UN") is None
    s = client.get("/api/movements/stats").json()
    conn = sqlite3.connect(DB_PATH)
    try:
        raw = [r[0] for r in conn.execute(
            "SELECT DISTINCT airline_name FROM flight_events "
            "WHERE record_nature != 'marketing_codeshare'")]
    finally:
        conn.close()
    assert s["total_unique_airlines"] == count_unique_airlines(raw)
    assert s["total_unique_airlines"] < len(
        [n for n in raw if n and n.strip()])


def test_legacy_monitor_page_deleted():
    assert not (STATIC_DIR / "air_traffic_monitor.html").exists()
    assert client.get("/monitor").status_code == 404
    export = (ROOT / "scripts/export_static_site.py").read_text()
    assert "air_traffic_monitor" not in export


def test_ui_scope_split_and_honest_labels():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    js = (STATIC_DIR / "redesign.js").read_text(encoding="utf-8")
    assert "لا كل رحلة مدنية" in html
    assert "ثلاثة مطارات (دمشق وحلب ودير الزور)" in html
    # No "unique movements" claim while deduplication_uniqueness can
    # fail: the column counts captured records as held (2026-12-28
    # pedant B3), with the failure declared beside the counts.
    assert "حركات مرصودة فريدة" not in html
    assert "أربعة أعداد مفصولة" in html
    assert "hero-quality-warning" in html
    assert "مرصودة فعلياً" not in html + js
    assert "أحدث تاريخ رحلة" not in html + js
    assert "observed_commercially_reported_count" in js
    assert "أحدث رصد" in js and "أبعد جدول منشور" in js
    assert "كسر تغطية" in js and "bar-partial" in js
    assert "نافذة السلسلة" in js
    assert "289 يوماً × اتجاهين" not in js
    assert "تركيبة «المجدولة»" in js


def test_comparison_honest_field_and_composition():
    d = client.get("/api/movements/comparison?airport_id=DAM").json()
    assert sum(d["scheduled_status_composition"].values()) > 0
    for row in d["comparison"]:
        assert row["observed_unique_movement_count"] == \
            row["unique_event_count"]
    assert "Deprecated alias" in \
        d["field_definitions"]["unique_event_count"]


def test_historical_2024_composition_and_partial_month():
    d = client.get("/api/movements/historical-2024").json()
    assert d["partial_final_month"]["through"] == "2024-10-15"
    assert set(d["status_composition"]) == {
        "active", "cancelled", "diverted", "landed", "scheduled",
        "unknown"}
    assert sum(d["status_composition"].values()) == sum(
        r["total_recorded_operations"] for r in d["records"])


def test_overlap_declared_in_dedup_audit():
    d = client.get("/api/deduplication").json()
    ov = d["overlap_audit"]
    assert ov["scheduled_observed_same_leg_pairs"] >= 0
    assert isinstance(ov["duplicate_scheduled_keys"], list)
    conn = sqlite3.connect(DB_PATH)
    try:
        pairs = conn.execute("""
            SELECT COUNT(*) FROM (
              SELECT flight_date, airport_id, movement_type,
                     UPPER(REPLACE(flight_number, ' ', '')) AS fn
              FROM flight_events
              WHERE record_nature IN ('scheduled_service',
                                      'physical_movement')
              GROUP BY 1, 2, 3, 4
              HAVING COUNT(DISTINCT record_nature) = 2)""").fetchone()[0]
    finally:
        conn.close()
    assert ov["scheduled_observed_same_leg_pairs"] == pairs
