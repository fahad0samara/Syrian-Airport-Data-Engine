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
    reconcile_monotonic_events,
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
        assert "has_marketing_codeshare_listing" in events[0]["quality_flags"].split(";")


def test_cancelled_marketing_listing_must_not_erase_landed_operating():
    """Rejecter 2026-12-23 23:27 defect 1: a cancelled marketing listing
    (EK2179) merged into the physically landed operating leg (FZ1115)
    must not poison flight_status via the status-priority table, or the
    landed movement vanishes from total/completed counts. The conflict
    stays visible as a quality flag."""
    operating = _rec(event_id="ev_op")
    marketing = _rec(
        event_id="ev_mkt",
        flight_number="EK2179",
        airline_name="Emirates",
        record_nature="marketing_codeshare",
        flight_status="cancelled",
        actual_arr_time=None,
        source="aviationstack",
        source_record_id="r2",
    )
    for records in ([operating, marketing], [dict(marketing), dict(operating)]):
        events, audit, stats = deduplicate_with_audit([dict(r) for r in records])
        assert len(events) == 1
        assert events[0]["record_nature"] == "physical_movement"
        assert events[0]["flight_status"] == "landed"
        flags = events[0]["quality_flags"].split(";")
        assert "has_marketing_codeshare_listing" in flags
        assert "status_conflict_cancelled_vs_operated" in flags
        daily = aggregate_daily_airport_movements(events)
        assert daily[0]["total_movements"] == 1
        assert daily[0]["completed_movements"] == 1
        assert daily[0]["cancelled_count"] == 0


def test_marketing_status_never_overrides_operating_status():
    """Same principle, non-conflict direction: a landed marketing listing
    must not upgrade a merely scheduled operating record, and a cancelled
    listing must not cancel a scheduled operating record."""
    for marketing_status in ("landed", "cancelled", "diverted"):
        operating = _scheduled_operating(
            flight_number="FZ1115", operating_flight_number="FZ1115")
        marketing = _marketing_listing(
            flight_number="EK2179", operating_flight_number="FZ1115",
            flight_status=marketing_status)
        events, audit, stats = deduplicate_with_audit([operating, marketing])
        assert len(events) == 1
        assert events[0]["flight_status"] == "scheduled", marketing_status


def _scheduled_operating(**kw):
    base = dict(
        event_id="ev_op_sched",
        flight_number="XY377",
        operating_flight_number="XY377",
        operating_carrier="flynas",
        airline_name="flynas",
        record_nature="scheduled_service",
        flight_status="scheduled",
        actual_arr_time=None,
        source="aviationstack",
        source_record_id="r_op",
        quality_flags="aviationstack_feed_damascus_tz_corrected",
    )
    base.update(kw)
    return _rec(**base)


def _marketing_listing(**kw):
    base = dict(
        event_id="ev_mkt_gf",
        flight_number="GF5952",
        operating_flight_number="XY377",
        operating_carrier="flynas",
        airline_name="Gulf Air",
        record_nature="marketing_codeshare",
        flight_status="scheduled",
        actual_arr_time=None,
        source="aviationstack",
        source_record_id="r_mkt",
        quality_flags="aviationstack_feed_damascus_tz_corrected",
    )
    base.update(kw)
    return _rec(**base)


def test_codeshare_must_not_override_scheduled_operating_nature():
    """Marketing listing is a commercial attribute, not the operating
    leg's nature: merging GF5952 into scheduled XY377 must keep
    scheduled_service (else aggregator drops it from total_movements)."""
    operating = _scheduled_operating()
    marketing = _marketing_listing()
    for records in ([operating, marketing], [dict(marketing), dict(operating)]):
        events, audit, stats = deduplicate_with_audit([dict(r) for r in records])
        assert len(events) == 1
        assert stats["merged_verified_count"] == 1
        assert events[0]["flight_number"] == "XY377"
        assert events[0]["record_nature"] == "scheduled_service"
        # The absorbed listing stays traceable, not silently deleted.
        assert "has_marketing_codeshare_listing" in events[0]["quality_flags"].split(";")
        daily = aggregate_daily_airport_movements(events)
        assert daily[0]["total_movements"] == 1


def test_codeshare_must_not_override_unverified_operating_nature():
    operating = _scheduled_operating(
        event_id="ev_op_unv",
        record_nature="unverified_movement",
        flight_status="landed",
        actual_arr_time="2026-10-11T13:05:00Z",
    )
    marketing = _marketing_listing(flight_status="landed",
                                   actual_arr_time="2026-10-11T13:05:00Z")
    for records in ([operating, marketing], [dict(marketing), dict(operating)]):
        events, audit, stats = deduplicate_with_audit([dict(r) for r in records])
        assert len(events) == 1
        assert events[0]["flight_number"] == "XY377"
        assert events[0]["record_nature"] == "unverified_movement"
        assert "has_marketing_codeshare_listing" in events[0]["quality_flags"].split(";")


def test_two_marketing_listings_stay_marketing_codeshare():
    a = _marketing_listing(event_id="ev_mkt_a")
    b = _marketing_listing(event_id="ev_mkt_b", flight_number="GF5950",
                           source_record_id="r_mkt_b")
    events, audit, stats = deduplicate_with_audit([a, b])
    assert len(events) == 1
    assert events[0]["record_nature"] == "marketing_codeshare"


def test_baseline_csv_no_marketing_canonical_after_dedup():
    """Baseline regression: dedup of the tracked 1830-row CSV must leave
    zero marketing canonicals (XY377/XY387 operating records keep their
    own nature) and DAM total_movements 91/83 on 2026-10-09/10."""
    import copy
    import csv
    from pathlib import Path

    path = (Path(__file__).resolve().parents[1]
            / "data" / "processed" / "all_syrian_flight_events.csv")
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1830
    events, audit, stats = deduplicate_with_audit(copy.deepcopy(rows))
    assert len(events) == 1796
    assert [e for e in events if e["record_nature"] == "marketing_codeshare"] == []
    xy = [e for e in events if e["flight_number"] in ("XY377", "XY387")
          and e["flight_date"] in ("2026-10-09", "2026-10-10")]
    assert xy and all(
        "has_marketing_codeshare_listing" in (e.get("quality_flags") or "").split(";")
        for e in xy
    )
    daily = {(d["airport_id"], d["flight_date"]): d
             for d in aggregate_daily_airport_movements(events)}
    assert daily[("DAM", "2026-10-09")]["total_movements"] == 91
    assert daily[("DAM", "2026-10-10")]["total_movements"] == 83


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


def test_rebuild_reconcile_preserves_republished_fr24_flag():
    """Rebuild path: dedup preserves republished_fr24, then reconcile
    against the stored physical record must union flags instead of
    replacing them with retained_verified_evidence_monotonic."""
    gaca = _rec(
        event_id="ev_gaca",
        source="gaca_fr24_dam",
        source_record_id="g1",
        record_nature="unverified_movement",
        quality_flags="republished_fr24",
    )
    fr24 = _rec(event_id="ev_fr24", source_record_id="f1")
    rebuilt, _, _ = deduplicate_with_audit([dict(gaca), dict(fr24)])
    assert len(rebuilt) == 1
    assert "republished_fr24" in rebuilt[0]["quality_flags"].split(";")

    # Stored row from the previous publish: same canonical event, already
    # confirmed physical, so reconcile takes the monotonic-retention path.
    existing = dict(rebuilt[0])
    reconciled = reconcile_monotonic_events([dict(rebuilt[0])], [existing])
    assert len(reconciled) == 1
    flags = reconciled[0]["quality_flags"].split(";")
    assert "republished_fr24" in flags
    assert "fr24_radar_feed" in flags
    assert "merged_same_origin_republished" in flags
    assert "retained_verified_evidence_monotonic" in flags
    # Union is idempotent: a second rebuild adds no duplicates or drift.
    again = reconcile_monotonic_events([dict(reconciled[0])], [dict(reconciled[0])])
    assert again[0]["quality_flags"] == reconciled[0]["quality_flags"]


def test_reconcile_unions_flags_on_retraction_and_plain_match():
    # Retraction path: cancelling a republished record adds
    # source_retraction_applied without erasing republished_fr24.
    existing = _rec(
        event_id="ev_repub",
        source="gaca_fr24_dam+flightradar24",
        quality_flags="republished_fr24;fr24_radar_feed",
    )
    cancelled = _rec(
        event_id="ev_repub",
        flight_status="cancelled",
        record_nature="unverified_movement",
        quality_flags="republished_fr24",
    )
    rec = reconcile_monotonic_events([cancelled], [existing])[0]
    flags = rec["quality_flags"].split(";")
    assert "republished_fr24" in flags
    assert "fr24_radar_feed" in flags
    assert "source_retraction_applied" in flags

    # Plain match path: incoming record lacking the flag must not erase
    # the stored record's republished_fr24 provenance.
    stored = _rec(
        event_id="ev_plain",
        record_nature="unverified_movement",
        quality_flags="republished_fr24",
    )
    incoming = _rec(event_id="ev_plain", quality_flags="fr24_radar_feed")
    rec = reconcile_monotonic_events([incoming], [stored])[0]
    flags = rec["quality_flags"].split(";")
    assert "republished_fr24" in flags
    assert "fr24_radar_feed" in flags


def test_merge_unions_quality_flags_generically():
    a = _rec(event_id="ev_a", quality_flags="flag_a")
    b = _rec(event_id="ev_b", source="aviationstack", source_record_id="r2",
             quality_flags="flag_b")
    events, _, _ = deduplicate_with_audit([a, b])
    assert len(events) == 1
    flags = events[0]["quality_flags"].split(";")
    assert "flag_a" in flags and "flag_b" in flags
    assert "merged_cross_source_verified" in flags
