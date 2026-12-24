"""Counting defects from the 2026-12-23 live-data audit.

- Schedule-only days showed unique_operating/resolved = 0 (absence as zero).
- total_verified_flights equalled the whole DAM record count
  (name since removed as misleading; observed count is explicit).
- Daily completed_movements/unique_aircraft_count were 0 unobserved.
"""
from fastapi.testclient import TestClient

from src.api import app
from src.aggregator import aggregate_daily_airport_movements

client = TestClient(app)


def test_schedule_only_day_derived_counts_null_record_counts_numeric():
    res = client.get(
        "/api/movements/comparison?airport_id=DAM"
        "&start_date=2026-09-30&end_date=2026-09-30")
    assert res.status_code == 200
    rows = res.json()["comparison"]
    assert rows, "expected the 2026-09-30 DAM row"
    day = rows[0]
    assert day["scheduled_record_count"] > 0
    assert day["commercial_operational_event_count"] == 0
    for field in ("unique_operating_flight_count",
                  "resolved_commercial_movement_count",
                  "confirmed_unique_movement_count",
                  "unique_flight_movement_count", "unique_event_count"):
        assert day[field] is None, field
    assert day["observation_status"] == "no_operational_observation"
    assert day["total_records"] > 0


def test_observed_day_counts_stay_numeric():
    res = client.get(
        "/api/movements/comparison?airport_id=DAM"
        "&start_date=2026-10-09&end_date=2026-10-09")
    day = res.json()["comparison"][0]
    assert day["observation_status"] == "observed"
    assert day["unique_operating_flight_count"] == 51
    assert day["resolved_commercial_movement_count"] > 0


def test_observed_count_is_physical_only_and_honestly_named():
    stats = client.get("/api/movements/stats").json()
    assert "total_verified_flights" not in stats
    assert stats["dam_physical_movement_count"] > 0
    assert stats["dam_total_record_count"] > \
        stats["dam_physical_movement_count"]
    assert stats["observed_physical_movement_count"] >= \
        stats["dam_physical_movement_count"]


def test_daily_unobserved_nulls():
    rows = client.get("/api/movements/daily?airport_id=DAM").json()["daily_movements"]
    unobserved = [r for r in rows if not (
        (r.get("landed_count") or 0) + (r.get("departed_count") or 0)
        + (r.get("active_count") or 0))]
    assert unobserved
    for r in unobserved:
        assert r["completed_movements"] is None
        assert r["unique_aircraft_count"] is None


def test_aggregator_schedule_only_nulls():
    events = [{
        "airport_id": "DAM", "flight_date": "2026-09-30",
        "movement_type": "arrival", "flight_status": "scheduled",
        "record_nature": "scheduled_service", "route_type": "international",
        "aircraft_registration": "", "aircraft_icao24": "",
        "airline_name": "Example Air",
    }]
    (row,) = aggregate_daily_airport_movements(events)
    assert row["completed_movements"] is None
    assert row["unique_aircraft_count"] is None
    assert row["scheduled_movements"] == 1
