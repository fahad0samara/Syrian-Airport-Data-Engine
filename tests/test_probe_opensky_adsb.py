"""OpenSky/adsb.lol backfill probe: AOR1 replay parsing + airport stats.

No network. Pinned verdict semantics: overflight/approach traces with
no ground contact and no callsign are evidence of receiver coverage,
not insertable flight events.
"""
import importlib.util
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "probe_opensky_adsb", ROOT / "scripts" / "probe_opensky_adsb.py")
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)


def _replay(points_by_aircraft):
    """Build a synthetic AOR1 file: [(icao, reg, type, [(t,lat,lon,alt)])]."""
    aircraft, cols = [], {"t": [], "lon": [], "lat": [], "altitude": [],
                          "ground_speed": [], "track": []}
    first = 0
    for icao, reg, typ, points in points_by_aircraft:
        aircraft.append([icao, reg, typ, first, len(points)])
        first += len(points)
        for t, lat, lon, alt in points:
            cols["t"].append(t)
            cols["lat"].append(int(lat * 1e5))
            cols["lon"].append(int(lon * 1e5))
            cols["altitude"].append(alt)
            cols["ground_speed"].append(250)
            cols["track"].append(900)
    header = json.dumps({"hour": 6, "aircraft": aircraft,
                         "columns": list(cols)}).encode()
    out = b"AOR1" + struct.pack("<I", len(header)) + header
    out += b"\0" * ((4 - len(header) % 4) % 4)
    for name, values in cols.items():
        fmt = "h" if name in ("ground_speed", "track") else "i"
        out += struct.pack(f"<{len(values)}{fmt}", *values)
    return out


def test_parse_replay_round_trip_and_rejects_garbage():
    data = _replay([("778821", "YK-BAA", "A320",
                     [(0, 33.41, 36.51, 8500), (60, 33.6, 36.7, 12000)])])
    parsed = probe.parse_replay(data)
    assert parsed["points"] == 2
    assert parsed["aircraft"][0][:3] == ["778821", "YK-BAA", "A320"]
    assert len(parsed["sha256"]) == 64
    try:
        probe.parse_replay(b"nope")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_airport_stats_counts_approach_without_ground_contact():
    dam_lat, dam_lon = probe.AIRPORTS["DAM"]
    data = _replay([
        ("778821", "YK-BAA", "A320",
         [(0, dam_lat + 0.1, dam_lon, 8500), (60, dam_lat + 0.5, dam_lon, 20000)]),
        ("8965b5", "A6-FMY", "B38M", [(0, 36.18, 37.23, 39000)]),  # ALP overflight
    ])
    stats = probe.airport_stats(probe.parse_replay(data))
    assert stats["syria_bbox_points"] == 3
    dam25 = stats["airports"]["DAM"]["25"]
    assert dam25 == {"points": 1, "aircraft": 1, "min_alt_ft": 8500,
                     "ground_points": 0}
    assert stats["airports"]["ALP"]["25"]["min_alt_ft"] == 39000
    assert stats["airports"]["DEZ"] == {}
    assert stats["airports"]["KAC"] == {}


def test_haversine_sanity():
    assert probe.haversine_km(33.41, 36.51, 33.41, 36.51) == 0
    assert 80 < probe.haversine_km(33.41, 36.51, 34.41, 36.51) < 115
