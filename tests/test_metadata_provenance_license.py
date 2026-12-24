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


# --- PR#40 follow-up (07:27 rejecter round) ---------------------------
# All-future edge, scheduled_service inside the "observation" period,
# GeoJSON self-pair + airport_id filter reconciliation, and the
# non-commercial recommendation scoped to raw data only.


def _future_only_db(tmp_path, monkeypatch):
    path = tmp_path / "future.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE flight_events (airport_id TEXT, flight_date TEXT)")
    conn.execute(
        "CREATE TABLE historical_daily_movements_2024 (flight_date TEXT)")
    today = datetime.now(timezone.utc).date()
    first = (today + timedelta(days=5)).isoformat()
    last = (today + timedelta(days=9)).isoformat()
    conn.executemany("INSERT INTO flight_events VALUES (?, ?)",
                     [("DAM", first), ("DAM", last)])
    conn.commit()
    conn.close()

    def get_connection():
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        return c

    monkeypatch.setattr(api, "get_connection", get_connection)
    return first, last


def test_all_future_records_publish_no_observation_period(
        tmp_path, monkeypatch):
    first, last = _future_only_db(tmp_path, monkeypatch)
    meta = api._dynamic_export_meta("damascus_flight_events")
    # Falling back to the earliest (future) date would publish a
    # future "observation" period -- the exact PR#40 goal inverted.
    assert meta["source_observation_period"] is None
    assert meta["data_period"] == f"{first} to {last}"
    assert meta["scheduled_horizon_end"] == last
    assert meta["future_scheduled_record_count"] == 2
    assert meta["record_count"] == 2


def test_all_future_sidecar_header_does_not_crash(tmp_path, monkeypatch):
    _future_only_db(tmp_path, monkeypatch)
    from fastapi.testclient import TestClient
    resp = TestClient(api.app).get(
        "/api/export/damascus_flight_events/sidecar")
    assert resp.status_code == 200
    assert resp.headers["x-source-observation-period"] == "Unknown"
    assert resp.json()["source_observation_period"] is None


def test_period_semantics_admits_scheduled_service_inside_period(
        tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    meta = api._dynamic_export_meta("damascus_flight_events")
    semantics = meta["period_semantics"]
    assert "INCLUDES" in semantics
    assert "scheduled_service" in semantics
    assert "not observations of movement" in semantics
    assert "physical_movement" in semantics


def test_geojson_self_pair_reconciles_route_sum():
    events = [_ev("DAM", "DAM"), _ev("DAM", "SHJ")]
    routes = build_routes_geojson(events)
    meta = routes["metadata"]
    assert meta["total_events_in_window"] == 2
    assert meta["resolved_event_count"] == 2
    assert meta["self_pair_event_count"] == 1
    assert "NON-self-pair" in meta["event_count_definition"]
    assert sum(f["properties"]["event_count"]
               for f in routes["features"]) == (
        meta["resolved_event_count"] - meta["self_pair_event_count"])
    airports = build_airports_geojson(events)
    by_key = {f["properties"]["airport_key"]: f["properties"]
              for f in airports["features"]}
    # Self-pair counts once at DAM; DAM-SHJ counts once at DAM.
    assert by_key["DAM"]["event_count"] == 2
    assert airports["metadata"]["self_pair_event_count"] == 1


def test_geojson_airport_filter_scopes_metadata_totals():
    events = [_ev("ALP", "DAM"), _ev("DAM", "SHJ"),
              _ev("ALP", "XXX", "scheduled_service")]
    alp = build_routes_geojson(events, airport_id="ALP")
    meta = alp["metadata"]
    # DAM-SHJ does not touch ALP, so it must not inflate ALP totals;
    # the unresolved ALP-XXX event does touch ALP and stays visible.
    assert meta["total_events_in_window"] == 2
    assert meta["resolved_event_count"] == 1
    assert meta["unresolved_event_count"] == 1
    assert meta["self_pair_event_count"] == 0
    assert sum(f["properties"]["event_count"]
               for f in alp["features"]) == 1
    assert all("ALP" in (f["properties"]["from_airport"],
                         f["properties"]["to_airport"])
               for f in alp["features"])


def test_noncommercial_recommendation_scoped_to_raw_only():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    data_license = (root / "DATA_LICENSE.md").read_text(encoding="utf-8")
    readme = (root / "README.md").read_text(encoding="utf-8")
    licensing = (root / "docs" / "LICENSING.md").read_text(
        encoding="utf-8")
    # The recommendation must name raw data explicitly in all three
    # places, and state it is not a restriction on the CC BY 4.0
    # derivatives (which are licensed "for any purpose").
    assert "للبيانات **الخام**" in data_license
    assert "للبيانات الخام" in readme
    assert "للبيانات الخام" in licensing
    for text in (data_license, readme, licensing):
        assert "لا قيد على المشتقات" in text
