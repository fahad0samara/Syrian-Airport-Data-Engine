"""Combined-audit regressions (2026-12-24): codeshare at every layer,
frozen summaries/labels, static freshness honesty.

Each test reproduces a confirmed probe failure from the audit; a
marketing listing must never donate identity/status/actual times to
the operating leg, cancel it, or inflate operating counts.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from src.aggregator import (  # noqa: E402
    aggregate_daily_airport_movements,
    deduplicate_events_by_event_id,
    reconcile_monotonic_events,
)
from src.normalizer import (  # noqa: E402
    deduplicate_with_audit,
    normalize_aviationstack,
    normalize_official_portal_flights,
)
from src.quality_checker import run_quality_audit  # noqa: E402


def rec(**kw):
    base = dict(
        event_id="e1", airport_id="DAM", movement_type="departure",
        flight_number="FZ1115", flight_date="2026-12-24",
        flight_status="scheduled", record_nature="scheduled_service",
        source="flightradar24", source_record_id="s1",
        connected_airport_iata="DXB", connected_airport_icao="OMDB",
        route_type="international",
        scheduled_dep_time="2026-12-24T10:00:00Z", actual_dep_time=None,
        estimated_dep_time=None, scheduled_arr_time=None,
        actual_arr_time=None, estimated_arr_time=None,
        raw_scheduled_dep_time=None, raw_actual_dep_time=None,
        raw_estimated_dep_time=None, raw_scheduled_arr_time=None,
        raw_actual_arr_time=None, raw_estimated_arr_time=None,
        airline_name="flydubai", airline_iata="FZ", airline_icao="FDB",
        operating_flight_number="FZ1115", operating_carrier="flydubai",
        aircraft_registration=None, aircraft_icao24=None,
        aircraft_model=None, quality_flags="", raw_json="{}")
    base.update(kw)
    return base


def marketing(**kw):
    base = dict(event_id="e2", flight_number="EK2179",
                record_nature="marketing_codeshare",
                operating_flight_number="FZ1115",
                operating_carrier="flydubai", airline_name="Emirates",
                airline_iata="EK", airline_icao="UAE",
                source="aviationstack")
    base.update(kw)
    return rec(**base)


def test_marketing_listing_donates_no_identity_or_actual_time():
    op = rec(airline_name=None, airline_iata=None, airline_icao=None)
    mk = marketing(flight_status="departed",
                   actual_dep_time="2026-12-24T10:05:00Z")
    events, _, _ = deduplicate_with_audit([dict(op), dict(mk)])
    lead = next(e for e in events
                if e["record_nature"] != "marketing_codeshare")
    assert lead["actual_dep_time"] is None
    assert lead["airline_name"] is None
    assert lead["flight_status"] == "scheduled"


def test_cancelled_marketing_cannot_cancel_operating_leg():
    existing = [rec(record_nature="physical_movement",
                    flight_status="landed", movement_type="arrival",
                    actual_arr_time="2026-12-24T09:00:00Z")]
    incoming = [marketing(flight_status="cancelled",
                          movement_type="arrival")]
    out = reconcile_monotonic_events([dict(x) for x in incoming],
                                     [dict(x) for x in existing])
    assert [(r["flight_number"], r["record_nature"], r["flight_status"])
            for r in out] == [("FZ1115", "physical_movement", "landed")]


def test_dedup_by_event_id_marketing_copy_cannot_cancel():
    a = rec(record_nature="physical_movement", flight_status="landed",
            actual_dep_time="2026-12-24T10:05:00Z")
    b = marketing(event_id="e1", flight_status="cancelled")
    out = deduplicate_events_by_event_id([dict(a), dict(b)])
    assert [(r["flight_number"], r["record_nature"], r["flight_status"])
            for r in out] == [("FZ1115", "physical_movement", "landed")]


def test_daily_aggregation_counts_operating_only():
    rows = [rec(), marketing(flight_status="landed")]
    (row,) = aggregate_daily_airport_movements(rows)
    assert row["departure_count"] == 1
    assert row["landed_count"] == 0
    assert row["completed_movements"] is None
    assert row["unique_airlines_count"] == 1
    assert row["codeshare_record_count"] == 1
    assert row["total_records"] == 2


def test_dedup_complete_linkage_diameter():
    def timed(eid, hhmm):
        return rec(event_id=eid,
                   scheduled_dep_time=f"2026-12-24T{hhmm}:00Z")
    events, _, _ = deduplicate_with_audit(
        [timed("a", "10:50"), timed("b", "10:00"), timed("c", "11:40")])
    # 10:00 and 11:40 are 100 minutes apart: never one cluster.
    assert len(events) == 2


def _aviationstack_item(flight):
    return {
        "flight_date": "2026-12-24", "flight_status": "scheduled",
        "departure": {"iata": "DAM",
                      "scheduled": "2026-12-24T10:00:00+00:00",
                      "timezone": "Asia/Damascus"},
        "arrival": {"iata": "DXB",
                    "scheduled": "2026-12-24T14:00:00+00:00",
                    "timezone": "Asia/Dubai"},
        "airline": {"name": "flydubai", "iata": "FZ"},
        "flight": flight, "aircraft": {}}


def test_aviationstack_self_codeshare_is_not_marketing():
    item = _aviationstack_item(
        {"iata": "FZ1115",
         "codeshared": {"flight_iata": "FZ1115",
                        "airline_name": "flydubai"}})
    row = normalize_aviationstack([item], "departure", "DAM")[0]
    assert row["record_nature"] != "marketing_codeshare"


def test_aviationstack_missing_operating_number_is_flagged():
    item = _aviationstack_item(
        {"iata": "EK2179", "codeshared": {"airline_name": "flydubai"}})
    row = normalize_aviationstack([item], "departure", "DAM")[0]
    assert row["record_nature"] == "marketing_codeshare"
    assert "codeshare_operating_unknown" in row["quality_flags"]


def test_gaca_codeshare_listing_is_flagged_not_ignored():
    g = {"id": 1, "flightNumber": "FZ1115", "airline": "flydubai",
         "airlineInfo": {"iata": "FZ"}, "direction": "departure",
         "originAirport": {"code": "DAM"},
         "destinationAirport": {"code": "DXB"},
         "date": "2026-12-24", "time": "10:00", "status": "scheduled",
         "recordOrigin": "fr24",
         "codeshares": [{"flight_number": "EK2179"}],
         "scheduledDepartureAt": "2026-12-24T07:00:00Z",
         "scheduledArrivalAt": "2026-12-24T11:00:00Z"}
    row = normalize_official_portal_flights([g], "DAM")[0]
    assert "has_marketing_codeshare_listing" in row["quality_flags"]
    assert row["record_nature"] != "marketing_codeshare"


def test_quality_codeshare_integrity_and_failed_vs_not_evaluable():
    bad = marketing(operating_flight_number=None)
    audit = run_quality_audit([rec(), bad], [], [],
                              all_daily_movements=[], persist=False)
    check = next(c for c in audit["checks"]
                 if c["check_name"] == "codeshare_integrity")
    assert check["status"] == "failed"
    assert audit["total_checks"] == 10
    assert (audit["passed_checks"] + audit["failed_checks"]
            + audit["not_evaluable_checks"]) == 10
    assert audit["failed_checks"] == sum(
        1 for c in audit["checks"] if c["status"] == "failed")


def test_tracked_summaries_are_derived_not_frozen():
    syrian = json.loads(
        (ROOT / "data/processed/syrian_aviation_summary.json")
        .read_text(encoding="utf-8"))
    dam = json.loads(
        (ROOT / "data/processed/damascus_airport_summary.json")
        .read_text(encoding="utf-8"))
    assert syrian["generated_at"] > "2026-10-31"
    assert (syrian["operating_events_excluding_marketing_codeshares"]
            + syrian["marketing_codeshare_records"]
            == syrian["total_canonical_events"])
    # The old frozen file claimed 394 verified flights to 2026-10-12.
    assert dam["latest_damascus_flight_date"] >= "2026-10-31"
    assert "total_verified_damascus_flights" not in dam
    assert sum(dam["damascus_events_by_record_nature"].values()) == \
        dam["total_damascus_records"]
    assert dam["damascus_events_by_record_nature"]["physical_movement"] == \
        dam["damascus_physical_movement_records"]
    assert dam["damascus_scheduled_service_records"] > \
        dam["damascus_physical_movement_records"]
    assert dam["total_damascus_records"] == \
        dam["operating_records_excluding_marketing_codeshares"] \
        + dam["marketing_codeshare_records"]


def test_static_export_without_manifest_has_unknown_data_age(tmp_path):
    from export_static_site import export_site
    meta = export_site(tmp_path / "site", None)
    assert meta["data_as_of"] is None
    html = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "تاريخ البيانات غير معروف" in html
