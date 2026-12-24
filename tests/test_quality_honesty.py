"""Honesty regressions for src/quality_checker.py (PR #30 rejecter, defect 4).

A quality audit must never pass vacuously: an empty database used to
score 8/9, one DAM event with no historical/daily records scored 9/9,
the Damascus Layer B check never looked at damascus_daily_movements,
and the passenger/cargo details text claimed "Verified: Zero ..."
even when forbidden keys were present.

Absence of the population a check examines is reported as
status="not_evaluable" with passed=0 -- never as a pass.
"""
from src.quality_checker import run_quality_audit


def _event(**overrides):
    event = {
        "event_id": "e1",
        "airport_id": "DAM",
        "source": "aviationstack",
        "movement_type": "departure",
        "airport_iata": "DAM",
        "airport_icao": "OSDI",
        "connected_airport_iata": "DXB",
        "route_type": "international",
        "flight_number": "RB443",
        "flight_date": "2026-10-10",
        "flight_status": "landed",
        "scheduled_dep_time": "2026-10-10T15:00:00Z",
        "actual_dep_time": "2026-10-10T15:10:00Z",
        "scheduled_arr_time": None,
        "actual_arr_time": None,
    }
    event.update(overrides)
    return event


def _dam_daily(**overrides):
    row = {
        "flight_date": "2026-10-10",
        "arrival_count": 0,
        "departure_count": 1,
        "total_movements": 1,
    }
    row.update(overrides)
    return row


def _all_daily(**overrides):
    row = {"airport_id": "DAM", "flight_date": "2026-10-10",
           "total_movements": 1}
    row.update(overrides)
    return row


def _hist(**overrides):
    row = {"flight_date": "2024-01-01", "movement_type": "departure",
           "scope": "DAM_ALP_LTK", "total_recorded_operations": 10}
    row.update(overrides)
    return row


def _clean_audit(**kwargs):
    args = dict(
        events=[_event()],
        dam_daily_movements=[_dam_daily()],
        hist_records=[_hist()],
        all_daily_movements=[_all_daily()],
        persist=False,
    )
    args.update(kwargs)
    return run_quality_audit(**args)


def _check(audit, name):
    return next(c for c in audit["checks"] if c["check_name"] == name)


def test_clean_complete_data_still_passes_10_of_10():
    audit = _clean_audit()
    assert audit["overall_status"] == "PASSED"
    assert audit["passed_checks"] == 10
    assert audit["failed_checks"] == 0
    assert audit["not_evaluable_checks"] == 0
    assert all(c["status"] == "passed" for c in audit["checks"])


def test_empty_database_is_not_passing():
    audit = run_quality_audit([], [], [], all_daily_movements=[],
                              persist=False)
    assert audit["overall_status"] == "FAILED"
    assert audit["passed_checks"] == 0
    assert audit["total_checks"] == 10
    assert audit["not_evaluable_checks"] == 10
    for check in audit["checks"]:
        assert check["passed"] == 0
        assert check["status"] == "not_evaluable"
        assert "Verified" not in check["details"]


def test_single_event_without_historical_or_daily_is_not_full_pass():
    audit = run_quality_audit([_event()], [], [],
                              all_daily_movements=[], persist=False)
    assert audit["overall_status"] == "FAILED"
    assert audit["passed_checks"] < 10
    for name in ("no_synthetic_zeros_on_missing_dates",
                 "multi_airport_scope_isolation",
                 "damascus_layer_b_separation"):
        check = _check(audit, name)
        assert check["passed"] == 0
        assert check["status"] == "not_evaluable"
        assert "Verified" not in check["details"]


def test_missing_historical_series_alone_blocks_pass():
    audit = _clean_audit(hist_records=[])
    assert audit["overall_status"] == "FAILED"
    assert audit["passed_checks"] == 9
    check = _check(audit, "multi_airport_scope_isolation")
    assert check["status"] == "not_evaluable"
    assert "Verified" not in check["details"]


def test_empty_all_daily_is_not_masked_by_damascus_table():
    # An explicitly empty daily_airport_movements must not silently
    # fall back to the Damascus table and pass.
    audit = _clean_audit(all_daily_movements=[])
    check = _check(audit, "no_synthetic_zeros_on_missing_dates")
    assert check["passed"] == 0
    assert check["status"] == "not_evaluable"
    assert audit["overall_status"] == "FAILED"


def test_layer_b_actually_checks_damascus_table_pollution():
    # Row explicitly belonging to another airport.
    audit = _clean_audit(dam_daily_movements=[_dam_daily(airport_id="ALP")])
    check = _check(audit, "damascus_layer_b_separation")
    assert check["passed"] == 0
    assert check["status"] == "failed"
    assert "Verified" not in check["details"]
    assert "ALP" in check["details"]


def test_layer_b_catches_table_date_without_dam_events():
    audit = _clean_audit(dam_daily_movements=[
        _dam_daily(),
        _dam_daily(flight_date="2026-10-11", arrival_count=1,
                   departure_count=0),
    ])
    check = _check(audit, "damascus_layer_b_separation")
    assert check["passed"] == 0
    assert "2026-10-11" in check["details"]


def test_layer_b_catches_stale_table_missing_dam_event_date():
    audit = _clean_audit(
        events=[_event(),
                _event(event_id="e2", flight_number="RB444",
                       flight_date="2026-10-11",
                       scheduled_dep_time="2026-10-11T15:00:00Z",
                       actual_dep_time="2026-10-11T15:10:00Z")],
        all_daily_movements=[_all_daily(),
                             _all_daily(flight_date="2026-10-11")],
    )
    check = _check(audit, "damascus_layer_b_separation")
    assert check["passed"] == 0
    assert "2026-10-11" in check["details"]


def test_layer_b_catches_count_mismatch_against_dam_events():
    # Table claims 2 arrivals; DAM events contain 0 arrivals / 1 departure.
    audit = _clean_audit(dam_daily_movements=[
        _dam_daily(arrival_count=2, departure_count=1)])
    check = _check(audit, "damascus_layer_b_separation")
    assert check["passed"] == 0
    assert "2026-10-10" in check["details"]
    assert "Verified" not in check["details"]


def test_layer_b_catches_duplicate_table_dates():
    audit = _clean_audit(dam_daily_movements=[_dam_daily(), _dam_daily()])
    check = _check(audit, "damascus_layer_b_separation")
    assert check["passed"] == 0
    assert "2026-10-10" in check["details"]


def test_forbidden_key_details_are_honest_on_failure():
    audit = _clean_audit(events=[_event(estimated_passengers=150)])
    check = _check(audit,
                   "no_speculative_passenger_or_cargo_estimates")
    assert check["passed"] == 0
    assert "estimated_passengers" in check["details"]
    assert "Verified: Zero" not in check["details"]


def test_duplicate_keys_still_fail_and_are_named():
    # Mirrors the real post-PR#30 accumulated state: deduplication
    # genuinely fails (9/10) and must stay visible, never hidden.
    audit = _clean_audit(
        events=[_event(), _event(event_id="e1-copy")],
        dam_daily_movements=[_dam_daily(departure_count=2,
                                        total_movements=2)],
        all_daily_movements=[_all_daily(total_movements=2)],
    )
    assert audit["overall_status"] == "FAILED"
    assert audit["passed_checks"] == 9
    failed = [c["check_name"] for c in audit["checks"] if c["passed"] == 0]
    assert failed == ["deduplication_uniqueness"]
    check = _check(audit, "deduplication_uniqueness")
    assert check["metric_value"] == 1.0
    assert "RB443" in check["details"]


def test_failure_details_do_not_claim_success():
    audit = _clean_audit(events=[_event(
        airport_id="XXX", flight_status="teleported",
        connected_airport_iata="ALP", route_type="international",
        scheduled_dep_time="not-a-timestamp")])
    for name in ("airport_identifiers_validity",
                 "flight_status_taxonomy_validity",
                 "route_classification_integrity",
                 "timestamp_iso8601_utc_compliance"):
        check = _check(audit, name)
        assert check["passed"] == 0, name
        assert "All events" not in check["details"], name
        assert "Verified" not in check["details"], name


def test_no_timestamps_or_routes_is_not_evaluable():
    audit = _clean_audit(events=[_event(
        connected_airport_iata=None, route_type=None,
        scheduled_dep_time=None, actual_dep_time=None)])
    for name in ("route_classification_integrity",
                 "timestamp_iso8601_utc_compliance"):
        check = _check(audit, name)
        assert check["passed"] == 0
        assert check["status"] == "not_evaluable"


def test_duplicate_daily_rows_do_not_pass_silently():
    audit = _clean_audit(all_daily_movements=[_all_daily(), _all_daily()])
    check = _check(audit, "no_synthetic_zeros_on_missing_dates")
    assert check["passed"] == 0
    assert check["status"] == "failed"
    assert "duplicate" in check["details"]


def test_route_check_tolerates_whitespace_around_iata():
    audit = _clean_audit(events=[_event(connected_airport_iata=" ALP ",
                                        route_type="domestic")])
    check = _check(audit, "route_classification_integrity")
    assert check["passed"] == 1
