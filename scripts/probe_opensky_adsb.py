"""Probe OpenSky + adsb.lol as free backfill sources for the Nov-Dec gap.

Measured live on 2026-12-23 (see docs/backfill-nov-dec-2026.md):

* OpenSky anonymous access is current state vectors only (the ``time``
  parameter is ignored); historical ``/flights/arrival|departure``
  needs an OAuth2 API client from a registered account, and the
  data licence is non-profit research/education only. From this
  environment every OpenSky request also died with an empty reply.
  No account is created here -- that is the owner's decision.
* adsb.lol's daily ``globe_history_2026`` release is a split tar of
  per-aircraft readsb traces (2026-12-22: 2,000,000,000 +
  1,541,805,568 bytes = 3.54 GB/day, ~177 GB for 50 days) with no
  airport query and no partial-file index; HTTP Range works but tar
  is sequential, so a range only samples whichever aircraft sort
  first. A third-party Hugging Face mirror (milleleaf/world-flights,
  ODbL, derived from the same releases) republishes each day as
  hourly "replay" columnar files (~12-28 MB/hour, ~0.47 GB/day,
  ~23 GB for the gap) plus full-trace Parquet (~5.2 GB/day baked).
  The replay files are what this probe samples.

Sample verdict (2026-11-15 and 2026-12-21, hours 06/12/18 UTC):
receivers around Syria see high-altitude overflights and, near
Damascus, approaches/departures that vanish at 5,500-11,750 ft,
5-38 km out -- never ground contact, and the replay format carries
no callsign/flight number or connected airport. Aleppo/Latakia show
only >28,000 ft overflights; Deir ez-Zor/Qamishli/Palmyra nothing
within 100 km. Turning that into flight_events would mean inventing
flight identity and endpoints, so nothing is inserted. The full
Parquet traces do carry callsigns; processing the whole gap that
way is a documented, costed option for the owner, not done here.

Usage:
  python scripts/probe_opensky_adsb.py --opensky
  python scripts/probe_opensky_adsb.py --replay 2026-11-15 06 12 18
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

USER_AGENT = "Syrian-Airport-Data-Engine backfill probe"
# Syrian registry airports (reference/airport_reference.json, WGS84).
AIRPORTS: Dict[str, Tuple[float, float]] = {
    "DAM": (33.411499, 36.515598),
    "ALP": (36.181262, 37.226869),
    "DEZ": (35.2854, 40.175999),
    "LTK": (35.4011, 35.9487),
    "KAC": (37.020599, 41.191399),
    "PMS": (34.5574, 38.316898),
}
SYRIA_BBOX = (32.0, 35.0, 37.5, 42.5)  # lamin, lomin, lamax, lomax
REPLAY_URL = ("https://huggingface.co/buckets/milleleaf/world-flights"
              "/resolve/v/{day}/replay/{hour}.bin")
GROUND_ALT = -999999
_COLUMN_TYPES = {"t": ("i", 4), "lon": ("i", 4), "lat": ("i", 4),
                 "altitude": ("i", 4), "ground_speed": ("h", 2),
                 "track": ("h", 2)}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p)
         * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(a))


def parse_replay(data: bytes) -> Dict[str, Any]:
    """Parse one AOR1 hourly replay file (milleleaf/world-flights)."""
    if data[:4] != b"AOR1":
        raise ValueError(f"not an AOR1 replay file: {data[:4]!r}")
    hlen = struct.unpack("<I", data[4:8])[0]
    header = json.loads(data[8:8 + hlen])
    offset = 8 + ((hlen + 3) // 4 * 4)
    aircraft = header["aircraft"]  # [icao, registration, type, first, count]
    n = sum(a[4] for a in aircraft)
    columns: Dict[str, Tuple[int, ...]] = {}
    for name in header["columns"]:
        fmt, size = _COLUMN_TYPES[name]
        columns[name] = struct.unpack_from(f"<{n}{fmt}", data, offset)
        offset += n * size
    if offset != len(data):
        raise ValueError(f"replay size mismatch: parsed {offset} of {len(data)}")
    return {"header": header, "aircraft": aircraft, "columns": columns,
            "points": n, "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data)}


def airport_stats(parsed: Dict[str, Any],
                  radii_km: Tuple[int, ...] = (25, 50, 100)) -> Dict[str, Any]:
    """Points/aircraft/min-altitude near each Syrian airport + bbox total."""
    cols = parsed["columns"]
    starts = [a[3] for a in parsed["aircraft"]]
    import bisect
    lamin, lomin, lamax, lomax = SYRIA_BBOX
    bbox_points = 0
    per_airport: Dict[str, Dict[int, Dict[str, Any]]] = {
        code: {r: {"points": 0, "aircraft": set(), "min_alt_ft": None,
                   "ground_points": 0} for r in radii_km}
        for code in AIRPORTS}
    for i in range(parsed["points"]):
        lat, lon = cols["lat"][i] / 1e5, cols["lon"][i] / 1e5
        if lamin <= lat <= lamax and lomin <= lon <= lomax:
            bbox_points += 1
        alt = cols["altitude"][i]
        for code, (alat, alon) in AIRPORTS.items():
            dist = haversine_km(alat, alon, lat, lon)
            for radius in radii_km:
                if dist <= radius:
                    slot = per_airport[code][radius]
                    slot["points"] += 1
                    slot["aircraft"].add(bisect.bisect_right(starts, i) - 1)
                    if alt == GROUND_ALT:
                        slot["ground_points"] += 1
                    elif alt > 0 and (slot["min_alt_ft"] is None
                                      or alt < slot["min_alt_ft"]):
                        slot["min_alt_ft"] = alt
    return {
        "syria_bbox_points": bbox_points,
        "airports": {
            code: {str(r): {"points": s["points"],
                            "aircraft": len(s["aircraft"]),
                            "min_alt_ft": s["min_alt_ft"],
                            "ground_points": s["ground_points"]}
                   for r, s in radii.items() if s["points"]}
            for code, radii in per_airport.items()},
    }


def fetch(url: str, timeout: int = 120) -> Tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as ex:
        return ex.code, ex.read()


def probe_opensky(day: str = "2026-11-15") -> List[Dict[str, Any]]:
    """Anonymous OpenSky requests; historical flights need OAuth2."""
    begin = int(datetime.fromisoformat(day).replace(
        tzinfo=timezone.utc).timestamp())
    lamin, lomin, lamax, lomax = SYRIA_BBOX
    urls = {
        "states_now_bbox": ("https://opensky-network.org/api/states/all"
                            f"?lamin={lamin}&lomin={lomin}"
                            f"&lamax={lamax}&lomax={lomax}"),
        "states_historical_bbox": (
            "https://opensky-network.org/api/states/all"
            f"?time={begin + 43200}&lamin={lamin}&lomin={lomin}"
            f"&lamax={lamax}&lomax={lomax}"),
        "flights_arrival_OSDI": (
            "https://opensky-network.org/api/flights/arrival"
            f"?airport=OSDI&begin={begin}&end={begin + 86400}"),
        "flights_departure_OSDI": (
            "https://opensky-network.org/api/flights/departure"
            f"?airport=OSDI&begin={begin}&end={begin + 86400}"),
    }
    results = []
    for name, url in urls.items():
        try:
            status, body = fetch(url, timeout=30)
            results.append({"name": name, "url": url, "status": status,
                            "bytes": len(body),
                            "preview": body[:200].decode("utf-8", "replace")})
        except Exception as ex:  # empty reply / disconnect from this env
            results.append({"name": name, "url": url, "status": None,
                            "error": repr(ex)})
    return results


def probe_replay(day: str, hours: List[str]) -> List[Dict[str, Any]]:
    out = []
    for hour in hours:
        url = REPLAY_URL.format(day=day, hour=hour)
        status, body = fetch(url)
        entry: Dict[str, Any] = {"day": day, "hour_utc": hour, "url": url,
                                 "status": status, "bytes": len(body)}
        if status == 200:
            parsed = parse_replay(body)
            entry.update({"sha256": parsed["sha256"],
                          "aircraft": len(parsed["aircraft"]),
                          "points": parsed["points"],
                          **airport_stats(parsed)})
        out.append(entry)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--opensky", action="store_true")
    ap.add_argument("--replay", nargs="+", metavar="DAY_OR_HOUR",
                    help="day followed by UTC hours, e.g. 2026-11-15 06 12 18")
    args = ap.parse_args()
    report: Dict[str, Any] = {}
    if args.opensky:
        report["opensky_anonymous"] = probe_opensky()
    if args.replay:
        report["adsb_replay_sample"] = probe_replay(args.replay[0],
                                                    args.replay[1:])
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
