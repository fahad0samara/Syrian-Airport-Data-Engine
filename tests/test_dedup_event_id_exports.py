"""Regression tests for duplicate ``event_id`` rows in list-derived products.

Observed 2026-12-23 evening state: the exported CSV/summary/daily
aggregates carried 2369 rows while the database held 2365 unique
``event_id`` values. Two candidates from different sources
(``aviationstack`` and ``flightradar24``) had both reconciled onto the
same stored record and inherited its id, producing an
``aviationstack+flightradar24`` row plus a ``flightradar24`` row for
one flight. The SQLite upsert absorbed the duplicate; every product
computed from the event list was inflated by it.

Invariant under test everywhere below:
``len(rows) == len({row["event_id"] for row in rows})``, with the
richest merged ``source`` preserved.
"""
import csv
import json
import sqlite3

from src.aggregator import (
    aggregate_daily_airport_movements,
    deduplicate_events_by_event_id,
    persist_all_to_database_and_exports,
    reconcile_monotonic_events,
)
from src.database import init_db
from tests.test_cross_source_matching import make_test_record


def _bb769(event_id, source, **overrides):
    """The shape of one duplicated evening event (ALP arrival, landed)."""
    kwargs = dict(
        event_id=event_id,
        source=source,
        flight_number="BB769",
        flight_date="2026-12-22",
        flight_status="landed",
        record_nature="physical_movement",
        scheduled_arr_time="2026-12-22T10:00:00Z",
        actual_arr_time="2026-12-22T10:05:00Z",
    )
    kwargs.update(overrides)
    return make_test_record(**kwargs)


def test_deduplicate_keeps_richest_source_and_fills_missing_fields():
    merged_source = _bb769(
        "514708b812856aaa", "aviationstack+flightradar24",
        aircraft_registration=None,
    )
    merged_source["quality_flags"] = "retained_verified_evidence_monotonic"
    plain_source = _bb769(
        "514708b812856aaa", "flightradar24",
        aircraft_registration="YK-AAA",
    )
    plain_source["quality_flags"] = "republished_fr24"

    rows = deduplicate_events_by_event_id([merged_source, plain_source])

    assert len(rows) == 1
    assert len(rows) == len({r["event_id"] for r in rows})
    assert rows[0]["source"] == "aviationstack+flightradar24"
    # Fields the richest copy lacks are filled from the other copy,
    # and provenance flags are unioned, never replaced.
    assert rows[0]["aircraft_registration"] == "YK-AAA"
    assert "retained_verified_evidence_monotonic" in rows[0]["quality_flags"]
    assert "republished_fr24" in rows[0]["quality_flags"]


def test_deduplicate_unions_separate_sources_and_keeps_distinct_ids():
    rows = deduplicate_events_by_event_id([
        _bb769("dup1", "aviationstack"),
        _bb769("dup1", "flightradar24"),
        _bb769("other1", "flightradar24", flight_number="BB770"),
    ])

    assert len(rows) == 2
    assert len(rows) == len({r["event_id"] for r in rows})
    by_id = {r["event_id"]: r for r in rows}
    assert set(by_id["dup1"]["source"].split("+")) == {
        "aviationstack", "flightradar24",
    }
    assert by_id["other1"]["source"] == "flightradar24"


def test_deduplicate_never_drops_rows_without_event_id():
    no_id_a = _bb769("placeholder_a", "flightradar24")
    no_id_a["event_id"] = ""
    no_id_b = _bb769("placeholder_b", "aviationstack")
    no_id_b["event_id"] = None
    rows = deduplicate_events_by_event_id([no_id_a, no_id_b])
    assert len(rows) == 2


def test_reconcile_two_sources_onto_one_stored_record_yields_one_row():
    """Exact evening mechanism: both candidates inherit the stored id."""
    existing = _bb769(
        "514708b812856aaa", "flightradar24",
        raw_actual_arr_time="1797938700",
        aircraft_registration="YK-AAA",
    )
    incoming_aviationstack = _bb769("avs_new_id", "aviationstack")
    incoming_flightradar = _bb769(
        "514708b812856aaa", "flightradar24",
        raw_actual_arr_time="1797938700",
        aircraft_registration="YK-AAA",
    )

    reconciled = reconcile_monotonic_events(
        [incoming_aviationstack, incoming_flightradar], [existing],
    )

    assert len(reconciled) == 1
    assert len(reconciled) == len({r["event_id"] for r in reconciled})
    assert reconciled[0]["event_id"] == "514708b812856aaa"
    assert set(reconciled[0]["source"].split("+")) == {
        "aviationstack", "flightradar24",
    }
    assert reconciled[0]["aircraft_registration"] == "YK-AAA"


def test_reconcile_without_existing_collapses_duplicate_incoming_ids():
    reconciled = reconcile_monotonic_events(
        [_bb769("x1", "aviationstack"), _bb769("x1", "flightradar24")],
        [],
    )
    assert len(reconciled) == 1
    assert len(reconciled) == len({r["event_id"] for r in reconciled})


def test_daily_aggregation_counts_duplicate_event_id_once():
    daily = aggregate_daily_airport_movements([
        _bb769("514708b812856aaa", "aviationstack+flightradar24"),
        _bb769("514708b812856aaa", "flightradar24"),
    ])

    assert len(daily) == 1
    assert daily[0]["total_records"] == 1
    assert daily[0]["total_movements"] == 1
    assert daily[0]["arrival_count"] == 1
    assert daily[0]["completed_movements"] == 1
    assert daily[0]["landed_count"] == 1


def test_persist_exports_match_database_unique_event_ids(tmp_path, monkeypatch):
    """CSV rows, summary total, daily records and DB count must agree."""
    test_db = tmp_path / "test_dedup.db"
    monkeypatch.setattr("src.aggregator.DB_PATH", test_db)
    monkeypatch.setattr("src.database.DB_PATH", test_db)
    monkeypatch.setattr("src.config.DB_PATH", test_db)
    monkeypatch.setattr("src.aggregator.PROCESSED_DATA_DIR", tmp_path / "processed")
    monkeypatch.setattr("src.aggregator.REPORTS_DIR", tmp_path / "reports")

    init_db(drop_existing=True)

    # Cycle 1: the stored Flightradar24 record.
    persist_all_to_database_and_exports(
        [_bb769("514708b812856aaa", "flightradar24",
                raw_actual_arr_time="1797938700",
                aircraft_registration="YK-AAA")],
        [], [], [], [],
    )

    # Cycle 2: the same flight arrives from both sources at once; both
    # candidates reconcile onto the stored record (the evening bug).
    summary = persist_all_to_database_and_exports(
        [
            _bb769("avs_new_id", "aviationstack"),
            _bb769("514708b812856aaa", "flightradar24",
                   raw_actual_arr_time="1797938700",
                   aircraft_registration="YK-AAA"),
        ],
        [], [], [], [],
    )

    processed = tmp_path / "processed"
    with open(processed / "all_syrian_flight_events.csv", newline="",
              encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == len({r["event_id"] for r in csv_rows})
    assert len(csv_rows) == 1
    assert set(csv_rows[0]["source"].split("+")) == {
        "aviationstack", "flightradar24",
    }

    with open(processed / "syrian_aviation_summary.json", encoding="utf-8") as f:
        exported_summary = json.load(f)
    assert exported_summary["total_canonical_events"] == len(csv_rows)
    assert summary["total_canonical_events"] == len(csv_rows)

    with open(processed / "daily_airport_movements.json", encoding="utf-8") as f:
        daily = json.load(f)
    assert sum(r["total_records"] for r in daily) == len(csv_rows)
    assert sum(r["total_movements"] for r in daily) == 1

    conn = sqlite3.connect(test_db)
    try:
        db_count = conn.execute("SELECT count(*) FROM flight_events").fetchone()[0]
    finally:
        conn.close()
    assert db_count == len(csv_rows)
