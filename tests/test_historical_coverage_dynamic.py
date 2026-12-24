"""Historical coverage matrix must move with the run date: the old
frozen 2026-10-10 retrieval cutoff classified physically observed
December movements as future published schedules, and days after
2026-10-31 were outside the matrix entirely.
"""
import sqlite3
from datetime import date

from src.historical_coverage import (
    build_historical_coverage_matrix,
    coverage_end_date,
    retrieval_date,
)


def make_db(tmp_path):
    conn = sqlite3.connect(tmp_path / "test.db")
    conn.executescript("""
        CREATE TABLE flight_events (
            airport_id TEXT, flight_date TEXT,
            record_nature TEXT, source TEXT
        );
        CREATE TABLE historical_daily_movements_2024 (
            flight_date TEXT, movement_type TEXT,
            total_recorded_operations INTEGER,
            coverage_status TEXT, status_note TEXT
        );
        CREATE TABLE historical_coverage_matrix (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            airport_id TEXT NOT NULL, flight_date TEXT NOT NULL,
            coverage_classification TEXT NOT NULL,
            verified_movements_count INTEGER DEFAULT 0,
            commercial_records_count INTEGER DEFAULT 0,
            sources_checked TEXT, evidence_basis TEXT NOT NULL,
            notes TEXT, UNIQUE(airport_id, flight_date)
        );
    """)
    conn.executemany(
        "INSERT INTO flight_events VALUES (?, ?, ?, ?)",
        [
            # Observed physical movement after the old frozen cutoff.
            ("DAM", "2026-12-20", "physical_movement", "gaca_fr24_dam"),
            ("DAM", "2026-12-20", "physical_movement", "gaca_fr24_dam"),
            # Scheduled today and in the future.
            ("DAM", "2026-12-23", "scheduled_service", "damairport_official"),
            ("DAM", "2026-12-25", "scheduled_service", "damairport_official"),
            # Codeshare-only day.
            ("ALP", "2026-12-21", "marketing_codeshare", "aviationstack"),
        ],
    )
    conn.commit()
    return conn


def cell(conn, airport, day):
    row = conn.execute(
        "SELECT coverage_classification, sources_checked, evidence_basis "
        "FROM historical_coverage_matrix WHERE airport_id = ? AND flight_date = ?",
        (airport, day),
    ).fetchone()
    assert row is not None, f"no matrix cell for {airport} {day}"
    return row


def test_matrix_window_is_dynamic(tmp_path):
    conn = make_db(tmp_path)
    summary = build_historical_coverage_matrix(
        today=date(2026, 12, 23), connection=conn, processed_dir=tmp_path)

    assert summary["retrieval_date"] == "2026-12-23"
    assert summary["end_date"] == "2027-01-13"  # today + 21-day horizon
    max_day = conn.execute(
        "SELECT MAX(flight_date) FROM historical_coverage_matrix").fetchone()[0]
    assert max_day == "2027-01-13"
    # December days are inside the matrix (they were not, frozen at Oct).
    assert cell(conn, "DAM", "2026-12-23")[0] == "commercial_schedule_only"


def test_december_physical_movement_is_not_future_schedule(tmp_path):
    conn = make_db(tmp_path)
    build_historical_coverage_matrix(
        today=date(2026, 12, 23), connection=conn, processed_dir=tmp_path)

    classification, sources, evidence = cell(conn, "DAM", "2026-12-20")
    assert classification == "verified_coverage"
    # Sources are derived from the records, not hard-coded, and no
    # telemetry type is claimed that the source does not establish.
    assert sources == "gaca_fr24_dam"
    assert "ground radar" not in evidence
    assert "AviationStack" not in sources

    assert cell(conn, "DAM", "2026-12-25")[0] == "future_schedule"
    # Codeshare-only day: a partner listing alone is not schedule
    # coverage, so it stays an explicit gap with the listing named.
    alp = cell(conn, "ALP", "2026-12-21")
    assert alp[0] == "unverified_data_gap"
    assert "marketing codeshare" in alp[2]

    # Nothing on/before the retrieval date is a future schedule.
    invalid = conn.execute(
        "SELECT COUNT(*) FROM historical_coverage_matrix "
        "WHERE coverage_classification = 'future_schedule' "
        "AND flight_date <= '2026-12-23'").fetchone()[0]
    assert invalid == 0

    # A past day with no preserved records is an honest gap with no
    # invented source-check claim.
    classification, sources, _ = cell(conn, "KAC", "2026-12-22")
    assert classification == "unverified_data_gap"
    assert sources == ""


def test_rebuilding_later_reclassifies_former_future_days(tmp_path):
    conn = make_db(tmp_path)
    build_historical_coverage_matrix(
        today=date(2026, 12, 23), connection=conn, processed_dir=tmp_path)
    assert cell(conn, "DAM", "2026-12-25")[0] == "future_schedule"

    summary = build_historical_coverage_matrix(
        today=date(2026, 12, 26), connection=conn, processed_dir=tmp_path)
    assert summary["retrieval_date"] == "2026-12-26"
    assert summary["end_date"] == "2027-01-16"
    # 2026-12-25 is now in the past: schedule-only, not future.
    assert cell(conn, "DAM", "2026-12-25")[0] == "commercial_schedule_only"


def test_window_helpers():
    assert retrieval_date(date(2026, 12, 23)) == date(2026, 12, 23)
    assert (coverage_end_date(date(2026, 12, 23))
            - retrieval_date(date(2026, 12, 23))).days == 21
