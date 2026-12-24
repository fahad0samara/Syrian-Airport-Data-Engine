"""Metadata provenance/license honesty (23:27 correction round).

1. historical_2024 sidecar license must name the World Bank Syria
   Economic Monitor, not Flightradar24/GACA/AviationStack.
2. source_observation_period must not extend into the future
   scheduled horizon; the future tail is reported separately.
3. GeoJSON per-airport event_count definition (both endpoints,
   unresolved excluded) is documented and reconciles with totals,
   explaining its difference from DB/export record_count.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import src.api as api
from src.geojson_layer import build_airports_geojson, build_routes_geojson


def _db(tmp_path, monkeypatch):
    path = tmp_path / "meta.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE flight_events (airport_id TEXT, flight_date TEXT)")
    conn.execute(
        "CREATE TABLE historical_daily_movements_2024 (flight_date TEXT)")
    today = datetime.now(timezone.utc).date()
    past = (today - timedelta(days=10)).isoformat()
    future = (today + timedelta(days=5)).isoformat()
    conn.executemany(
        "INSERT INTO flight_events VALUES (?, ?)",
        [("DAM", past), ("DAM", today.isoformat()), ("DAM", future),
         ("ALP", past)])
    conn.executemany(
        "INSERT INTO historical_daily_movements_2024 VALUES (?)",
        [("2024-01-01",), ("2024-10-15",)])
    conn.commit()
    conn.close()

    def get_connection():
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(api, "get_connection", get_connection)
    return past, today.isoformat(), future


def test_historical_license_names_world_bank_not_flight_feeds(
        tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    meta = api._dynamic_export_meta("historical_daily_movements_2024")
    assert "World Bank Syria Economic Monitor" in meta["license"]
    assert "no Flightradar24" in meta["license"]
    assert "Syria Economic Monitor" in meta["source_provenance"]
    assert meta["source_observation_period"] == "2024-01-01 to 2024-10-15"
    assert meta["scheduled_horizon_end"] is None
    assert meta["future_scheduled_record_count"] == 0


def test_observation_period_excludes_future_scheduled_horizon(
        tmp_path, monkeypatch):
    past, today, future = _db(tmp_path, monkeypatch)
    meta = api._dynamic_export_meta("damascus_flight_events")
    assert meta["record_count"] == 3
    assert meta["data_period"] == f"{past} to {future}"
    assert meta["source_observation_period"] == f"{past} to {today}"
    assert meta["scheduled_horizon_end"] == future
    assert meta["future_scheduled_record_count"] == 1
    assert "not" in meta["period_semantics"]


def _ev(airport, connected, nature="physical_movement"):
    return {"airport_id": airport, "connected_airport_iata": connected,
            "connected_airport_icao": None, "record_nature": nature,
            "movement_type": "arrival", "flight_date": "2026-12-20"}


def test_geojson_event_count_definition_and_reconciliation():
    events = [_ev("DAM", "SHJ"), _ev("ALP", "DAM"),
              _ev("DAM", "XXX", "scheduled_service")]
    fc = build_airports_geojson(events)
    meta = fc["metadata"]
    assert meta["total_events_in_window"] == 3
    assert meta["resolved_event_count"] == 2
    assert meta["unresolved_event_count"] == 1
    assert "EACH endpoint" in meta["event_count_definition"]
    assert "record_count" in meta["event_count_definition"]
    by_key = {f["properties"]["airport_key"]: f["properties"]
              for f in fc["features"]}
    # DAM: own DAM-SHJ event + ALP-DAM event counted at DAM endpoint;
    # unresolved DAM-XXX excluded. DB record_count for DAM would be 2
    # stored rows -- a different definition, now documented.
    assert by_key["DAM"]["event_count"] == 2
    routes = build_routes_geojson(events)
    assert sum(f["properties"]["event_count"]
               for f in routes["features"]) == 2
    assert routes["metadata"]["unresolved_event_count"] == 1
