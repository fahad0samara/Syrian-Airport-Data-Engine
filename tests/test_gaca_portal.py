"""GACA portal adapter: FR24-republished todays_flights extraction.

No network: fixtures are a small sanitized copy of the real payload
shape observed on gaca.gov.sy (2026-12-23). Semantics pinned here:
new gaca_fr24_* source identity, no physical_movement from GACA
alone, actual times only when confirmed, Asia/Damascus flight_date,
stale payload = EMPTY, shape break = loud parse_error.
"""
import json

import pytest

from src.adapters.gaca_portal import (
    GacaPortalError, build_gaca_payload, extract_todays_flights,
    fetch_gaca_payload, payload_is_stale,
)
from src.normalizer import normalize_official_portal_flights


def _flight(**over):
    base = {
        "id": "TK848-IST-DAM-1797967200",
        "flight_number": "TK848",
        "callsign": "THY848",
        "codeshares": [],
        "airline": {"iata": "TK", "icao": "THY", "name_ar": None,
                    "name_en": "Turkish Airlines", "logo_url": None},
        "origin": {"iata": "IST", "icao": "LTFM",
                   "name_en": "Istanbul Airport", "name_ar": "مطار إسطنبول",
                   "city_en": "Istanbul", "city_ar": "إسطنبول",
                   "country": "Turkey", "country_ar": "تركيا",
                   "country_code": "TR", "timezone": "Europe/Istanbul"},
        "destination": {"iata": "DAM", "icao": "OSDI",
                        "name_en": "Damascus International Airport",
                        "name_ar": "مطار دمشق الدولي",
                        "city_en": "Damascus", "city_ar": "دمشق",
                        "country": "Syria", "country_ar": None,
                        "country_code": "SY", "timezone": "Asia/Damascus"},
        "diverted_to": None,
        "scheduled_departure_at": "2026-12-22T19:20:00Z",
        "estimated_departure_at": "2026-12-22T19:23:00Z",
        "actual_departure_at": "2026-12-22T19:44:41Z",
        "scheduled_arrival_at": "2026-12-22T21:30:00Z",
        "estimated_arrival_at": None,
        "actual_arrival_at": "2026-12-22T21:38:05Z",
        "status": {"code": "arrived", "name_ar": "وصلت", "name_en": "Arrived"},
        "departure_confirmed": True,
        "arrival_confirmed": True,
        "delay_minutes": 25,
        "departure_gate": "F13A",
        "arrival_gate": None,
        "record_origin": "fr24",
        "source_updated_at": "2026-12-23T05:19:38Z",
    }
    base.update(over)
    return base


def _page(arrivals, departures=(), stale=False):
    todays = {
        "status": "ok",
        "arrivals": list(arrivals),
        "departures": list(departures),
        "meta": {"as_of": "2026-12-23T05:19:38Z", "source": "fr24",
                 "freshness_basis": "observed", "stale": stale,
                 "age_seconds": 2, "mode": "live",
                 "local_date": "2026-12-23", "timezone": "Asia/Damascus"},
    }
    rsc = '10:["$","div",null,{"live":{"todays_flights":' + json.dumps(todays) + "}}]"
    return ("<html><script>self.__next_f.push([1,"
            + json.dumps(rsc) + "])</script></html>")


def test_extract_todays_flights_from_rsc_payload():
    obj = extract_todays_flights(_page([_flight()]))
    assert obj["status"] == "ok"
    assert len(obj["arrivals"]) == 1
    assert obj["meta"]["source"] == "fr24"


def test_shape_break_fails_loudly_not_empty():
    with pytest.raises(GacaPortalError) as exc:
        extract_todays_flights("<html>new design, no payload</html>")
    assert exc.value.error_category == "parse_error"


def test_payload_provenance_and_raw_hash():
    payload = build_gaca_payload("DAM", _page([_flight()]),
                                 "https://gaca.gov.sy/ar/airports/dam")
    assert payload["source"]["upstream_source"] == "fr24"
    assert len(payload["source"]["raw_html_sha256"]) == 64
    rec = payload["flights"][0]
    assert rec["recordOrigin"] == "fr24"
    assert rec["direction"] == "arrival"
    # 21:30Z arrival = 00:30 next day in Asia/Damascus.
    assert rec["date"] == "2026-12-23" and rec["time"] == "00:30"


def test_normalized_gaca_record_semantics():
    payload = build_gaca_payload("DAM", _page([_flight()]),
                                 "https://gaca.gov.sy/ar/airports/dam")
    (rec,) = normalize_official_portal_flights(payload["flights"], "DAM")
    assert rec["source"] == "gaca_fr24_dam"
    assert rec["source_record_id"].startswith("gaca_")
    assert rec["quality_flags"] == "republished_fr24"
    # Arrived + confirmed actual: still never physical from GACA alone.
    assert rec["record_nature"] == "unverified_movement"
    assert rec["flight_status"] == "landed"
    assert rec["flight_date"] == "2026-12-23"
    assert rec["scheduled_arr_time"] == "2026-12-22T21:30:00Z"
    assert rec["actual_arr_time"] == "2026-12-22T21:38:05Z"
    assert rec["connected_airport_iata"] == "IST"
    assert rec["airline_icao"] == "THY"


def test_actual_time_requires_confirmation():
    flight = _flight(arrival_confirmed=False)
    payload = build_gaca_payload("DAM", _page([flight]),
                                 "https://gaca.gov.sy/ar/airports/dam")
    (rec,) = normalize_official_portal_flights(payload["flights"], "DAM")
    assert rec["actual_arr_time"] is None
    assert rec["raw_actual_arr_time"] is None
    # Departure was confirmed, so its actual time is kept.
    assert rec["actual_dep_time"] == "2026-12-22T19:44:41Z"


def test_unknown_status_code_flagged_not_guessed():
    flight = _flight(status={"code": "boarding", "name_en": "Boarding"})
    payload = build_gaca_payload("DAM", _page([flight]),
                                 "https://gaca.gov.sy/ar/airports/dam")
    (rec,) = normalize_official_portal_flights(payload["flights"], "DAM")
    assert rec["flight_status"] == "unknown"
    assert "unknown_status_code" in rec["quality_flags"]
    assert rec["record_nature"] == "scheduled_service"


def test_stale_payload_detected():
    payload = fetch_gaca_payload("DAM", lambda url: _page([_flight()], stale=True))
    assert payload_is_stale(payload) is True
    fresh = fetch_gaca_payload("DAM", lambda url: _page([_flight()]))
    assert payload_is_stale(fresh) is False


def test_no_gaca_page_for_kac():
    with pytest.raises(GacaPortalError) as exc:
        fetch_gaca_payload("KAC", lambda url: _page([]))
    assert exc.value.error_category == "endpoint_gone"
