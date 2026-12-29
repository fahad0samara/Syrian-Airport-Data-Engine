import json
import hashlib
import re
from datetime import datetime, timezone
import zoneinfo
from typing import List, Dict, Any, Tuple

from src.config import (
    RAW_DATA_DIR,
    SYRIAN_AIRPORTS_REGISTRY,
    SYRIAN_AIRPORT_IATAS,
    SYRIAN_AIRPORT_ICAOS,
)

DAMASCUS_TZ = zoneinfo.ZoneInfo("Asia/Damascus")

def parse_timestamp_to_utc(val: Any) -> Tuple[str | None, str | None]:
    """
    Parses input timestamp into (raw_string, normalized_iso_utc).
    Rules:
    - If val is None or empty -> (None, None)
    - If val is integer/float -> Unix epoch timestamp in UTC
    - If val is string with explicit offset (+00:00, Z, +03:00, etc.) -> parse and convert to UTC
      (NEVER subtract hours merely because a timestamp is labeled +00:00)
    - If val is timezone-naive local string -> localize using Asia/Damascus and convert to UTC
    """
    if val is None or val == "":
        return None, None

    if isinstance(val, (int, float)):
        try:
            dt = datetime.fromtimestamp(val, tz=timezone.utc)
            return str(val), dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            return str(val), None

    if isinstance(val, str):
        raw_str = val.strip()
        if not raw_str:
            return None, None

        # Check for numeric epoch in string
        try:
            epoch = float(raw_str)
            dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
            return raw_str, dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass

        # Parse string formats
        dt = None
        has_tz = False

        # Try ISO format with timezone (handles +00:00, +03:00, Z)
        try:
            dt = datetime.fromisoformat(raw_str.replace("Z", "+00:00"))
            has_tz = dt.tzinfo is not None
        except ValueError:
            pass

        if dt is None:
            for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S%z"):
                try:
                    dt = datetime.strptime(raw_str, fmt)
                    has_tz = dt.tzinfo is not None
                    break
                except ValueError:
                    continue

        if dt is None:
            # Timezone-naive formats
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    dt = datetime.strptime(raw_str, fmt)
                    has_tz = False
                    break
                except ValueError:
                    continue

        if dt is not None:
            if has_tz:
                # Explicit offset: convert directly to UTC without arbitrary shifts
                dt_utc = dt.astimezone(timezone.utc)
            else:
                # Timezone-naive: localize to Asia/Damascus and convert to UTC
                dt_local = dt.replace(tzinfo=DAMASCUS_TZ)
                dt_utc = dt_local.astimezone(timezone.utc)
            return raw_str, dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

        return raw_str, None

    return str(val), None

def parse_aviationstack_timestamp(val: Any, tz_name: str | None = "Asia/Damascus") -> Tuple[str, str | None]:
    """
    Parse an AviationStack timestamp with provider-specific timezone awareness.
    AviationStack formats airport timestamps in local wall-clock time but appends an erroneous '+00:00' / 'Z' suffix.
    We preserve the raw string, strip the erroneous UTC suffix, localize the wall-clock datetime to
    the airport's IANA timezone, and convert to true UTC.
    """
    if not val:
        return str(val) if val is not None else "", None
    raw_str = str(val).strip()
    clean_str = raw_str
    for suffix in ("+00:00", "Z", "+00"):
        if clean_str.endswith(suffix):
            clean_str = clean_str[:-len(suffix)]
            break
    try:
        dt_naive = datetime.fromisoformat(clean_str)
    except Exception:
        return raw_str, None
    tz = DAMASCUS_TZ
    if tz_name:
        try:
            tz = zoneinfo.ZoneInfo(tz_name)
        except Exception:
            tz = DAMASCUS_TZ
    dt_local = dt_naive.replace(tzinfo=tz)
    dt_utc = dt_local.astimezone(timezone.utc)
    return raw_str, dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

def normalize_status(status_str: Any) -> str:
    if not status_str or not isinstance(status_str, str):
        return "unknown"
    s = status_str.strip().lower()
    if any(k in s for k in ("landed", "arrived")):
        return "landed"
    if any(k in s for k in ("cancel", "cancelled", "canceled")):
        return "cancelled"
    if any(k in s for k in ("divert", "diverted")):
        return "diverted"
    if any(k in s for k in ("departed", "took off")):
        return "departed"
    if any(k in s for k in ("active", "en-route", "airborne")):
        return "active"
    if any(k in s for k in ("sched", "scheduled", "expected", "estimated", "on-time", "delayed", "new-time")):
        return "scheduled"
    return "unknown"

def determine_route_type(iata: str | None, icao: str | None, country: str | None) -> str:
    if iata and iata.upper() in SYRIAN_AIRPORT_IATAS:
        return "domestic"
    if icao and icao.upper() in SYRIAN_AIRPORT_ICAOS:
        return "domestic"
    if country and country.strip().lower() in ("syria", "syrian arab republic", "sy", "سوريا"):
        return "domestic"
    if iata or icao or country:
        return "international"
    return "unknown"

def generate_event_id(airport_id: str, movement_type: str, flight_number: str, flight_date: str, sched_time: str | None) -> str:
    seed = f"{airport_id.upper()}|{movement_type.lower()}|{flight_number.upper().strip().replace(' ', '')}|{flight_date}|{(sched_time or '')[:16]}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]

# ---------------------------------------------------------------------------
# Explicit carrier-exception table (2026-12-29 duplicate-key repair).
#
# Carrier-name compatibility is NEVER normalised generically: two
# different carrier names block a merge (CONFLICT_CARRIER) unless the
# pair is listed here, constrained by flight-number prefix AND route
# (connected airport) only. Extend this table only with observed
# evidence for the new prefix/route combination.
#
# 1. Phantom rename BB/EBL: providers resolve IATA "BB" through a
#    stale allocation to Seaborne (ICAO SBS), a carrier that does not
#    operate these legs. Every BB record in the accumulated data
#    (10 records at 2026-12-29: 6 duplicate legs + 4 scheduled with
#    no counterpart) is the Fly Erbil (ICAO FBL) Erbil service,
#    connected EBL/ORER, tail YI-EBL where assigned. Records matching
#    prefix BB + connected EBL/ORER + carrier Seaborne are renamed
#    to Fly Erbil; a Seaborne record on any other prefix/route is
#    left untouched and still conflicts with a different carrier.
# 2. ACMI RB: SyrianAir markets RB services that Heston Airlines
#    operates under wet lease on the observed European routes below
#    (GACA board shows the SyrianAir brand, Flightradar24 shows the
#    Heston operator). The two names are compatible for matching,
#    but they are NOT renamed into each other: the merged record
#    keeps airline_name=SyrianAir (marketing) and
#    operating_carrier=Heston Airlines (operator) as separate fields.
# 3. ACMI FYC: Dan Air operates Fly Cham FYC services on the
#    observed routes below (pre-existing exception, now tabled and
#    route-constrained like the others).
CARRIER_EXCEPTION_TABLE = (
    {
        "kind": "phantom_rename",
        "flight_prefix": "BB",
        "connected_iata": frozenset({"EBL"}),
        "connected_icao": frozenset({"ORER"}),
        "from_carrier_tokens": ("seaborne",),
        "to_carrier": "Fly Erbil",
        "to_airline_iata": "BB",
        "to_airline_icao": "FBL",
        "flag": "phantom_carrier_seaborne_renamed_fly_erbil",
    },
    {
        "kind": "acmi",
        "flight_prefix": "RB",
        "connected_iata": frozenset({"BER", "VIE", "AMS", "MUC", "CPH"}),
        "connected_icao": frozenset({"EDDB", "LOWW", "EHAM", "EDDM", "EKCH"}),
        "carrier_tokens": ("syrian", "heston"),
        "marketing_carrier": "SyrianAir",
        "operating_carrier": "Heston Airlines",
        "flag": "acmi_operator_heston_marketing_syrianair",
    },
    {
        "kind": "acmi",
        "flight_prefix": "FYC",
        "connected_iata": frozenset({"EBL", "SAW", "DUS", "KWI", "MED", "DXB"}),
        "connected_icao": frozenset({"ORER", "LTFJ", "EDDL", "OKKK", "OEMA", "OMDB"}),
        "carrier_tokens": ("dan", "cham"),
        "marketing_carrier": "Fly Cham",
        "operating_carrier": "Dan Air",
        "flag": "acmi_operator_dan_air_marketing_fly_cham",
    },
)

def _norm_carrier_key(name: Any) -> str:
    """Carrier comparison key: generic suffix words dropped, as before."""
    c = re.sub(r'\(.*?\)', '', str(name or "")).lower()
    for w in ("airlines", "airline", "airways", "airway", "aviation", "lines", "line", "air"):
        c = c.replace(w, "")
    return c.replace(" ", "").strip()

def _flight_prefix(flight_number: Any) -> str:
    m = re.match(r"^([A-Z]+)", str(flight_number or "").replace(" ", "").upper())
    return m.group(1) if m else ""

def _route_matches_exception(event: Dict[str, Any], entry: Dict[str, Any]) -> bool:
    """Route constraint: BOTH connected codes present and listed."""
    iata = str(event.get("connected_airport_iata") or "").strip().upper()
    icao = str(event.get("connected_airport_icao") or "").strip().upper()
    return iata in entry["connected_iata"] and icao in entry["connected_icao"]

def _phantom_exception_for(event: Dict[str, Any]) -> Dict[str, Any] | None:
    prefix = _flight_prefix(event.get("flight_number"))
    carrier_key = _norm_carrier_key(
        event.get("operating_carrier") or event.get("airline_name"))
    for entry in CARRIER_EXCEPTION_TABLE:
        if entry["kind"] != "phantom_rename":
            continue
        if prefix != entry["flight_prefix"]:
            continue
        if carrier_key not in entry["from_carrier_tokens"]:
            continue
        if _route_matches_exception(event, entry):
            return entry
    return None

def apply_phantom_carrier_exception(event: Dict[str, Any]) -> bool:
    """Rename a phantom carrier in place per the exception table.

    Only the tabled prefix+route combination is renamed (BB/EBL
    Seaborne -> Fly Erbil). The original provider strings stay in
    raw_json; the rename is marked with a quality flag. Returns True
    when the record was renamed.
    """
    entry = _phantom_exception_for(event)
    if entry is None:
        return False
    event["airline_name"] = entry["to_carrier"]
    event["operating_carrier"] = entry["to_carrier"]
    event["airline_iata"] = entry["to_airline_iata"]
    event["airline_icao"] = entry["to_airline_icao"]
    flags = [f for f in str(event.get("quality_flags") or "").split(";") if f]
    if entry["flag"] not in flags:
        flags.append(entry["flag"])
        event["quality_flags"] = ";".join(flags)
    return True

def _effective_carrier_key(event: Dict[str, Any]) -> str:
    """Carrier key for conflict checks, phantom exception applied."""
    entry = _phantom_exception_for(event)
    if entry is not None:
        return _norm_carrier_key(entry["to_carrier"])
    return _norm_carrier_key(
        event.get("operating_carrier") or event.get("airline_name"))

def _acmi_exception_for(event_a: Dict[str, Any], event_b: Dict[str, Any],
                        key_a: str, key_b: str) -> Dict[str, Any] | None:
    """Tabled ACMI pair for this prefix+route, or None.

    Both records must name the tabled route (connected IATA+ICAO);
    a missing route code means the exception does not apply and the
    carrier conflict stands.
    """
    prefix = _flight_prefix(event_a.get("flight_number"))
    if prefix != _flight_prefix(event_b.get("flight_number")):
        return None
    for entry in CARRIER_EXCEPTION_TABLE:
        if entry["kind"] != "acmi" or entry["flight_prefix"] != prefix:
            continue
        tok_a, tok_b = entry["carrier_tokens"]
        pair_ok = ((tok_a in key_a and tok_b in key_b)
                   or (tok_b in key_a and tok_a in key_b))
        if not pair_ok:
            continue
        if (_route_matches_exception(event_a, entry)
                and _route_matches_exception(event_b, entry)):
            return entry
    return None

# A valid tail registration in this dataset is hyphenated
# (YK-BAC, YI-EBL, LY-MHL; all 180 distinct values at 2026-12-29).
# "XXB" (FYC456, 2026-12-22) is provider garbage, not a partial
# registration: it is treated as missing ONLY when the ICAO24 hex
# matches on both records and every other identity condition holds.
# No fuzzy registration matching is performed anywhere.
_VALID_REGISTRATION_RE = re.compile(r"^[A-Z0-9]{1,3}-[A-Z0-9]{2,4}$")

def is_valid_registration(reg: Any) -> bool:
    return bool(_VALID_REGISTRATION_RE.match(str(reg or "").strip().upper()))

def is_invalid_registration_format(reg: Any) -> bool:
    """Non-empty registration that cannot be a real tail number."""
    value = str(reg or "").strip().upper()
    return bool(value) and not _VALID_REGISTRATION_RE.match(value)

def apply_acmi_carrier_fields(lead: Dict[str, Any], cand: Dict[str, Any]) -> bool:
    """Keep marketing brand and ACMI operator as separate fields.

    For the tabled RB exception the merged record carries
    airline_name=SyrianAir (the marketed brand, RB/SYR) and
    operating_carrier=Heston Airlines (the wet-lease operator);
    neither name is renamed into the other. Other tabled ACMI
    pairs keep their existing field behaviour.
    """
    entry = _acmi_exception_for(
        lead, cand, _effective_carrier_key(lead), _effective_carrier_key(cand))
    if entry is None or entry["flight_prefix"] != "RB":
        return False
    lead["airline_name"] = entry["marketing_carrier"]
    lead["airline_iata"] = "RB"
    lead["airline_icao"] = "SYR"
    lead["operating_carrier"] = entry["operating_carrier"]
    flags = [f for f in str(lead.get("quality_flags") or "").split(";") if f]
    if entry["flag"] not in flags:
        flags.append(entry["flag"])
        lead["quality_flags"] = ";".join(flags)
    return True

def prefer_valid_registration(lead: Dict[str, Any], cand: Dict[str, Any]) -> None:
    """A valid tail replaces an invalid-format one on the merged row."""
    if (is_invalid_registration_format(lead.get("aircraft_registration"))
            and is_valid_registration(cand.get("aircraft_registration"))):
        lead["aircraft_registration"] = cand["aircraft_registration"]

# 1. Official Syrian Airport Portals (damairport.gov.sy & alpairport.gov.sy)
def normalize_official_portal_flights(raw_data: List[Dict[str, Any]], airport_id: str) -> List[Dict[str, Any]]:
    records = []
    reg_info = SYRIAN_AIRPORTS_REGISTRY.get(airport_id, {})
    airport_iata = reg_info.get("iata_code", airport_id)
    airport_icao = reg_info.get("icao_code", f"OS{airport_id}")

    for item in raw_data:
        flight_num_raw = str(item.get("flightNumber") or "UNKNOWN").strip()
        flight_number = flight_num_raw.replace(" ", "")
        direction = str(item.get("direction") or "arrival").strip().lower()
        movement_type = "departure" if direction == "departure" else "arrival"

        airline_name = item.get("airline") or ""
        airline_info = item.get("airlineInfo") or {}
        airline_iata = airline_info.get("iata") or None

        origin_apt = item.get("originAirport") or {}
        dest_apt = item.get("destinationAirport") or {}
        conn_apt = origin_apt if movement_type == "arrival" else dest_apt

        connected_iata = conn_apt.get("code") or (item.get("origin") if movement_type == "arrival" else item.get("destination"))
        connected_icao = conn_apt.get("icao")
        connected_name = conn_apt.get("name_en") or conn_apt.get("name_ar")
        connected_country = conn_apt.get("country_en") or conn_apt.get("country_ar")
        connected_city = conn_apt.get("city_en") or conn_apt.get("city_ar")

        date_val = str(item.get("date") or "").strip()
        time_val = str(item.get("time") or "").strip()
        raw_time_str = f"{date_val} {time_val}".strip() if (date_val and time_val) else (date_val or None)

        raw_time, utc_iso = parse_timestamp_to_utc(raw_time_str)
        local_operational_date = date_val or (utc_iso[:10] if utc_iso else "")

        sched_dep = utc_iso if movement_type == "departure" else None
        raw_sched_dep = raw_time if movement_type == "departure" else None
        sched_arr = utc_iso if movement_type == "arrival" else None
        raw_sched_arr = raw_time if movement_type == "arrival" else None
        est_dep = est_arr = act_dep = act_arr = None
        raw_est_dep = raw_est_arr = raw_act_dep = raw_act_arr = None

        # GACA-republished records carry explicit UTC times and a
        # recordOrigin. They are FR24 data republished by the
        # authority, NOT an independent official board: distinct
        # source identity, no physical_movement from GACA alone, and
        # actual times only when the matching *_confirmed is true.
        is_gaca = "recordOrigin" in item
        if is_gaca:
            raw_sched_dep, sched_dep = parse_timestamp_to_utc(item.get("scheduledDepartureAt"))
            raw_sched_arr, sched_arr = parse_timestamp_to_utc(item.get("scheduledArrivalAt"))
            raw_est_dep, est_dep = parse_timestamp_to_utc(item.get("estimatedDepartureAt"))
            raw_est_arr, est_arr = parse_timestamp_to_utc(item.get("estimatedArrivalAt"))
            if item.get("departureConfirmed"):
                raw_act_dep, act_dep = parse_timestamp_to_utc(item.get("actualDepartureAt"))
            if item.get("arrivalConfirmed"):
                raw_act_arr, act_arr = parse_timestamp_to_utc(item.get("actualArrivalAt"))
            # flight_date stays the Asia/Damascus operational date
            # (already derived from the local scheduled date/time).
            utc_iso = sched_arr if movement_type == "arrival" else sched_dep

        raw_status = str(item.get("status") or "scheduled")
        flight_status = normalize_status(raw_status)
        route_type = determine_route_type(connected_iata, connected_icao, connected_country)

        if flight_status in ("landed", "departed"):
            record_nature = "unverified_movement"
        else:
            record_nature = "scheduled_service"

        if is_gaca:
            source_label = f"gaca_fr24_{airport_id.lower()}"
            quality_flags = "republished_fr24"
            # The GACA/FR24 record is the operating leg; its codeshares
            # list names marketing partners for the same leg. Keep that
            # visible as a flag instead of dropping it (raw_json is
            # stripped by the API) or minting duplicate marketing rows.
            if item.get("codeshares"):
                quality_flags += ";has_marketing_codeshare_listing"
            if flight_status == "unknown":
                quality_flags += ";unknown_status_code"
            if item.get("divertedTo"):
                quality_flags += ";diverted"
        else:
            source_label = f"{airport_id.lower()}airport_official"
            quality_flags = "official_authority_source"

        event_id = generate_event_id(airport_id, movement_type, flight_number, local_operational_date, utc_iso)

        records.append({
            "event_id": event_id,
            "airport_id": airport_id,
            "source": source_label,
            "source_record_id": (f"gaca_{item.get('id')}" if is_gaca and item.get("id") else str(item.get("id") or f"off_{airport_id}_{local_operational_date}_{flight_number}")),
            "movement_type": movement_type,
            "airport_iata": airport_iata,
            "airport_icao": airport_icao,
            "connected_airport_iata": connected_iata,
            "connected_airport_icao": connected_icao,
            "connected_airport_name": connected_name,
            "connected_country": connected_country,
            "connected_city": connected_city,
            "route_type": route_type,
            "airline_name": airline_name,
            "airline_iata": airline_iata,
            "airline_icao": airline_info.get("icao") or None,
            "flight_number": flight_number,
            "flight_date": local_operational_date,
            "local_operational_date": local_operational_date,
            "flight_status": flight_status,
            "scheduled_dep_time": sched_dep,
            "estimated_dep_time": est_dep,
            "actual_dep_time": act_dep,
            "scheduled_arr_time": sched_arr,
            "estimated_arr_time": est_arr,
            "actual_arr_time": act_arr,
            "raw_scheduled_dep_time": raw_sched_dep,
            "raw_estimated_dep_time": raw_est_dep,
            "raw_actual_dep_time": raw_act_dep,
            "raw_scheduled_arr_time": raw_sched_arr,
            "raw_estimated_arr_time": raw_est_arr,
            "raw_actual_arr_time": raw_act_arr,
            "aircraft_model": item.get("aircraft") or None,
            "aircraft_registration": None,
            "aircraft_icao24": None,
            "record_nature": record_nature,
            "operating_flight_number": flight_number,
            "operating_carrier": airline_name,
            "observed_or_derived": "observed",
            "quality_flags": quality_flags,
            "normalization_version": "2.0",
            "raw_json": json.dumps(item, ensure_ascii=False),
        })

    # Phantom-carrier rename (exception table: BB/EBL Seaborne ->
    # Fly Erbil only); raw_json keeps the provider strings.
    for _rec in records:
        apply_phantom_carrier_exception(_rec)
    return records

# 2. AviationStack Live Normalizer
def normalize_aviationstack(raw_data: List[Dict[str, Any]], movement_type: str, airport_id: str = "DAM") -> List[Dict[str, Any]]:
    records = []
    reg_info = SYRIAN_AIRPORTS_REGISTRY.get(airport_id, {})
    airport_iata = reg_info.get("iata_code", airport_id)
    airport_icao = reg_info.get("icao_code", f"OS{airport_id}")

    for item in raw_data:
        dep = item.get("departure") or {}
        arr = item.get("arrival") or {}
        airline = item.get("airline") or {}
        flight = item.get("flight") or {}
        aircraft = item.get("aircraft") or {}

        flight_number = str(flight.get("iata") or flight.get("icao") or flight.get("number") or "UNKNOWN").replace(" ", "")
        raw_status = item.get("flight_status") or "unknown"
        flight_status = normalize_status(raw_status)

        dep_tz = dep.get("timezone") or ("Asia/Damascus" if movement_type == "departure" else None)
        arr_tz = arr.get("timezone") or ("Asia/Damascus" if movement_type == "arrival" else None)

        raw_sched_dep, sched_dep = parse_aviationstack_timestamp(dep.get("scheduled"), dep_tz)
        raw_est_dep, est_dep = parse_aviationstack_timestamp(dep.get("estimated"), dep_tz)
        raw_act_dep, act_dep = parse_aviationstack_timestamp(dep.get("actual"), dep_tz)
        raw_sched_arr, sched_arr = parse_aviationstack_timestamp(arr.get("scheduled"), arr_tz)
        raw_est_arr, est_arr = parse_aviationstack_timestamp(arr.get("estimated"), arr_tz)
        raw_act_arr, act_arr = parse_aviationstack_timestamp(arr.get("actual"), arr_tz)

        if movement_type == "departure":
            connected_iata = arr.get("iata")
            connected_icao = arr.get("icao")
            connected_name = arr.get("airport")
            connected_city = arr.get("timezone", "").split("/")[-1].replace("_", " ") if arr.get("timezone") else None
            connected_country = None
            ref_time = sched_dep or act_dep or est_dep
        else:
            connected_iata = dep.get("iata")
            connected_icao = dep.get("icao")
            connected_name = dep.get("airport")
            connected_city = dep.get("timezone", "").split("/")[-1].replace("_", " ") if dep.get("timezone") else None
            connected_country = None
            ref_time = sched_arr or act_arr or est_arr

        # Local operational date in Asia/Damascus
        if ref_time:
            try:
                dt_utc = datetime.fromisoformat(ref_time.replace("Z", "+00:00"))
                dt_local = dt_utc.astimezone(DAMASCUS_TZ)
                flight_date = dt_local.strftime("%Y-%m-%d")
            except Exception:
                flight_date = ref_time[:10]
        else:
            flight_date = item.get("flight_date") or ""

        codeshared = flight.get("codeshared")
        codeshare_flags = ""
        op_fnum = None
        if isinstance(codeshared, dict) and codeshared:
            op_fnum = codeshared.get("flight_iata") or codeshared.get("flight_number")
            op_norm = str(op_fnum).replace(" ", "").upper() if op_fnum else None
            if op_norm and op_norm == flight_number.replace(" ", "").upper():
                # Self-referential codeshared block: the provider is
                # naming this same leg, not a marketing partner.
                # Classifying it marketing would erase an operating
                # record from every operating count.
                codeshared = None
                codeshare_flags = ";codeshare_self_reference_ignored"
            elif not op_norm:
                codeshare_flags = ";codeshare_operating_unknown"
        if codeshared:
            record_nature = "marketing_codeshare"
            operating_flight_number = str(op_fnum).replace(" ", "").upper() if op_fnum else None
            operating_carrier = codeshared.get("airline_name")
        elif flight_status in ("landed", "departed"):
            record_nature = "unverified_movement"
            operating_flight_number = flight_number
            operating_carrier = airline.get("name")
        else:
            record_nature = "scheduled_service"
            operating_flight_number = flight_number
            operating_carrier = airline.get("name")
        route_type = determine_route_type(connected_iata, connected_icao, connected_country)
        event_id = generate_event_id(airport_id, movement_type, flight_number, flight_date, ref_time)

        records.append({
            "event_id": event_id,
            "airport_id": airport_id,
            "source": "aviationstack",
            "source_record_id": f"as_{item.get('flight_date')}_{flight_number}_{ref_time or ''}",
            "movement_type": movement_type,
            "airport_iata": airport_iata,
            "airport_icao": airport_icao,
            "connected_airport_iata": connected_iata,
            "connected_airport_icao": connected_icao,
            "connected_airport_name": connected_name,
            "connected_country": connected_country,
            "connected_city": connected_city,
            "route_type": route_type,
            "airline_name": airline.get("name"),
            "airline_iata": airline.get("iata"),
            "airline_icao": airline.get("icao"),
            "flight_number": flight_number,
            "flight_date": flight_date,
            "local_operational_date": flight_date,
            "flight_status": flight_status,
            "scheduled_dep_time": sched_dep,
            "estimated_dep_time": est_dep,
            "actual_dep_time": act_dep,
            "scheduled_arr_time": sched_arr,
            "estimated_arr_time": est_arr,
            "actual_arr_time": act_arr,
            "raw_scheduled_dep_time": raw_sched_dep,
            "raw_estimated_dep_time": raw_est_dep,
            "raw_actual_dep_time": raw_act_dep,
            "raw_scheduled_arr_time": raw_sched_arr,
            "raw_estimated_arr_time": raw_est_arr,
            "raw_actual_arr_time": raw_act_arr,
            "aircraft_model": aircraft.get("iata") or aircraft.get("icao"),
            "aircraft_registration": aircraft.get("registration"),
            "aircraft_icao24": aircraft.get("icao24"),
            "record_nature": record_nature,
            "operating_flight_number": operating_flight_number,
            "operating_carrier": operating_carrier,
            "observed_or_derived": "observed",
            "quality_flags": "aviationstack_feed_damascus_tz_corrected" + codeshare_flags,
            "normalization_version": "2.1",
            "raw_json": json.dumps(item, ensure_ascii=False),
        })

    # Phantom-carrier rename (exception table: BB/EBL Seaborne ->
    # Fly Erbil only); raw_json keeps the provider strings.
    for _rec in records:
        apply_phantom_carrier_exception(_rec)
    return records

# 3. Flightradar24 Normalizer (Multi-Airport)
def normalize_flightradar24(raw_data: List[Dict[str, Any]], movement_type: str, airport_id: str = "DAM") -> List[Dict[str, Any]]:
    if not isinstance(raw_data, list):
        # Redacted placeholder in the public tree (raw payload removed).
        return []
    records = []
    reg_info = SYRIAN_AIRPORTS_REGISTRY.get(airport_id, {})
    airport_iata = reg_info.get("iata_code", airport_id)
    airport_icao = reg_info.get("icao_code", f"OS{airport_id}")

    for item in raw_data:
        flight = item.get("flight") or {}
        ident = flight.get("identification") or {}
        status_info = flight.get("status") or {}
        airline = flight.get("airline") or {}
        aircraft = flight.get("aircraft") or {}
        airport_info = flight.get("airport") or {}
        time_info = flight.get("time") or {}

        flight_number = str(ident.get("number", {}).get("default") or ident.get("callsign") or "UNKNOWN").replace(" ", "")
        raw_status_text = status_info.get("text") or status_info.get("generic", {}).get("status", {}).get("text") or "unknown"
        flight_status = normalize_status(raw_status_text)

        sched = time_info.get("scheduled") or {}
        real = time_info.get("real") or {}
        estimated = time_info.get("estimated") or {}

        raw_sched_dep, sched_dep = parse_timestamp_to_utc(sched.get("departure"))
        raw_est_dep, est_dep = parse_timestamp_to_utc(estimated.get("departure"))
        raw_act_dep, act_dep = parse_timestamp_to_utc(real.get("departure"))
        raw_sched_arr, sched_arr = parse_timestamp_to_utc(sched.get("arrival"))
        raw_est_arr, est_arr = parse_timestamp_to_utc(estimated.get("arrival"))
        raw_act_arr, act_arr = parse_timestamp_to_utc(real.get("arrival"))

        if movement_type == "departure":
            dest = airport_info.get("destination") or {}
            connected_iata = dest.get("code", {}).get("iata")
            connected_icao = dest.get("code", {}).get("icao")
            connected_name = dest.get("name")
            connected_country = dest.get("position", {}).get("country", {}).get("name")
            connected_city = dest.get("position", {}).get("region", {}).get("city")
            ref_time = sched_dep or act_dep or est_dep
        else:
            orig = airport_info.get("origin") or {}
            connected_iata = orig.get("code", {}).get("iata")
            connected_icao = orig.get("code", {}).get("icao")
            connected_name = orig.get("name")
            connected_country = orig.get("position", {}).get("country", {}).get("name")
            connected_city = orig.get("position", {}).get("region", {}).get("city")
            ref_time = sched_arr or act_arr or est_arr

        # Local operational date in Asia/Damascus
        if ref_time:
            try:
                dt_utc = datetime.fromisoformat(ref_time.replace("Z", "+00:00"))
                dt_local = dt_utc.astimezone(DAMASCUS_TZ)
                flight_date = dt_local.strftime("%Y-%m-%d")
            except Exception:
                flight_date = ref_time[:10]
        else:
            flight_date = ""

        route_type = determine_route_type(connected_iata, connected_icao, connected_country)
        event_id = generate_event_id(airport_id, movement_type, flight_number, flight_date, ref_time)
        fr_row_id = ident.get("row") or ident.get("id")

        if (movement_type == "departure" and act_dep and flight_status == "departed") or \
           (movement_type == "arrival" and act_arr and flight_status == "landed"):
            record_nature = "physical_movement"
        else:
            record_nature = "scheduled_service"

        records.append({
            "event_id": event_id,
            "airport_id": airport_id,
            "source": "flightradar24",
            "source_record_id": f"fr24_{fr_row_id or flight_number}_{ref_time or ''}",
            "movement_type": movement_type,
            "airport_iata": airport_iata,
            "airport_icao": airport_icao,
            "connected_airport_iata": connected_iata,
            "connected_airport_icao": connected_icao,
            "connected_airport_name": connected_name,
            "connected_country": connected_country,
            "connected_city": connected_city,
            "route_type": route_type,
            "airline_name": airline.get("name"),
            "airline_iata": None,
            "airline_icao": airline.get("code", {}).get("icao"),
            "flight_number": flight_number,
            "flight_date": flight_date,
            "local_operational_date": flight_date,
            "flight_status": flight_status,
            "scheduled_dep_time": sched_dep,
            "estimated_dep_time": est_dep,
            "actual_dep_time": act_dep,
            "scheduled_arr_time": sched_arr,
            "estimated_arr_time": est_arr,
            "actual_arr_time": act_arr,
            "raw_scheduled_dep_time": raw_sched_dep,
            "raw_estimated_dep_time": raw_est_dep,
            "raw_actual_dep_time": raw_act_dep,
            "raw_scheduled_arr_time": raw_sched_arr,
            "raw_estimated_arr_time": raw_est_arr,
            "raw_actual_arr_time": raw_act_arr,
            "aircraft_model": aircraft.get("model", {}).get("text") or aircraft.get("model", {}).get("code"),
            "aircraft_registration": aircraft.get("registration"),
            "aircraft_icao24": aircraft.get("hex"),
            "record_nature": record_nature,
            "operating_flight_number": flight_number,
            "operating_carrier": airline.get("name"),
            "observed_or_derived": "observed",
            "quality_flags": "fr24_radar_feed",
            "normalization_version": "2.0",
            "raw_json": json.dumps(item, ensure_ascii=False),
        })

    # Phantom-carrier rename (exception table: BB/EBL Seaborne ->
    # Fly Erbil only); raw_json keeps the provider strings.
    for _rec in records:
        apply_phantom_carrier_exception(_rec)
    return records

def get_timestamp_priority(source_name: str | None, has_actual: bool) -> int:
    """
    Returns the evidence priority tier for operational flight movement timestamps:
    - Tier 4: Terrestrial ADS-B radar physical telemetry (Flightradar24 actual touchdown/wheels-off epoch)
    - Tier 3: Commercial flight tracker actual timestamps (AviationStack actual)
    - Tier 2: Official airport portal actual operational timestamps (damairport, alpairport, etc.)
    - Tier 1: Scheduled service timetable timestamps (NEVER treated as physical movements)
    - Tier 0: Missing or unknown timestamps
    """
    if not has_actual or not source_name:
        return 0
    src = str(source_name).lower()
    if "flightradar24" in src or "adsb" in src:
        return 4
    elif "aviationstack" in src:
        return 3
    elif "official" in src or "damairport" in src or "alpairport" in src:
        return 2
    return 1

def determine_evidence_source(source_name: str | None, raw_ts: str | None = None) -> str:
    """
    Resolves the discrete originating source provider for an evidence record,
    decoupling discrete evidence observations from the composite event-level lineage.
    """
    if not source_name:
        return "unknown"
    src = str(source_name).strip()
    if "+" not in src:
        return src
    if raw_ts and str(raw_ts).strip().isdigit() and "flightradar24" in src:
        return "flightradar24"
    if raw_ts and ("+00:00" in str(raw_ts) or "+03:00" in str(raw_ts)) and "aviationstack" in src:
        return "aviationstack"
    if "flightradar24" in src and (raw_ts is None or str(raw_ts).strip().isdigit()):
        return "flightradar24"
    if "aviationstack" in src:
        return "aviationstack"
    for part in src.split("+"):
        if any(p in part for p in ["damairport", "alpairport", "deir", "qamishli"]):
            return part
    return src.split("+")[0]

def evaluate_cross_source_match(
    event_a: Dict[str, Any],
    event_b: Dict[str, Any],
    max_window_minutes: float = 60.0,
    ambiguous_window_minutes: float = 180.0
) -> Dict[str, Any]:
    """
    Evaluates cross-source event matching between two flight records using multi-factor criteria:
    - Primary Factors (Hard Prerequisites): Airport, movement type, flight date, flight identity.
    - Route Compatibility: Explicit conflict if both records name a connected
      airport (IATA or ICAO) and the codes differ; a missing code is not a conflict.
    - Airframe Compatibility: Explicit conflict if non-empty registrations or hexes differ.
    - Operating Carrier / Codeshare Compatibility: Explicit conflict if carriers differ without codeshare.
    - Temporal Window Comparison:
      * diff <= max_window_minutes: CONFIRMED_MATCH (can merge)
      * max_window < diff <= ambiguous_window: POTENTIAL_MATCH_AMBIGUOUS_DELTA (kept separate)
      * diff > ambiguous_window: SPLIT_DISTINCT_LEG (distinct operational flights on same day)
      * missing time: POTENTIAL_MATCH_LACKS_TIME (kept separate)
    """
    apt_a = str(event_a.get("airport_id") or "").strip().upper()
    apt_b = str(event_b.get("airport_id") or "").strip().upper()
    if apt_a and apt_b and apt_a != apt_b:
        return {
            "can_merge": False,
            "match_status": "MISMATCH_AIRPORT",
            "confidence_score": 0.0,
            "conflict_reason": f"Different airports: {apt_a} vs {apt_b}",
            "time_diff_minutes": None
        }

    mtype_a = str(event_a.get("movement_type") or "").strip().lower()
    mtype_b = str(event_b.get("movement_type") or "").strip().lower()
    if mtype_a and mtype_b and mtype_a != mtype_b:
        return {
            "can_merge": False,
            "match_status": "MISMATCH_DIRECTION",
            "confidence_score": 0.0,
            "conflict_reason": f"Different movement directions: {mtype_a} vs {mtype_b}",
            "time_diff_minutes": None
        }

    date_a = str(event_a.get("flight_date") or "").strip()
    date_b = str(event_b.get("flight_date") or "").strip()
    if date_a and date_b and date_a != date_b:
        return {
            "can_merge": False,
            "match_status": "MISMATCH_DATE",
            "confidence_score": 0.0,
            "conflict_reason": f"Different operational dates: {date_a} vs {date_b}",
            "time_diff_minutes": None
        }

    fn_a = str(event_a.get("flight_number") or "").replace(" ", "").upper()
    fn_b = str(event_b.get("flight_number") or "").replace(" ", "").upper()
    op_a = str(event_a.get("operating_flight_number") or "").replace(" ", "").upper()
    op_b = str(event_b.get("operating_flight_number") or "").replace(" ", "").upper()

    fn_match = False
    is_codeshare = False
    if fn_a and fn_b and fn_a == fn_b:
        fn_match = True
    elif (fn_a and op_b and fn_a == op_b) or (fn_b and op_a and fn_b == op_a) or (op_a and op_b and op_a == op_b):
        fn_match = True
        is_codeshare = True

    if not fn_match:
        return {
            "can_merge": False,
            "match_status": "MISMATCH_FLIGHT_NUMBER",
            "confidence_score": 0.0,
            "conflict_reason": f"Different flight numbers: {fn_a} vs {fn_b}",
            "time_diff_minutes": None
        }

    # Connected-airport (route) conflict check: the same flight number, date,
    # direction and time window must not merge two records that explicitly
    # name different connected airports (e.g. a diversion, a source error,
    # or a reused flight number). A code missing on one side is not a
    # conflict and does not block the merge, mirroring the registration
    # check below; it simply provides no route corroboration.
    def _connected_code(event: Dict[str, Any], field: str) -> str:
        return str(event.get(field) or "").strip().upper().replace(" ", "")

    conn_iata_a = _connected_code(event_a, "connected_airport_iata")
    conn_iata_b = _connected_code(event_b, "connected_airport_iata")
    conn_icao_a = _connected_code(event_a, "connected_airport_icao")
    conn_icao_b = _connected_code(event_b, "connected_airport_icao")

    # Sources sometimes place a code in the wrong field or use a city code
    # beside the airport code (observed in the raw data for Bucharest:
    # official BUH/OTP vs Flightradar24 OTP/LROP). A code that appears as
    # one record's IATA and the other's ICAO is positive evidence both
    # records name the same connected airport, so it overrides the
    # same-field differences instead of splitting a verified merge.
    cross_field_alias = bool(
        (conn_iata_a and conn_iata_a == conn_icao_b)
        or (conn_icao_a and conn_icao_a == conn_iata_b)
    )
    if not cross_field_alias:
        for code_label, conn_a, conn_b in (
            ("IATA", conn_iata_a, conn_iata_b),
            ("ICAO", conn_icao_a, conn_icao_b),
        ):
            if conn_a and conn_b and conn_a != conn_b:
                return {
                    "can_merge": False,
                    "match_status": "CONFLICT_CONNECTED_AIRPORT",
                    "confidence_score": 0.0,
                    "conflict_reason": (
                        f"Conflicting connected airport {code_label} codes: "
                        f"{conn_a} vs {conn_b}"
                    ),
                    "time_diff_minutes": None
                }

    # Airframe conflict check. Two different VALID registrations
    # always block. An invalid-format registration (provider garbage
    # such as "XXB", not a partial tail) is treated as missing ONLY
    # when the ICAO24 hex is present and equal on both records; the
    # remaining identity checks (route, carrier, time window) still
    # apply below. No fuzzy registration matching.
    reg_a = str(event_a.get("aircraft_registration") or "").strip().upper()
    reg_b = str(event_b.get("aircraft_registration") or "").strip().upper()
    hex_a = str(event_a.get("aircraft_icao24") or "").strip().upper()
    hex_b = str(event_b.get("aircraft_icao24") or "").strip().upper()
    if reg_a and reg_b and reg_a != reg_b:
        invalid_reg = (is_invalid_registration_format(reg_a)
                       or is_invalid_registration_format(reg_b))
        hex_matches = bool(hex_a and hex_b and hex_a == hex_b)
        if not (invalid_reg and hex_matches):
            return {
                "can_merge": False,
                "match_status": "CONFLICT_REGISTRATION",
                "confidence_score": 0.0,
                "conflict_reason": f"Conflicting aircraft registrations: {reg_a} vs {reg_b}",
                "time_diff_minutes": None
            }

    if hex_a and hex_b and hex_a != hex_b:
        return {
            "can_merge": False,
            "match_status": "CONFLICT_ICAO24",
            "confidence_score": 0.0,
            "conflict_reason": f"Conflicting aircraft ICAO24 hex: {hex_a} vs {hex_b}",
            "time_diff_minutes": None
        }

    # Carrier compatibility check. Different carrier names block the
    # merge unless the explicit exception table covers the pair,
    # constrained by flight-number prefix AND route: the BB/EBL
    # phantom rename (Seaborne -> Fly Erbil, applied to the
    # effective key here and at ingestion) and the tabled ACMI
    # pairs (RB SyrianAir/Heston, FYC Fly Cham/Dan Air). No generic
    # carrier-name normalisation beyond suffix dropping.
    carr_a = str(event_a.get("operating_carrier") or event_a.get("airline_name") or "").strip().lower()
    carr_b = str(event_b.get("operating_carrier") or event_b.get("airline_name") or "").strip().lower()
    if carr_a and carr_b and not is_codeshare:
        nc_a = _effective_carrier_key(event_a)
        nc_b = _effective_carrier_key(event_b)
        is_acmi = _acmi_exception_for(event_a, event_b, nc_a, nc_b) is not None

        if nc_a and nc_b and not is_acmi:
            if nc_a not in nc_b and nc_b not in nc_a:
                return {
                    "can_merge": False,
                    "match_status": "CONFLICT_CARRIER",
                    "confidence_score": 0.0,
                    "conflict_reason": f"Conflicting operating carriers: '{carr_a}' vs '{carr_b}'",
                    "time_diff_minutes": None
                }

    # Temporal reference time comparison
    if mtype_a == "arrival":
        ref_a = event_a.get("scheduled_arr_time") or event_a.get("actual_arr_time") or event_a.get("estimated_arr_time") or event_a.get("scheduled_dep_time") or event_a.get("actual_dep_time") or event_a.get("estimated_dep_time")
        ref_b = event_b.get("scheduled_arr_time") or event_b.get("actual_arr_time") or event_b.get("estimated_arr_time") or event_b.get("scheduled_dep_time") or event_b.get("actual_dep_time") or event_b.get("estimated_dep_time")
    else:
        ref_a = event_a.get("scheduled_dep_time") or event_a.get("actual_dep_time") or event_a.get("estimated_dep_time") or event_a.get("scheduled_arr_time") or event_a.get("actual_arr_time") or event_a.get("estimated_arr_time")
        ref_b = event_b.get("scheduled_dep_time") or event_b.get("actual_dep_time") or event_b.get("estimated_dep_time") or event_b.get("scheduled_arr_time") or event_b.get("actual_arr_time") or event_b.get("estimated_arr_time")

    if not ref_a or not ref_b:
        return {
            "can_merge": False,
            "match_status": "POTENTIAL_MATCH_LACKS_TIME",
            "confidence_score": 0.40,
            "conflict_reason": "Missing scheduled or actual timestamp anchor",
            "time_diff_minutes": None
        }

    try:
        t1 = datetime.fromisoformat(ref_a.replace("Z", "+00:00"))
        t2 = datetime.fromisoformat(ref_b.replace("Z", "+00:00"))
        diff_minutes = abs((t1 - t2).total_seconds()) / 60.0
    except Exception:
        return {
            "can_merge": False,
            "match_status": "POTENTIAL_MATCH_INVALID_TIME",
            "confidence_score": 0.30,
            "conflict_reason": f"Invalid ISO timestamp format: '{ref_a}' or '{ref_b}'",
            "time_diff_minutes": None
        }

    if diff_minutes <= max_window_minutes:
        conf = 1.0 if (reg_a and reg_b and reg_a == reg_b) or diff_minutes <= 15.0 else 0.95
        return {
            "can_merge": True,
            "match_status": "CONFIRMED_MATCH",
            "confidence_score": conf,
            "conflict_reason": None,
            "time_diff_minutes": round(diff_minutes, 1)
        }
    elif max_window_minutes < diff_minutes <= ambiguous_window_minutes:
        return {
            "can_merge": False,
            "match_status": "POTENTIAL_MATCH_AMBIGUOUS_DELTA",
            "confidence_score": 0.50,
            "conflict_reason": f"Time difference {round(diff_minutes, 1)}m is in ambiguous range ({max_window_minutes}m-{ambiguous_window_minutes}m)",
            "time_diff_minutes": round(diff_minutes, 1)
        }
    else:
        return {
            "can_merge": False,
            "match_status": "SPLIT_DISTINCT_LEG",
            "confidence_score": 0.10,
            "conflict_reason": f"Time difference {round(diff_minutes, 1)}m exceeds {ambiguous_window_minutes}m (distinct leg)",
            "time_diff_minutes": round(diff_minutes, 1)
        }

# 4. Strict Deduplication Pipeline with Full Audit Logging
def deduplicate_with_audit(
    events: List[Dict[str, Any]],
    max_window_minutes: float = 60.0,
    ambiguous_window_minutes: float = 180.0
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """
    Conservative deduplication:
    - Partitioned by airport_id and movement_type (arrivals and departures are NEVER merged).
    - Matches identical normalized flight number on the same local date using evaluate_cross_source_match.
    - Evaluates connected airport, carrier, airframe registration, and temporal reference window.
    """
    audit_log = []
    stats = {
        "total_raw_events": len(events),
        "merged_verified_count": 0,
        "flagged_ambiguous_count": 0,
        "split_distinct_leg_count": 0,
    }

    # Candidate grouping must make codeshare/operating pairs reachable:
    # a marketing record (EK2179, operating FZ1115) and the operating
    # record (FZ1115) share no flight_number, so grouping by
    # flight_number alone kept them apart and double-counted the leg.
    # Union-find over (airport, movement, date, identifier) for both
    # flight_number and operating_flight_number; evaluate_cross_source_match
    # still decides every actual merge inside a candidate group.
    parent = list(range(len(events)))

    def _find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def _union(i, j):
        ri, rj = _find(i), _find(j)
        if ri != rj:
            parent[rj] = ri

    def _identifiers(e):
        ids = set()
        for field in ("flight_number", "operating_flight_number"):
            val = str(e.get(field) or "").replace(" ", "").upper()
            # UNKNOWN/empty is absence of identity, never a shared identity.
            if val and val != "UNKNOWN":
                ids.add(val)
        return ids

    first_seen = {}
    for idx, e in enumerate(events):
        for ident in _identifiers(e):
            key = (e["airport_id"], e["movement_type"], e["flight_date"], ident)
            if key in first_seen:
                _union(first_seen[key], idx)
            else:
                first_seen[key] = idx

    grouped = {}
    for idx, e in enumerate(events):
        grouped.setdefault(_find(idx), []).append(e)
    # Operating/physical records lead a cluster; a marketing codeshare
    # must never become the canonical identity of the merged leg.
    for grp_list in grouped.values():
        grp_list.sort(key=lambda e: 1 if e.get("record_nature") == "marketing_codeshare" else 0)

    canonical_events = []

    for grp_key, grp_list in grouped.items():
        if len(grp_list) == 1:
            canonical_events.append(grp_list[0])
            continue

        # Multiple records for same flight number, direction, date, airport
        merged_clusters = []
        for cand in grp_list:
            cand_raw_time = cand.get("raw_scheduled_arr_time") or cand.get("raw_actual_arr_time") or cand.get("raw_estimated_arr_time") or cand.get("raw_scheduled_dep_time") or cand.get("raw_actual_dep_time") or cand.get("raw_estimated_dep_time")

            placed = False
            for cluster in merged_clusters:
                lead = cluster["lead"]
                lead_raw_time = lead.get("raw_scheduled_arr_time") or lead.get("raw_actual_arr_time") or lead.get("raw_estimated_arr_time") or lead.get("raw_scheduled_dep_time") or lead.get("raw_actual_dep_time") or lead.get("raw_estimated_dep_time")

                match_res = evaluate_cross_source_match(lead, cand, max_window_minutes, ambiguous_window_minutes)

                # Complete-linkage diameter: matching the lead alone
                # lets a chain (10:00, 10:50, 11:40) collapse into
                # one leg spanning 100 minutes. A candidate may join
                # only if it is merge-compatible with EVERY member
                # already in the cluster; otherwise it is flagged
                # ambiguous and kept separate (audited, not silent).
                if match_res["can_merge"] and any(
                    not evaluate_cross_source_match(
                        member, cand, max_window_minutes,
                        ambiguous_window_minutes)["can_merge"]
                    for member in cluster.get("members", [lead])
                ):
                    stats["flagged_ambiguous_count"] += 1
                    audit_log.append({
                        "canonical_event_id": lead["event_id"],
                        "airport_id": lead["airport_id"],
                        "flight_number": lead["flight_number"],
                        "movement_type": lead["movement_type"],
                        "flight_date": lead["flight_date"],
                        "source_a": lead["source"],
                        "source_a_record_id": lead["source_record_id"],
                        "source_a_raw_time": lead_raw_time,
                        "source_b": cand["source"],
                        "source_b_record_id": cand["source_record_id"],
                        "source_b_raw_time": cand_raw_time,
                        "time_difference_minutes": match_res["time_diff_minutes"],
                        "matching_rule": "COMPLETE_LINKAGE_DIAMETER",
                        "resolution_status": "FLAGGED_AMBIGUOUS_KEPT_SEPARATE",
                    })
                    continue

                if match_res["can_merge"]:
                    # Verified merge
                    stats["merged_verified_count"] += 1
                    diff_minutes = match_res["time_diff_minutes"]
                    audit_log.append({
                        "canonical_event_id": lead["event_id"],
                        "airport_id": lead["airport_id"],
                        "flight_number": lead["flight_number"],
                        "movement_type": lead["movement_type"],
                        "flight_date": lead["flight_date"],
                        "source_a": lead["source"],
                        "source_a_record_id": lead["source_record_id"],
                        "source_a_raw_time": lead_raw_time,
                        "source_b": cand["source"],
                        "source_b_record_id": cand["source_record_id"],
                        "source_b_raw_time": cand_raw_time,
                        "time_difference_minutes": diff_minutes,
                        "matching_rule": f"CONFIRMED_MATCH_CONF_{match_res['confidence_score']}",
                        "resolution_status": "MERGED_VERIFIED",
                    })

                    # Merge static metadata fields. A marketing
                    # listing must never donate its brand identity to
                    # the operating leg (Emirates EK2179 filling a
                    # flydubai FZ1115 record's airline fields).
                    cand_is_marketing = (
                        cand.get("record_nature") == "marketing_codeshare"
                        and lead.get("record_nature") != "marketing_codeshare")
                    for field in ("aircraft_registration", "aircraft_model", "aircraft_icao24",
                                  "airline_name", "airline_iata", "airline_icao",
                                  "connected_airport_iata", "connected_airport_icao",
                                  "connected_airport_name", "connected_country", "connected_city"):
                        if cand_is_marketing and field in (
                                "airline_name", "airline_iata", "airline_icao"):
                            continue
                        if not lead.get(field) and cand.get(field):
                            lead[field] = cand[field]
                        elif cand.get(field) and "flightradar24" in cand.get("source", "").lower() and field in ("aircraft_registration", "aircraft_icao24", "aircraft_model"):
                            lead[field] = cand[field]

                    # Merge actual arrival timestamps using source evidence priority
                    lead_arr_prio = get_timestamp_priority(lead.get("source"), bool(lead.get("actual_arr_time")))
                    cand_arr_prio = get_timestamp_priority(cand.get("source"), bool(cand.get("actual_arr_time")))
                    if not cand_is_marketing and cand.get("actual_arr_time") and (cand_arr_prio > lead_arr_prio or not lead.get("actual_arr_time")):
                        lead["actual_arr_time"] = cand["actual_arr_time"]
                        lead["raw_actual_arr_time"] = cand.get("raw_actual_arr_time")

                    # Merge actual departure timestamps using source evidence priority
                    lead_dep_prio = get_timestamp_priority(lead.get("source"), bool(lead.get("actual_dep_time")))
                    cand_dep_prio = get_timestamp_priority(cand.get("source"), bool(cand.get("actual_dep_time")))
                    if not cand_is_marketing and cand.get("actual_dep_time") and (cand_dep_prio > lead_dep_prio or not lead.get("actual_dep_time")):
                        lead["actual_dep_time"] = cand["actual_dep_time"]
                        lead["raw_actual_dep_time"] = cand.get("raw_actual_dep_time")

                    # Merge estimated arrival timestamps
                    if not cand_is_marketing and not lead.get("estimated_arr_time") and cand.get("estimated_arr_time"):
                        lead["estimated_arr_time"] = cand["estimated_arr_time"]
                        lead["raw_estimated_arr_time"] = cand.get("raw_estimated_arr_time")

                    # Merge estimated departure timestamps
                    if not cand_is_marketing and not lead.get("estimated_dep_time") and cand.get("estimated_dep_time"):
                        lead["estimated_dep_time"] = cand["estimated_dep_time"]
                        lead["raw_estimated_dep_time"] = cand.get("raw_estimated_dep_time")

                    # Upgrade status: confirmed physical operation overrides scheduled/active.
                    # A marketing codeshare listing is a commercial attribute,
                    # not evidence about the operating leg (same principle as
                    # record_nature below): its status must never override the
                    # operating record's status. Otherwise a cancelled EK2179
                    # listing erases a physically landed FZ1115 from every
                    # movement count. When exactly one side is marketing, the
                    # operating side's status wins outright.
                    cand_st = cand.get("flight_status")
                    lead_st = lead.get("flight_status")
                    status_prio = {
                        "cancelled": 5,
                        "diverted": 5,
                        "departed": 4,
                        "landed": 4,
                        "active": 2,
                        "scheduled": 1,
                        "unknown": 0,
                    }
                    lead_marketing = lead.get("record_nature") == "marketing_codeshare"
                    cand_marketing = cand.get("record_nature") == "marketing_codeshare"
                    # cancelled/diverted against landed/departed is a real
                    # source conflict; flag it for audit instead of letting
                    # the priority table resolve it silently.
                    status_conflict = (
                        {lead_st, cand_st} & {"cancelled", "diverted"}
                        and {lead_st, cand_st} & {"landed", "departed"}
                    )
                    if lead_marketing != cand_marketing:
                        lead["flight_status"] = lead_st if cand_marketing else cand_st
                    elif status_prio.get(cand_st, 0) > status_prio.get(lead_st, 0):
                        lead["flight_status"] = cand_st
                    elif lead.get("movement_type") == "departure" and lead_st == "landed" and cand_st == "departed":
                        lead["flight_status"] = "departed"

                    if lead["source"] != cand["source"] and cand["source"] not in lead["source"]:
                        lead["source"] = f"{lead['source']}+{cand['source']}"
                    # Union quality flags instead of replacing them: merging
                    # must not erase provenance such as republished_fr24
                    # (GACA republishes Flightradar24, so that merge is
                    # same-origin evidence, not independent verification).
                    flags = []
                    for raw_flags in (lead.get("quality_flags"), cand.get("quality_flags")):
                        for flag in str(raw_flags or "").split(";"):
                            flag = flag.strip()
                            if flag and flag not in flags:
                                flags.append(flag)
                    if "republished_fr24" in flags:
                        flags = [f for f in flags if f != "merged_cross_source_verified"]
                        merge_flag = "merged_same_origin_republished"
                    else:
                        merge_flag = "merged_cross_source_verified"
                    if merge_flag not in flags:
                        flags.append(merge_flag)
                    if status_conflict and "status_conflict_cancelled_vs_operated" not in flags:
                        flags.append("status_conflict_cancelled_vs_operated")
                    lead["quality_flags"] = ";".join(flags)

                    # Record nature inheritance: marketing_codeshare is a
                    # commercial listing attribute, not evidence about the
                    # operating leg, so it must never override an operating
                    # nature (physical/unverified/scheduled). A canonical
                    # stays marketing only if both sides are marketing.
                    # (Previously marketing outranked scheduled/unverified,
                    # poisoning e.g. XY377 with GF5952's nature and dropping
                    # it from total_movements.)
                    nature_rank = {
                        "physical_movement": 3,
                        "unverified_movement": 2,
                        "scheduled_service": 1,
                        "marketing_codeshare": 0,
                    }
                    lead_nature = lead.get("record_nature")
                    cand_nature = cand.get("record_nature")
                    if nature_rank.get(cand_nature, -1) > nature_rank.get(lead_nature, -1):
                        lead["record_nature"] = cand_nature
                    # Keep the absorbed marketing listing traceable instead
                    # of deleting it silently with the merged record.
                    if "marketing_codeshare" in (lead_nature, cand_nature) \
                            and lead.get("record_nature") != "marketing_codeshare":
                        flags = [f for f in str(lead.get("quality_flags") or "").split(";") if f]
                        if "has_marketing_codeshare_listing" not in flags:
                            flags.append("has_marketing_codeshare_listing")
                            lead["quality_flags"] = ";".join(flags)

                    if not lead.get("operating_flight_number") and cand.get("operating_flight_number"):
                        lead["operating_flight_number"] = cand["operating_flight_number"]
                    if not lead.get("operating_carrier") and cand.get("operating_carrier"):
                        lead["operating_carrier"] = cand["operating_carrier"]
                    # RB ACMI: marketing brand and operator stay in
                    # separate fields; invalid-format tail (XXB)
                    # never survives over a valid registration.
                    apply_acmi_carrier_fields(lead, cand)
                    prefer_valid_registration(lead, cand)

                    cluster.setdefault("members", [lead]).append(cand)
                    placed = True
                    break
                elif match_res["match_status"] == "CONFLICT_CONNECTED_AIRPORT":
                    # Record the rejection so a route conflict that used to
                    # merge silently is visible in the deduplication audit.
                    audit_log.append({
                        "canonical_event_id": lead["event_id"],
                        "airport_id": lead["airport_id"],
                        "flight_number": lead["flight_number"],
                        "movement_type": lead["movement_type"],
                        "flight_date": lead["flight_date"],
                        "source_a": lead["source"],
                        "source_a_record_id": lead["source_record_id"],
                        "source_a_raw_time": lead_raw_time,
                        "source_b": cand["source"],
                        "source_b_record_id": cand["source_record_id"],
                        "source_b_raw_time": cand_raw_time,
                        "time_difference_minutes": match_res["time_diff_minutes"],
                        "matching_rule": match_res["match_status"],
                        "resolution_status": "CONFLICT_KEPT_SEPARATE",
                    })
                elif match_res["match_status"] in ("POTENTIAL_MATCH_AMBIGUOUS_DELTA", "POTENTIAL_MATCH_LACKS_TIME"):
                    stats["flagged_ambiguous_count"] += 1
                    audit_log.append({
                        "canonical_event_id": lead["event_id"],
                        "airport_id": lead["airport_id"],
                        "flight_number": lead["flight_number"],
                        "movement_type": lead["movement_type"],
                        "flight_date": lead["flight_date"],
                        "source_a": lead["source"],
                        "source_a_record_id": lead["source_record_id"],
                        "source_a_raw_time": lead_raw_time,
                        "source_b": cand["source"],
                        "source_b_record_id": cand["source_record_id"],
                        "source_b_raw_time": cand_raw_time,
                        "time_difference_minutes": match_res["time_diff_minutes"],
                        "matching_rule": match_res["match_status"],
                        "resolution_status": "FLAGGED_AMBIGUOUS_KEPT_SEPARATE",
                    })
                elif match_res["match_status"] == "SPLIT_DISTINCT_LEG":
                    stats["split_distinct_leg_count"] += 1
                    audit_log.append({
                        "canonical_event_id": lead["event_id"],
                        "airport_id": lead["airport_id"],
                        "flight_number": lead["flight_number"],
                        "movement_type": lead["movement_type"],
                        "flight_date": lead["flight_date"],
                        "source_a": lead["source"],
                        "source_a_record_id": lead["source_record_id"],
                        "source_a_raw_time": lead_raw_time,
                        "source_b": cand["source"],
                        "source_b_record_id": cand["source_record_id"],
                        "source_b_raw_time": cand_raw_time,
                        "time_difference_minutes": match_res["time_diff_minutes"],
                        "matching_rule": "TIME_DIFF_GT_180M",
                        "resolution_status": "SPLIT_DISTINCT_LEG",
                    })

            if not placed:
                merged_clusters.append({"lead": cand, "members": [cand]})

        for cluster in merged_clusters:
            canonical_events.append(cluster["lead"])

    # Ensure all canonical events have strictly unique event_ids
    seen_ids = set()
    for idx, ce in enumerate(canonical_events):
        if ce["event_id"] in seen_ids:
            ce["event_id"] = f"{ce['event_id']}_{idx}"
        seen_ids.add(ce["event_id"])

    canonical_events.sort(key=lambda x: (x["airport_id"], x["flight_date"], x["movement_type"], x["flight_number"]))
    return canonical_events, audit_log, stats

# 5. Master Ingestion Loader for All Syrian Airports
def load_and_normalize_all_events() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    all_raw_events = []

    # A. Official airport portals: legacy board files (historical
    # series, DAM/ALP/KAC) plus GACA FR24-republished files
    # (DAM/ALP/DEZ, new series with its own source identity).
    for filename, apt_id in [
        ("damairport_official_flights_raw.json", "DAM"),
        ("alpairport_official_flights_raw.json", "ALP"),
        ("qamishliairport_official_flights_raw.json", "KAC"),
        ("gaca_fr24_dam_flights_raw.json", "DAM"),
        ("gaca_fr24_alp_flights_raw.json", "ALP"),
        ("gaca_fr24_dez_flights_raw.json", "DEZ"),
    ]:
        off_file = RAW_DATA_DIR / filename
        if off_file.exists():
            with open(off_file, "r", encoding="utf-8") as f:
                d = json.load(f)
                flist = d.get("flights", []) if isinstance(d, dict) else d
                all_raw_events.extend(
                    normalize_official_portal_flights(flist, apt_id))

    # C. AviationStack Live Data (capture scope DAM+ALP, quota-bound)
    for code, apt_id in [("dam", "DAM"), ("alp", "ALP")]:
        for direction, movement in [("departures", "departure"),
                                    ("arrivals", "arrival")]:
            as_file = RAW_DATA_DIR / f"aviationstack_{code}_{direction}_raw.json"
            if as_file.exists():
                with open(as_file, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    all_raw_events.extend(
                        normalize_aviationstack(d.get("data", []), movement, apt_id))

    # D. Flightradar24 for Syrian Airports (DAM, ALP, DEZ, etc.)
    for code, apt_id in [("dam", "DAM"), ("alp", "ALP"), ("dez", "DEZ"), ("ltk", "LTK"), ("kac", "KAC")]:
        fr_dep = RAW_DATA_DIR / f"flightradar24_{code}_departures_raw.json"
        fr_arr = RAW_DATA_DIR / f"flightradar24_{code}_arrivals_raw.json"
        if fr_dep.exists():
            with open(fr_dep, "r", encoding="utf-8") as f:
                d = json.load(f)
                all_raw_events.extend(normalize_flightradar24(d, "departure", apt_id))
        if fr_arr.exists():
            with open(fr_arr, "r", encoding="utf-8") as f:
                d = json.load(f)
                all_raw_events.extend(normalize_flightradar24(d, "arrival", apt_id))

    # Run conservative deduplication with full audit logging
    canonical_events, audit_log, stats = deduplicate_with_audit(all_raw_events)
    return canonical_events, audit_log, stats
