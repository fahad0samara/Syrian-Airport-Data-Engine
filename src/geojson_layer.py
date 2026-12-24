"""GeoJSON layer for airports and schematic route links.

Geometry semantics are explicit: route lines are simplified great-circle
arcs between airport reference points (schematic_great_circle_not_flown_track),
never flown tracks. Record natures are kept separate in properties; a link
is a reported/scheduled connection unless its records say otherwise.
Absence of events is reported as no_event_data_in_window, never as zero
movement.
"""

import math
from collections import Counter, defaultdict

from src.airport_reference import load_reference

RECORD_NATURES = (
    "scheduled_service", "physical_movement",
    "marketing_codeshare", "unverified_movement",
)
EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def great_circle_points(lat1, lon1, lat2, lon2, segments=24):
    """Simplified great-circle arc as [lon, lat] pairs (GeoJSON order)."""
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    d = 2 * math.asin(math.sqrt(
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2))
    if d == 0:
        return [[lon1, lat1], [lon2, lat2]]
    points = []
    for i in range(segments + 1):
        f = i / segments
        a = math.sin((1 - f) * d) / math.sin(d)
        b = math.sin(f * d) / math.sin(d)
        x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
        y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
        z = a * math.sin(p1) + b * math.sin(p2)
        points.append([round(math.degrees(math.atan2(y, x)), 6),
                       round(math.degrees(math.atan2(z, math.hypot(x, y))), 6)])
    points[0] = [lon1, lat1]
    points[-1] = [lon2, lat2]
    return points


def _public_props(rec):
    return {
        "airport_key": rec["airport_key"],
        "iata_code": rec["iata_code"],
        "icao_code": rec["icao_code"],
        "name_en": rec["name_en"],
        "name_ar": rec["name_ar"],
        "city_en": rec["city_en"],
        "city_ar": rec["city_ar"],
        "country_iso2": rec["country_iso2"],
        "country_en": rec["country_en"],
        "country_ar": rec["country_ar"],
        "is_syrian_registry": rec["is_syrian_registry"],
        "aliases": rec.get("aliases", []),
        "identity_notes": rec.get("identity_notes", ""),
        "coordinate_source": rec["source"]["name"],
        "coordinate_license": rec["source"]["license"],
    }


def _aggregate(events, reference):
    """Aggregate events into undirected airport-pair links + unresolved."""
    links, unresolved = {}, Counter()
    self_pair_count = 0
    airport_events = defaultdict(Counter)
    dates = []
    for ev in events:
        home = reference.get(ev.get("airport_id"))
        other = reference.resolve(ev.get("connected_airport_iata"),
                                  ev.get("connected_airport_icao"))
        if home is None or other is None:
            unresolved[(ev.get("airport_id"),
                        ev.get("connected_airport_iata"),
                        ev.get("connected_airport_icao"))] += 1
            continue
        nature = ev.get("record_nature") or "unknown"
        airport_events[home["airport_key"]][nature] += 1
        if other["airport_key"] != home["airport_key"]:
            airport_events[other["airport_key"]][nature] += 1
        if ev.get("flight_date"):
            dates.append(ev["flight_date"])
        if home["airport_key"] == other["airport_key"]:
            self_pair_count += 1
            continue
        pair = tuple(sorted((home["airport_key"], other["airport_key"])))
        link = links.setdefault(pair, {
            "total": 0, "by_nature": Counter(), "by_movement": Counter(),
            "first_date": None, "last_date": None,
        })
        link["total"] += 1
        link["by_nature"][nature] += 1
        link["by_movement"][ev.get("movement_type") or "unknown"] += 1
        d = ev.get("flight_date")
        if d:
            link["first_date"] = min(link["first_date"] or d, d)
            link["last_date"] = max(link["last_date"] or d, d)
    window = {"first_date": min(dates) if dates else None,
              "last_date": max(dates) if dates else None}
    stats = {
        "total_events_in_window": len(events),
        "resolved_event_count": len(events) - sum(unresolved.values()),
        "unresolved_event_count": sum(unresolved.values()),
        "self_pair_event_count": self_pair_count,
    }
    return links, airport_events, unresolved, window, stats


def _metadata(reference, window, unresolved, filters, stats=None):
    return {
        "event_count_definition": (
            "Per-airport event_count counts each resolved event once "
            "at EACH endpoint of its pair (home and connected "
            "airport), so a Syrian airport's event_count includes "
            "events whose stored airport_id is another airport, and "
            "excludes events with unresolved connected codes (listed "
            "in unresolved_code_pairs). It therefore differs by "
            "definition from the database/export record_count, which "
            "counts each stored record once under its airport_id. "
            "Route event_count counts each resolved NON-self-pair "
            "event once; self-pair events (home == connected) "
            "count once in that airport's event_count and appear "
            "in no route, so sum(route event_count) = "
            "resolved_event_count - self_pair_event_count. "
            "operating_event_count excludes marketing_codeshare "
            "listings and is the count to display as flights; "
            "total_events_in_window is the input event count; "
            "event_window dates cover resolved events only. "
            "Reconcile with total_events_in_window = "
            "resolved_event_count + unresolved_event_count."),
        **(stats or {}),
        "coordinate_system": "WGS84",
        "coordinate_source": reference.metadata.get("coordinate_source"),
        "coordinate_license": reference.metadata.get("coordinate_license"),
        "reference_retrieved_at": reference.metadata.get("retrieved_at"),
        "event_window": window,
        "filters": filters,
        "unresolved_code_pairs": [
            {"airport_id": a, "connected_iata": i, "connected_icao": c,
             "event_count": n}
            for (a, i, c), n in sorted(unresolved.items(), key=lambda kv: str(kv[0]))
        ],
        "coverage_note": "Absence of events in the window is not zero "
                         "movement; see data_coverage per airport.",
    }


def build_airports_geojson(events, reference=None, record_nature=None):
    reference = reference or load_reference()
    if record_nature:
        events = [e for e in events if e.get("record_nature") == record_nature]
    _, airport_events, unresolved, window, stats = _aggregate(events, reference)
    features = []
    for rec in reference.airports:
        counts = airport_events.get(rec["airport_key"], Counter())
        props = _public_props(rec)
        props.update({
            "event_count": sum(counts.values()),
            "operating_event_count": sum(
                v for k, v in counts.items()
                if k != "marketing_codeshare"),
            "events_by_record_nature": {n: counts.get(n, 0) for n in RECORD_NATURES},
            "data_coverage": ("events_in_window" if counts
                              else "no_event_data_in_window"),
        })
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point",
                         "coordinates": [rec["longitude"], rec["latitude"]]},
            "properties": props,
        })
    return {"type": "FeatureCollection", "features": features,
            "metadata": _metadata(reference, window, unresolved,
                                  {"record_nature": record_nature},
                                  stats)}


def build_routes_geojson(events, reference=None, record_nature=None,
                         airport_id=None):
    reference = reference or load_reference()
    if record_nature:
        events = [e for e in events if e.get("record_nature") == record_nature]
    if airport_id:
        # Scope metadata totals/window to the filtered view;
        # aggregating all events first made totals irreconcilable
        # with the filtered features.
        ref = reference or load_reference()
        key = airport_id.upper()
        def _touches(e):
            home = ref.get(e.get("airport_id"))
            other = ref.resolve(e.get("connected_airport_iata"),
                                e.get("connected_airport_icao"))
            return key in ((home or {}).get("airport_key"),
                           (other or {}).get("airport_key"))
        events = [e for e in events if _touches(e)]
    links, _, unresolved, window, stats = _aggregate(events, reference)
    features = []
    for (a_key, b_key), link in sorted(links.items()):
        if airport_id and airport_id.upper() not in (a_key, b_key):
            continue
        a, b = reference.get(a_key), reference.get(b_key)
        # Present the Syrian end first when there is one (reading order).
        if b["is_syrian_registry"] and not a["is_syrian_registry"]:
            a, b = b, a
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": great_circle_points(
                a["latitude"], a["longitude"], b["latitude"], b["longitude"])},
            "properties": {
                "route_id": f"{a['airport_key']}-{b['airport_key']}",
                "from_airport": a["airport_key"],
                "to_airport": b["airport_key"],
                "from_name_ar": a["name_ar"], "to_name_ar": b["name_ar"],
                "from_city_ar": a["city_ar"], "to_city_ar": b["city_ar"],
                "from_country_iso2": a["country_iso2"],
                "to_country_iso2": b["country_iso2"],
                "event_count": link["total"],
                "operating_event_count": link["total"] - link["by_nature"].get(
                    "marketing_codeshare", 0),
                "events_by_record_nature": {
                    n: link["by_nature"].get(n, 0) for n in RECORD_NATURES},
                "events_by_movement_type": dict(link["by_movement"]),
                "first_date": link["first_date"],
                "last_date": link["last_date"],
                "distance_km": round(haversine_km(
                    a["latitude"], a["longitude"],
                    b["latitude"], b["longitude"]), 1),
                "geometry_semantics": "schematic_great_circle_not_flown_track",
            },
        })
    features.sort(key=lambda f: -f["properties"]["event_count"])
    return {"type": "FeatureCollection", "features": features,
            "metadata": _metadata(reference, window, unresolved,
                                  {"record_nature": record_nature,
                                   "airport_id": airport_id}, stats)}
