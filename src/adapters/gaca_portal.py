"""Adapter for the migrated official GACA airport pages (gaca.gov.sy).

The legacy per-airport portals (damairport.gov.sy/api/flights.php etc.)
were retired in 2026: the endpoints return 404 and the homepages
redirect to https://gaca.gov.sy/ar/airports/<slug>. Those Next.js
pages embed a ``todays_flights`` object in the React Server
Components payload with arrivals/departures for the local day.

Provenance honesty: the embedded meta declares ``source: "fr24"`` and
every record carries ``record_origin: "fr24"`` — GACA republishes
Flightradar24-derived data, it is not an independent official board.
Transformed records therefore keep ``recordOrigin`` and the
normalizer labels them ``<airport>airport_official_gaca_flightradar24``
so provider-independence logic never treats them as a second,
independent confirmation of direct Flightradar24 records.

Only DAM, ALP and DEZ have GACA airport pages (verified 2026-12-23);
KAC/LTK pages return 404, so KAC keeps its legacy endpoint (which
still answers, currently with zero flights).
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import RAW_DATA_DIR
from zoneinfo import ZoneInfo

from src.adapters.base import classify_fetch_error

DAMASCUS_TZ = ZoneInfo("Asia/Damascus")

GACA_AIRPORT_SLUGS = {
    "DAM": "dam",
    "ALP": "alp",
    "DEZ": "dez",
}


def gaca_airport_url(airport_id: str) -> Optional[str]:
    slug = GACA_AIRPORT_SLUGS.get(airport_id.upper())
    return f"https://gaca.gov.sy/ar/airports/{slug}" if slug else None


class GacaPortalError(RuntimeError):
    """Fetch/parse failure with a classify_fetch_error-style category."""

    def __init__(self, message: str, category: str = "error",
                 http_status: int = 0):
        super().__init__(message)
        self.error_category = category
        self.http_status = http_status


_RSC_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')


def extract_todays_flights(html: str) -> Dict[str, Any]:
    """Extract the embedded ``todays_flights`` object from a GACA page.

    Raises GacaPortalError(parse_error) if the payload is absent or
    malformed — a page-shape change must fail loudly, never as EMPTY.
    """
    chunks = []
    for match in _RSC_PUSH_RE.finditer(html):
        try:
            chunks.append(json.loads(match.group(1)))
        except (ValueError, TypeError):
            continue
    rsc = "".join(chunks)
    marker = '"todays_flights":'
    idx = rsc.find(marker)
    if idx < 0:
        raise GacaPortalError(
            "GACA page has no todays_flights payload (page shape changed?)",
            category="parse_error",
        )
    try:
        obj, _ = json.JSONDecoder().raw_decode(rsc[idx + len(marker):])
    except ValueError as ex:
        raise GacaPortalError(
            f"GACA todays_flights payload is not valid JSON: {ex}",
            category="parse_error",
        ) from ex
    if not isinstance(obj, dict) or "arrivals" not in obj or "departures" not in obj:
        raise GacaPortalError(
            "GACA todays_flights payload missing arrivals/departures",
            category="parse_error",
        )
    return obj


def _airport_block(block: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    block = block or {}
    return {
        "code": block.get("iata"),
        "icao": block.get("icao"),
        "name_en": block.get("name_en"),
        "name_ar": block.get("name_ar"),
        "city_en": block.get("city_en"),
        "city_ar": block.get("city_ar"),
        "country_en": block.get("country"),
        "country_ar": block.get("country_ar"),
        "country_code": block.get("country_code"),
        "timezone": block.get("timezone"),
    }


def _local_date_time(iso_utc: Optional[str]):
    """(date, HH:MM) in Asia/Damascus for a UTC ISO timestamp."""
    if not iso_utc:
        return "", ""
    try:
        dt = datetime.fromisoformat(str(iso_utc).replace("Z", "+00:00"))
    except ValueError:
        return "", ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(DAMASCUS_TZ)
    return local.strftime("%Y-%m-%d"), local.strftime("%H:%M")


def transform_gaca_flight(flight: Dict[str, Any], direction: str) -> Dict[str, Any]:
    """Map one GACA todays_flights record to the legacy official shape.

    The legacy keys keep normalize_official_portal_flights working
    unchanged; the extra provenance/time keys let it label the record
    honestly and populate estimated/actual times.
    """
    airline = flight.get("airline") or {}
    origin = flight.get("origin") or {}
    destination = flight.get("destination") or {}
    status = flight.get("status") or {}
    sched_key = ("scheduled_arrival_at" if direction == "arrival"
                 else "scheduled_departure_at")
    date_val, time_val = _local_date_time(flight.get(sched_key))
    gate = (flight.get("arrival_gate") if direction == "arrival"
            else flight.get("departure_gate")) or ""
    return {
        "id": flight.get("id"),
        "flightNumber": flight.get("flight_number") or "UNKNOWN",
        "airline": airline.get("name_en") or airline.get("name_ar") or "",
        "airlineInfo": {
            "iata": airline.get("iata") or "",
            "icao": airline.get("icao") or "",
            "nameEn": airline.get("name_en") or "",
            "nameAr": airline.get("name_ar") or "",
        },
        "direction": direction,
        "origin": origin.get("iata") or "",
        "originText": "",
        "destination": destination.get("iata") or "",
        "destinationText": "",
        "originAirport": _airport_block(origin),
        "destinationAirport": _airport_block(destination),
        "date": date_val,
        "time": time_val,
        "gate": gate,
        "aircraft": "",
        "status": status.get("code") or "scheduled",
        "createdAt": flight.get("source_updated_at") or "",
        # Provenance + full-fidelity times (UTC ISO as published).
        "recordOrigin": flight.get("record_origin"),
        "callsign": flight.get("callsign"),
        "codeshares": flight.get("codeshares") or [],
        "scheduledDepartureAt": flight.get("scheduled_departure_at"),
        "estimatedDepartureAt": flight.get("estimated_departure_at"),
        "actualDepartureAt": flight.get("actual_departure_at"),
        "scheduledArrivalAt": flight.get("scheduled_arrival_at"),
        "estimatedArrivalAt": flight.get("estimated_arrival_at"),
        "actualArrivalAt": flight.get("actual_arrival_at"),
        "departureConfirmed": bool(flight.get("departure_confirmed")),
        "arrivalConfirmed": bool(flight.get("arrival_confirmed")),
        "delayMinutes": flight.get("delay_minutes"),
        "divertedTo": flight.get("diverted_to"),
        "sourceUpdatedAt": flight.get("source_updated_at"),
    }


def build_gaca_payload(airport_id: str, html: str,
                       source_url: str) -> Dict[str, Any]:
    """Build the raw payload saved under the legacy official filename."""
    todays = extract_todays_flights(html)
    flights: List[Dict[str, Any]] = []
    for direction in ("arrival", "departure"):
        for flight in todays.get(f"{direction}s") or []:
            if isinstance(flight, dict):
                flights.append(transform_gaca_flight(flight, direction))
    return {
        "ok": True,
        "flights": flights,
        "source": {
            "raw_html_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
            "provider": "gaca.gov.sy",
            "url": source_url,
            "airport_id": airport_id.upper(),
            "upstream_source": (todays.get("meta") or {}).get("source"),
            "meta": todays.get("meta"),
            "status": todays.get("status"),
        },
    }


def fetch_gaca_payload(airport_id: str, fetch_text) -> Dict[str, Any]:
    """Fetch + parse one GACA airport page.

    ``fetch_text(url) -> str`` is injected so both callers keep their
    own HTTP/retry behaviour (adapter fetch_with_retry, fetch_all
    urlopen) and tests never touch the network.
    """
    url = gaca_airport_url(airport_id)
    if url is None:
        raise GacaPortalError(
            f"No GACA airport page for {airport_id}", category="endpoint_gone")
    try:
        html = fetch_text(url)
    except GacaPortalError:
        raise
    except Exception as ex:
        status = getattr(ex, "code", 0) or 0
        raise GacaPortalError(
            str(ex), category=classify_fetch_error(status, str(ex)),
            http_status=status) from ex
    return build_gaca_payload(airport_id, html, url)


def payload_is_stale(payload: Dict[str, Any]) -> bool:
    """True when GACA itself flags the embedded data as stale."""
    meta = (payload.get("source") or {}).get("meta") or {}
    return bool(meta.get("stale"))


def save_html_snapshot(html: str, airport_id: str) -> Path:
    """Preserve the original page bytes (pre-transform) with the raw data.

    The transformed JSON payload carries raw_html_sha256; this file is
    the evidence it hashes, so a future page-shape change can be
    re-derived and audited instead of guessed at.
    """
    snapshot_dir = RAW_DATA_DIR / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = snapshot_dir / f"{ts_str}_gaca_fr24_{airport_id.lower()}_page.html"
    path.write_bytes(html.encode("utf-8"))
    return path
