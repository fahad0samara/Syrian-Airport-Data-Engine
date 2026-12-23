"""GIS layer: canonical reference, GeoJSON endpoints, map tab contract."""

import csv
from pathlib import Path

from fastapi.testclient import TestClient

from src.airport_reference import load_reference
from src.api import app
from src.geojson_layer import (
    build_airports_geojson, build_routes_geojson, great_circle_points,
    haversine_km,
)

BASE = Path(__file__).resolve().parent.parent
client = TestClient(app)


def _events():
    with (BASE / "data/processed/all_syrian_flight_events.csv").open(
            encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_reference_covers_every_connected_pair_with_source_and_license():
    ref = load_reference()
    pairs = {(e["connected_airport_iata"], e["connected_airport_icao"])
             for e in _events()}
    for iata, icao in pairs:
        rec = ref.resolve(iata, icao)
        assert rec is not None, (iata, icao)
        assert rec["source"]["license"]
        assert rec["name_ar"] and rec["country_iso2"]
    assert ref.metadata["coordinate_license"].startswith("Public domain")
    assert ref.metadata["airports_csv_sha256"]


def test_buh_otp_alias_resolves_to_henri_coanda_not_aurel_vlaicu():
    ref = load_reference()
    rec = ref.resolve("BUH", "OTP")
    assert rec["airport_key"] == "OTP"
    assert rec["icao_code"] == "LROP"
    assert "BUH" in rec["aliases"]
    assert "Aurel Vlaicu" in rec["identity_notes"]
    # No duplicate Bucharest point.
    keys = [a["airport_key"] for a in ref.airports]
    assert keys.count("OTP") == 1 and "BBU" not in keys


def test_geojson_coordinate_order_and_ranges():
    fc = build_airports_geojson(_events())
    assert fc["type"] == "FeatureCollection"
    for f in fc["features"]:
        lon, lat = f["geometry"]["coordinates"]
        assert -180 <= lon <= 180 and -90 <= lat <= 90
    dam = next(f for f in fc["features"]
               if f["properties"]["airport_key"] == "DAM")
    assert 36 < dam["geometry"]["coordinates"][0] < 37  # longitude first
    assert 33 < dam["geometry"]["coordinates"][1] < 34


def test_routes_match_independent_aggregation_and_keep_natures_separate():
    events = _events()
    fc = build_routes_geojson(events)
    assert sum(f["properties"]["event_count"] for f in fc["features"]) == len(events)
    assert fc["metadata"]["unresolved_code_pairs"] == []
    for f in fc["features"]:
        p = f["properties"]
        assert sum(p["events_by_record_nature"].values()) == p["event_count"]
        assert p["geometry_semantics"] == "schematic_great_circle_not_flown_track"
        coords = f["geometry"]["coordinates"]
        assert len(coords) == 25
    dam_shj = next(f["properties"] for f in fc["features"]
                   if f["properties"]["route_id"] == "DAM-SHJ")
    expected = sum(1 for e in events
                   if {e["airport_id"], e["connected_airport_iata"]} == {"DAM", "SHJ"})
    assert dam_shj["event_count"] == expected


def test_record_nature_filter_and_airport_filter():
    events = _events()
    physical = build_routes_geojson(events, record_nature="physical_movement")
    assert sum(f["properties"]["event_count"]
               for f in physical["features"]) == sum(
        1 for e in events if e["record_nature"] == "physical_movement")
    for f in physical["features"]:
        n = f["properties"]["events_by_record_nature"]
        assert n["scheduled_service"] == 0 and n["marketing_codeshare"] == 0
    alp = build_routes_geojson(events, airport_id="ALP")
    assert alp["features"]
    assert all("ALP" in (f["properties"]["from_airport"],
                         f["properties"]["to_airport"])
               for f in alp["features"])


def test_no_event_airports_flagged_not_zero():
    fc = build_airports_geojson(_events())
    by_key = {f["properties"]["airport_key"]: f["properties"]
              for f in fc["features"]}
    for key in ("LTK", "KAC", "PMS"):
        assert by_key[key]["data_coverage"] == "no_event_data_in_window"
    assert by_key["DAM"]["data_coverage"] == "events_in_window"


def test_unresolved_pairs_reported_not_dropped():
    events = [{"airport_id": "DAM", "connected_airport_iata": "XXX",
               "connected_airport_icao": "XXXX",
               "record_nature": "scheduled_service",
               "movement_type": "departure", "flight_date": "2026-10-01"}]
    fc = build_routes_geojson(events)
    assert fc["features"] == []
    assert fc["metadata"]["unresolved_code_pairs"][0]["connected_iata"] == "XXX"


def test_haversine_and_arc_endpoints():
    ref = load_reference()
    dam, alp = ref.get("DAM"), ref.get("ALP")
    dist = haversine_km(dam["latitude"], dam["longitude"],
                        alp["latitude"], alp["longitude"])
    assert 300 < dist < 330
    pts = great_circle_points(dam["latitude"], dam["longitude"],
                              alp["latitude"], alp["longitude"])
    assert pts[0] == [dam["longitude"], dam["latitude"]]
    assert pts[-1] == [alp["longitude"], alp["latitude"]]


def test_geo_endpoints_contract():
    airports = client.get("/api/geo/airports")
    routes = client.get("/api/geo/routes.geojson")
    assert airports.status_code == routes.status_code == 200
    assert airports.json()["type"] == "FeatureCollection"
    assert routes.json()["features"]
    assert client.get("/api/geo/routes",
                      params={"record_nature": "bogus"}).status_code == 422
    # Existing contract untouched.
    assert client.get("/api/airports").status_code == 200


def test_map_tab_is_lazy_self_drawn_and_escaped():
    html = (BASE / "static/index.html").read_text(encoding="utf-8") + (BASE / "static/redesign.js").read_text(encoding="utf-8")
    assert 'data-view="airports"' in html
    assert "loadAirportsView" in html
    assert "/api/geo/airports" in html and "/api/geo/routes" in html
    # No external map tiles/CDN added for the map.
    for forbidden in ("tile.openstreetmap", "unpkg.com/leaflet",
                      "cdn.jsdelivr.net/npm/leaflet", "maplibre"):
        assert forbidden not in html
    # Dynamic text goes through textContent / escapeHtml.
    assert "textContent" in html
    assert "escapeHtml(p.route_id)" in html
    # Nature is not color-only: dash patterns + legend text exist.
    assert "stroke-dasharray" in html and "مشاركة تسويقية (متقطع)" in html
