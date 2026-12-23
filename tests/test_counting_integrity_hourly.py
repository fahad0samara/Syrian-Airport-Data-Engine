"""Counting/merge integrity regressions (hourly rejecter 2026-12-23).

Covers: codeshare dedup reachability, unique_event_count semantics,
completed_movements requiring physical movement + direction-matched
actual time, no complete_verified from mere presence, and quality-flag
preservation (republished_fr24) across merges.
"""
from src.normalizer import deduplicate_with_audit
from src.aggregator import (
    aggregate_daily_airport_movements,
    aggregate_damascus_daily_movements,
)


def _rec(**kw):
    base = {
        "event_id": "ev1",
        "airport_id": "DAM",
        "source": "flightradar24",
        "source_record_id": "r1",
        "movement_type": "arrival",
        "flight_number": "FZ1115",
        "operating_flight_number": "FZ1115",
        "operating_carrier": "flydubai",
        "airline_name": "flydubai",
        "flight_date": "2026-10-11",
        "flight_status": "landed",
        "record_nature": "physical_movement",
        "scheduled_arr_time": "2026-10-11T13:00:00Z",
        "actual_arr_time": "2026-10-11T13:05:00Z",
        "scheduled_dep_time": None,
        "actual_dep_time": None,
        "connected_airport_iata": "DXB",
        "connected_airport_icao": "OMDB",
        "quality_flags": "fr24_radar_feed",
        "route_type": "international",
    }
    base.update(kw)
    return base


def test_codeshare_merges_into_operating_flight_via_dedup():
    operating = _rec(event_id="ev_op")
    marketing = _rec(
        event_id="ev_mkt",
        flight_number="EK2179",
        airline_name="Emirates",
        record_nature="marketing_codeshare",
        source="aviationstack",
        source_record_id="r2",
    )
    for records in ([operating, marketing], [dict(marketing), dict(operating)]):
        events, audit, stats = deduplicate_with_audit([dict(r) for r in records])
        assert len(events) == 1, "codeshare must not remain an extra event"
        assert stats["merged_verified_count"] == 1
        assert events[0]["flight_number"] == "FZ1115"
        assert events[0]["record_nature"] == "physical_movement"


def test_unique_event_count_is_resolved_movements_not_count_star():
    from fastapi.testclient import TestClient
    from src.api import app

    client = TestClient(app)
    res = client.get(
        "/api/movements/comparison?airport_id=DAM"
        "&start_date=2026-10-09&end_date=2026-10-09"
    )
    assert res.status_code == 200
    day = res.json()["comparison"][0]
    # 113 raw rows (40 scheduled + 51 physical + 19 codeshare + rest);
    # the displayed "unique operating flights" value must be 51.
    assert day["total_records"] == 113
    assert day["unique_event_count"] == day["resolved_commercial_movement_count"] == 51
    assert day["unique_event_count"] < day["total_records"]


def _agg_event(**kw):
    base = {
        "airport_id": "DAM",
        "flight_date": "2026-10-11",
        "movement_type": "arrival",
        "flight_status": "landed",
        "record_nature": "physical_movement",
        "actual_arr_time": "2026-10-11T13:05:00Z",
        "actual_dep_time": None,
        "route_type": "international",
        "aircraft_registration": None,
        "airline_name": "flydubai",
    }
    base.update(kw)
    return base


def test_completed_movements_requires_physical_and_actual_time():
    events = [
        _agg_event(),  # physical landed + actual_arr -> completed
        _agg_event(record_nature="marketing_codeshare", actual_arr_time=None),
        _agg_event(record_nature="unverified_movement", actual_arr_time=None),
        _agg_event(actual_arr_time=None),  # physical but no actual time
        # direction-mismatched actual time does not complete an arrival
        _agg_event(actual_arr_time=None, actual_dep_time="2026-10-11T10:00:00Z"),
        _agg_event(
            movement_type="departure",
            flight_status="departed",
            actual_arr_time=None,
            actual_dep_time="2026-10-11T14:00:00Z",
        ),  # completed
        _agg_event(flight_status="cancelled"),
    ]
    daily = aggregate_daily_airport_movements(events)
    assert len(daily) == 1
    d = daily[0]
    assert d["completed_movements"] == 2
    assert d["total_records"] == 7
    # codeshare + cancelled excluded from total_movements
    assert d["total_movements"] == 5


def test_no_complete_verified_from_single_arrival_and_departure():
    events = [
        _agg_event(),
        _agg_event(
            movement_type="departure",
            flight_status="departed",
            actual_arr_time=None,
            actual_dep_time="2026-10-11T14:00:00Z",
        ),
    ]
    dam = aggregate_damascus_daily_movements(events)
    assert dam[0]["completeness_status"] == "both_directions_present"
    assert dam[0]["completeness_status"] != "complete_verified"
    all_daily = aggregate_daily_airport_movements(events)
    assert all_daily[0]["coverage_status"] == "both_directions_present"

    single = aggregate_damascus_daily_movements([_agg_event()])
    assert single[0]["completeness_status"] == "single_direction_only"


def test_merge_preserves_republished_fr24_flag():
    gaca = _rec(
        event_id="ev_gaca",
        source="gaca_fr24_dam",
        source_record_id="g1",
        record_nature="unverified_movement",
        quality_flags="republished_fr24",
    )
    fr24 = _rec(event_id="ev_fr24", source_record_id="f1")
    events, audit, stats = deduplicate_with_audit([gaca, fr24])
    assert len(events) == 1
    flags = events[0]["quality_flags"].split(";")
    assert "republished_fr24" in flags
    assert "fr24_radar_feed" in flags
    # Same-origin republication is not independent cross-source verification.
    assert "merged_cross_source_verified" not in flags
    assert "merged_same_origin_republished" in flags


def test_merge_unions_quality_flags_generically():
    a = _rec(event_id="ev_a", quality_flags="flag_a")
    b = _rec(event_id="ev_b", source="aviationstack", source_record_id="r2",
             quality_flags="flag_b")
    events, _, _ = deduplicate_with_audit([a, b])
    assert len(events) == 1
    flags = events[0]["quality_flags"].split(";")
    assert "flag_a" in flags and "flag_b" in flags
    assert "merged_cross_source_verified" in flags
