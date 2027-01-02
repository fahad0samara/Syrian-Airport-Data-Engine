import json
import os
from pathlib import Path
from typing import Optional, List
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Query, HTTPException, Response
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
import sqlite3

from src.config import (
    BASE_DIR,
    PROCESSED_DATA_DIR,
    REPORTS_DIR,
    STATIC_DIR,
    RAW_DATA_DIR,
    DB_PATH,
    AIRPORT_IATA,
    AIRPORT_ICAO,
    AIRPORT_NAME,
    SYRIAN_AIRPORTS_REGISTRY,
)
from src.airline_names import count_unique_airlines
from src.database import get_connection
from src.freshness import assess_source, derive_overall_status
from src.time_utils import normalize_timestamp_to_utc  # noqa: F401  (re-exported)
from src.timestamp_provenance import (
    correct_flight_record_semantics,
    correct_evidence_item,
    MISLABELED_EVIDENCE_MAP,
    resolve_defensible_movement_identity,
)

app = FastAPI(
    title="Syrian Airport Data Engine & Damascus Deep-Dive",
    description="Empirical flight operations database and analytical engine for all Syrian airports with a Damascus International Airport deep-dive layer.",
    version="2.0.0"
)

# CORS: never combine a wildcard origin with credentials. Set
# ALLOWED_ORIGINS to a comma-separated list of trusted origins in
# production, e.g. ALLOWED_ORIGINS=https://example.com,https://www.example.com
_allowed_origins_env = os.environ.get("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = (
    [origin.strip() for origin in _allowed_origins_env.split(",") if origin.strip()]
    if _allowed_origins_env
    else ["http://localhost:8000", "http://127.0.0.1:8000"]
)

# The API is read-only (GET endpoints only, no cookies), so CORS is
# least-privilege: GET from explicit origins, no credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["Accept"],
)

# Compress larger responses (dashboards, flight lists) when the client
# accepts gzip; small responses such as /health stay untouched.
app.add_middleware(GZipMiddleware, minimum_size=1024)


class SecurityAndCacheHeadersMiddleware:
    """Pure-ASGI middleware adding security and cache headers.

    Security headers are added to every HTTP response. Cache policy:
    static assets may be cached for an hour, dashboard HTML must
    revalidate so UI updates show immediately, health/export responses
    are never stored, and other successful GET API responses get a
    short shared cache. Payloads are never modified.
    """

    _SECURITY_HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"same-origin"),
        (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
        # Light CSP that does not break the current inline scripts/styles
        # or Google Fonts; a strict script-src waits for frontend unification.
        (b"content-security-policy",
         b"frame-ancestors 'none'; base-uri 'self'; object-src 'none'"),
    )
    _DASHBOARD_PATHS = {"/", "/data", "/monitor", "/air-traffic"}

    def __init__(self, app):
        self.app = app

    def _cache_control(self, path, method, status):
        if method != "GET" or status != 200:
            return None
        if path.startswith("/static/"):
            return b"public, max-age=3600"
        if path in self._DASHBOARD_PATHS:
            return b"no-cache"
        if path == "/health" or "/export" in path:
            return b"no-store"
        if path.startswith("/api/"):
            return b"public, max-age=60"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {name.lower() for name, _ in headers}
                for name, value in self._SECURITY_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                # HSTS only over HTTPS (direct or via a trusted proxy header)
                forwarded_proto = dict(scope.get("headers") or []).get(
                    b"x-forwarded-proto", b""
                )
                if scope.get("scheme") == "https" or forwarded_proto == b"https":
                    if b"strict-transport-security" not in present:
                        headers.append(
                            (b"strict-transport-security",
                             b"max-age=31536000; includeSubDomains")
                        )
                if b"cache-control" not in present:
                    cache_control = self._cache_control(
                        scope.get("path", ""),
                        scope.get("method", ""),
                        message.get("status", 0),
                    )
                    if cache_control:
                        headers.append((b"cache-control", cache_control))
            await send(message)

        await self.app(scope, receive, send_with_headers)


# Added last so it wraps CORS/GZip and headers also cover preflight and
# compressed responses.
app.add_middleware(SecurityAndCacheHeadersMiddleware)

# Static files for Data Tab UI
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

from src.archived_fids_analytics import router as archived_fids_router
app.include_router(archived_fids_router)

from src.archived_fids_history_api import router as archived_fids_history_router
app.include_router(archived_fids_history_router)

from src.air_traffic_api import router as air_traffic_router
app.include_router(air_traffic_router)

@app.get("/health")
def health_check():
    """Lightweight liveness probe (no database or dataset access)."""
    return {"status": "ok"}

@app.get("/", response_class=HTMLResponse)
@app.get("/data", response_class=HTMLResponse)
def get_data_tab():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return index_file.read_text(encoding="utf-8")
    return "<h1>Syrian Airport Data Engine</h1><p>Data tab UI loading...</p>"

@app.get("/api/witness/flyitaly-damascus")
def get_flyitaly_damascus_witness():
    """FlyItalyADSB partial observed sample for Damascus (OSDI) only.

    Separate CC BY-SA 4.0 derived file (see DATA_LICENSE.md): a
    receiver-network sample, not an airport total, with arrivals
    under-observed and no coverage percentage.  Never summed with
    the scheduled / commercially observed / unconfirmed / marketing
    categories.  Aleppo and Latakia have no witness yet in the file.
    """
    witness_file = PROCESSED_DATA_DIR / "flyitaly_damascus_witness.json"
    if not witness_file.exists():
        raise HTTPException(
            status_code=404,
            detail="FlyItalyADSB Damascus witness file not captured yet; "
                   "absence is not zero movements.")
    return json.loads(witness_file.read_text(encoding="utf-8"))

@app.get("/api/airports")
def get_airports():
    """
    Returns official Syrian aerodromes registry from the database.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM airports ORDER BY airport_type, name;")
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            if r.get("runways_json"):
                try:
                    r["runways"] = json.loads(r["runways_json"])
                except (json.JSONDecodeError, TypeError):
                    r["runways"] = []
    return rows

@app.get("/api/airport")
def get_airport_info(airport_id: str = Query("DAM", description="Airport identifier e.g. DAM, ALP, DEZ")):
    """
    Returns detailed airport specifications and runway dimensions.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM airports WHERE airport_id = ? OR iata_code = ? OR icao_code = ?;",
                       (airport_id.upper(), airport_id.upper(), airport_id.upper()))
        row = cursor.fetchone()
        if row:
            res = dict(row)
            res["ident"] = res.get("icao_code", "OSDI")
            if res.get("runways_json"):
                try:
                    res["runways"] = json.loads(res["runways_json"])
                except (json.JSONDecodeError, TypeError):
                    res["runways"] = []
            return res

    if airport_id.upper() in SYRIAN_AIRPORTS_REGISTRY:
        reg = dict(SYRIAN_AIRPORTS_REGISTRY[airport_id.upper()])
        reg["ident"] = reg.get("icao_code", "OSDI")
        return reg

    raise HTTPException(status_code=404, detail=f"Airport '{airport_id}' not found in registry.")

def _geo_events():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT airport_id, connected_airport_iata, connected_airport_icao,"
            " record_nature, movement_type, flight_date FROM flight_events"
        ).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/geo/airports")
@app.get("/api/geo/airports.geojson")
def get_geo_airports(
    record_nature: Optional[str] = Query(
        None, pattern="^(scheduled_service|physical_movement|marketing_codeshare|unverified_movement)$"),
):
    """GeoJSON points: Syrian registry + connected airports (WGS84).

    Coordinates from OurAirports (public domain); see reference metadata.
    Airports without events are flagged no_event_data_in_window, not zero.
    """
    from src.geojson_layer import build_airports_geojson
    return build_airports_geojson(_geo_events(), record_nature=record_nature)

@app.get("/api/geo/routes")
@app.get("/api/geo/routes.geojson")
def get_geo_routes(
    record_nature: Optional[str] = Query(
        None, pattern="^(scheduled_service|physical_movement|marketing_codeshare|unverified_movement)$"),
    airport_id: Optional[str] = Query(None, description="Only links touching this airport key, e.g. DAM"),
):
    """GeoJSON schematic great-circle route links with per-nature counts.

    Lines are schematic arcs between airport reference points, not flown
    tracks. Unresolved code pairs are listed in metadata, never dropped
    silently or guessed.
    """
    from src.geojson_layer import build_routes_geojson
    return build_routes_geojson(_geo_events(), record_nature=record_nature,
                                airport_id=airport_id)

def _enrich_flight_records(rows: list, conn: sqlite3.Connection) -> list:
    """
    Enriches flight event records with evidence transparency fields.
    Preserves all existing keys for backward compatibility.
    """
    if not rows:
        return rows

    event_ids = [r["event_id"] for r in rows if r.get("event_id")]
    ev_info = {}
    if event_ids:
        placeholders = ",".join(["?"] * len(event_ids))
        cursor = conn.cursor()
        try:
            cursor.execute(f"""
                SELECT event_id, COUNT(*) as ev_count, COUNT(DISTINCT source_name) as prov_count,
                       MAX(snapshot_path) as snapshot_path, MAX(raw_timestamp) as raw_ts
                FROM v_active_evidence
                WHERE event_id IN ({placeholders})
                GROUP BY event_id
            """, event_ids)
            for er in cursor.fetchall():
                ev_info[er[0]] = {
                    "ev_count": er[1],
                    "prov_count": er[2],
                    "snapshot_path": er[3],
                    "raw_ts": er[4]
                }
        except sqlite3.OperationalError:
            pass

    tz_dam = ZoneInfo("Asia/Damascus")

    for r in rows:
        correct_flight_record_semantics(r)
        eid = r.get("event_id")
        ev = ev_info.get(eid, {})
        nature = r.get("record_nature")

        if nature == "physical_movement":
            evidence_level = "commercial_status_corroborated"
        elif nature in ("scheduled_service", "scheduled_timetable"):
            evidence_level = "scheduled_timetable_display"
        elif nature == "marketing_codeshare":
            evidence_level = "commercial_partner_listing"
        elif nature == "unverified_movement":
            evidence_level = "unverified_claim"
        else:
            evidence_level = "unknown"

        actual_ts = r.get("actual_dep_time") if r.get("movement_type") == "departure" else r.get("actual_arr_time")
        if not actual_ts:
            actual_ts = r.get("actual_dep_time") or r.get("actual_arr_time") or None

        estimated_ts = r.get("estimated_dep_time") if r.get("movement_type") == "departure" else r.get("estimated_arr_time")
        if not estimated_ts:
            estimated_ts = r.get("estimated_dep_time") or r.get("estimated_arr_time") or None

        # Source observation timestamp: raw sensor/feed timestamp only. Ingestion timestamps are strictly separated.
        raw_source_obs_ts = ev.get("raw_ts") or r.get("raw_actual_dep_time") or r.get("raw_actual_arr_time") or r.get("raw_estimated_dep_time") or r.get("raw_estimated_arr_time") or None
        normalized_source_obs_ts = normalize_timestamp_to_utc(raw_source_obs_ts)
        ingested_at = r.get("created_at") or None

        prov_cnt = ev.get("prov_count", 1 if r.get("source") else 0)
        # Deduplicated active observations count for this event
        indep_obs_cnt = ev.get("ev_count", 1 if r.get("source") else 0)
        # Upstream commercial aggregators lack verified separate sensor hardware
        indep_prov_cnt = None

        # Date Semantics:
        # scheduled_flight_date: Timetable/flight board scheduled operational calendar date.
        # actual_movement_date: Local calendar date strictly when genuine physical movement occurred (null if unobserved or estimated).
        # estimated_movement_date: Local calendar date derived from estimated timestamps.
        # flight_date: Preserved backward-compatible primary key date representing scheduled operational day.
        r["scheduled_flight_date"] = r.get("flight_date")
        actual_local_date = None
        ref_actual_ts = normalized_source_obs_ts if (nature == "physical_movement" and normalized_source_obs_ts) else actual_ts
        if ref_actual_ts and actual_ts:
            try:
                dt_utc = datetime.fromisoformat(ref_actual_ts.replace("Z", "+00:00"))
                actual_local_date = dt_utc.astimezone(tz_dam).date().isoformat()
            except (ValueError, OverflowError):
                actual_local_date = None
        r["actual_movement_date"] = actual_local_date

        estimated_local_date = None
        if estimated_ts:
            try:
                dt_utc = datetime.fromisoformat(estimated_ts.replace("Z", "+00:00"))
                estimated_local_date = dt_utc.astimezone(tz_dam).date().isoformat()
            except (ValueError, OverflowError):
                estimated_local_date = None
        r["estimated_movement_date"] = estimated_local_date

        r["geographic_scope"] = r.get("airport_id")
        r["evidence_level"] = evidence_level
        r["event_classification"] = "commercially_reported_operational_event" if nature == "physical_movement" else (nature or "unknown")
        r["provider_count"] = prov_cnt
        r["independent_observation_count"] = indep_obs_cnt
        r["independent_provider_count"] = indep_prov_cnt
        r["runway_movement_evidence"] = None
        r["source_observed_at"] = normalized_source_obs_ts
        r["source_observed_at_raw"] = str(raw_source_obs_ts) if raw_source_obs_ts is not None else None
        r["source_timestamp"] = normalized_source_obs_ts  # backward compatibility for V2.20
        r["ingested_at"] = ingested_at
        r["actual_timestamp"] = actual_ts
        r["estimated_timestamp"] = estimated_ts
        r["source_snapshot"] = ev.get("snapshot_path") or r.get("source_record_id") or None

    return rows

@app.get("/api/flights")
def get_flights(
    airport_id: Optional[str] = Query(None, description="Filter by airport ID (DAM, ALP, DEZ, etc.) or omit for all"),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    movement_type: Optional[str] = Query(None, description="arrival or departure"),
    status: Optional[str] = Query(None, description="landed, active, scheduled, cancelled, diverted"),
    airline: Optional[str] = Query(None, description="Filter by airline name or code"),
    route_type: Optional[str] = Query(None, description="domestic or international"),
    record_nature: Optional[str] = Query(None, description="physical_movement, marketing_codeshare, scheduled_service, unverified_movement"),
    evidence_level: Optional[str] = Query(None, description="commercial_status_corroborated, scheduled_timetable_display, commercial_partner_listing, unverified_claim"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0)
):
    query = "SELECT * FROM flight_events WHERE 1=1"
    params = []

    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if date:
        query += " AND flight_date = ?"
        params.append(date)
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    if movement_type:
        query += " AND movement_type = ?"
        params.append(movement_type.lower())
    if status:
        query += " AND flight_status = ?"
        params.append(status.lower())
    if record_nature:
        rn = record_nature.lower()
        if rn in ("commercially_reported_operational_event", "commercially_reported"):
            rn = "physical_movement"
        query += " AND record_nature = ?"
        params.append(rn)
    if evidence_level:
        el = evidence_level.lower()
        if el == "commercial_status_corroborated":
            query += " AND record_nature = 'physical_movement'"
        elif el == "scheduled_timetable_display":
            query += " AND record_nature = 'scheduled_service'"
        elif el == "commercial_partner_listing":
            query += " AND record_nature = 'marketing_codeshare'"
        elif el == "unverified_claim":
            query += " AND record_nature = 'unverified_movement'"
    if airline:
        query += " AND (airline_name LIKE ? OR airline_iata = ? OR airline_icao = ?)"
        params.extend([f"%{airline}%", airline.upper(), airline.upper()])
    if route_type:
        query += " AND route_type = ?"
        params.append(route_type.lower())

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]

        query += " ORDER BY flight_date DESC, (scheduled_dep_time || scheduled_arr_time) ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r.pop("raw_json", None)

        rows = _enrich_flight_records(rows, conn)

    return {
        "airport_filter": airport_id or "all_syrian_airports",
        "total": total_count,
        "total_matching": total_count,
        "limit": limit,
        "offset": offset,
        "flights": rows,
        "data": rows
    }

@app.get("/api/events/{event_id}")
def get_event_detail(event_id: str):
    """
    Returns full details for a canonical flight event by event_id.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM flight_events WHERE event_id = ?", (event_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Flight event '{event_id}' not found")
        data = dict(row)
        data.pop("raw_json", None)
        enriched = _enrich_flight_records([data], conn)
        return enriched[0]

@app.get("/api/events/{event_id}/evidence")
def get_event_evidence(
    event_id: str,
    include_retracted: bool = Query(False, description="Include retracted observations in historical audit trail"),
    forensic: bool = Query(False, description="Include forensic audit details, raw field mappings, and correction history")
):
    """
    Returns empirical evidence supporting a flight event.
    Active evidence is queried from v_active_evidence.
    Retracted observations are retained in the historical audit trail.
    All evidence rows expose both their immutable original classification and their
    corrected semantic interpretation with full provenance and correction history.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT count(*) FROM sqlite_master WHERE type = 'view' AND name = 'v_active_evidence';")
        has_view = cursor.fetchone()[0] > 0

        if has_view:
            if include_retracted:
                cursor.execute("""
                    SELECT ee.*,
                           CASE WHEN ae.evidence_id IS NOT NULL THEN 'active' ELSE 'retracted' END as ledger_status,
                           er.reason as retraction_reason,
                           er.observed_at as retracted_at,
                           er.actor as retracted_by
                    FROM event_evidence ee
                    LEFT JOIN v_active_evidence ae ON ee.evidence_id = ae.evidence_id
                    LEFT JOIN (
                        SELECT evidence_id, reason, observed_at, actor
                        FROM (
                            SELECT evidence_id, reason, observed_at, actor, action,
                                   ROW_NUMBER() OVER (PARTITION BY evidence_id ORDER BY sequence_num DESC) as rn
                            FROM evidence_retractions
                        ) WHERE rn = 1 AND action = 'retract'
                    ) er ON ee.evidence_id = er.evidence_id
                    WHERE ee.event_id = ?
                    ORDER BY ee.observed_at ASC;
                """, (event_id,))
            else:
                cursor.execute("""
                    SELECT *, 'active' as ledger_status
                    FROM v_active_evidence
                    WHERE event_id = ?
                    ORDER BY observed_at ASC;
                """, (event_id,))
        else:
            cursor.execute("SELECT *, 'active' as ledger_status FROM event_evidence WHERE event_id = ?;", (event_id,))

        raw_rows = [dict(r) for r in cursor.fetchall()]

    rows = [correct_evidence_item(r) for r in raw_rows]
    active_count = sum(1 for r in rows if r.get("ledger_status") == "active")
    retracted_count = sum(1 for r in rows if r.get("ledger_status") == "retracted")
    corrected_count = sum(1 for r in rows if r.get("is_estimated"))

    return {
        "event_id": event_id,
        "evidence_count": len(rows),
        "active_count": active_count,
        "retracted_count": retracted_count,
        "corrected_count": corrected_count,
        "has_mislabeled_evidence": corrected_count > 0,
        "forensic_mode": forensic,
        "include_retracted": include_retracted,
        "evidence": rows,
        "data": rows
    }

@app.get("/api/evidence/audit")
@app.get("/api/evidence/corrections")
def get_evidence_audit():
    """
    Forensic audit endpoint exposing all 76 mislabeled evidence records originally
    classified as adsb_takeoff or adsb_touchdown but derived from upstream estimated timestamps.
    Preserves the immutable event_evidence database ledger while providing complete correction history.
    """
    records = list(MISLABELED_EVIDENCE_MAP.values())
    takeoff_cnt = sum(1 for r in records if "takeoff" in r.get("original_evidence_type", ""))
    touchdown_cnt = sum(1 for r in records if "touchdown" in r.get("original_evidence_type", ""))

    return {
        "audit_version": "2.20.6-mislabeled-evidence-audit",
        "total_mislabeled_evidence_records": len(records),
        "original_takeoffs_reclassified": takeoff_cnt,
        "original_touchdowns_reclassified": touchdown_cnt,
        "immutable_ledger_policy": "Original event_evidence rows remain strictly unmodified under cryptographic baseline invariants. Semantic corrections are applied at read time with visible audit trails.",
        "records": records
    }


@app.get("/api/movements/daily")
def get_daily_movements(
    airport_id: Optional[str] = Query("DAM", description="Airport identifier e.g. DAM, ALP, DEZ, or 'all'"),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
):
    """
    Returns independent daily movements per airport.
    """
    query = "SELECT * FROM daily_airport_movements WHERE 1=1"
    params = []

    if airport_id and airport_id.lower() != "all":
        query += " AND airport_id = ?"
        params.append(airport_id.upper())

    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)

    query += " ORDER BY flight_date ASC, airport_id ASC"

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]

    for r in rows:
        # A scheduled-only day has no observation: completed movements and
        # distinct aircraft are unknown (null), not zero.
        if not ((r.get("landed_count") or 0) + (r.get("departed_count") or 0)
                + (r.get("active_count") or 0)):
            r["completed_movements"] = None
            r["unique_aircraft_count"] = None
        # total_movements mixes scheduled and observed records; the
        # honest name travels beside it.
        r["captured_record_count"] = r.get("total_movements")
        # Legacy state snapshots labelled days "complete_verified" /
        # "observed" / "incomplete" from mere record presence. Presence
        # of records proves nothing about coverage completeness, and a
        # mostly-scheduled day is not "verified": restate the label as
        # what the data actually shows (which directions are present),
        # matching the aggregator, until the next publish rewrites it.
        if r.get("coverage_status") in (
                "complete_verified", "observed", "incomplete"):
            if (r.get("arrival_count") or 0) > 0 and \
                    (r.get("departure_count") or 0) > 0:
                r["coverage_status"] = "both_directions_present"
            elif (r.get("arrival_count") or 0) > 0 or \
                    (r.get("departure_count") or 0) > 0:
                r["coverage_status"] = "single_direction_only"
            else:
                r["coverage_status"] = "no_records_present"

    return {
        "airport_id": airport_id or "all",
        "total_days": len(rows),
        "count": len(rows),
        "counting_note": (
            "total_movements mixes scheduled timetable records with "
            "commercially observed movements; read scheduled_count and "
            "completed_movements separately. A scheduled record does "
            "not prove the flight operated, and coverage_status only "
            "states which directions are present -- no day is "
            "'complete' or 'verified' from record presence alone."),
        "daily_movements": rows,
        "data": rows
    }

@app.get("/api/movements/multi-airport")
@app.get("/api/movements/historical-2024")
def get_historical_2024(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    movement_type: Optional[str] = Query(None),
    limit: Optional[int] = Query(None),
    offset: Optional[int] = Query(None),
):
    """
    Returns Syria Economic Monitor 2024 multi-airport gateway series (DAM_ALP_LTK).
    Scope is explicitly marked to prevent conflating with single-airport data.
    """
    query = "SELECT * FROM historical_daily_movements_2024 WHERE 1=1"
    params = []

    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    if movement_type:
        query += " AND movement_type = ?"
        params.append(movement_type.lower())

    query += " ORDER BY flight_date ASC, movement_type ASC"
    if limit is not None:
        query += f" LIMIT {limit}"
        if offset is not None:
            query += f" OFFSET {offset}"

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]

    status_composition = {}
    for col in ("active", "cancelled", "diverted", "landed",
                "scheduled", "unknown"):
        status_composition[col] = sum(r.get(col) or 0 for r in rows)
    return {
        "status_composition": status_composition,
        "partial_final_month": {
            "month": "2024-10", "through": "2024-10-15",
            "note": "October 2024 is partial (1-15 Oct only) and must "
                    "not be compared with complete months."},
        "record_unit_note": "total counts daily rows: 289 days x 2 "
                            "directions = 578 rows, not 578 days.",
        "dataset_name": "Syria Economic Monitor 2024 Gateway Operations Time Series",
        "scope": "DAM_ALP_LTK",
        "included_airports": ["DAM", "ALP", "LTK"],
        "data_category": "regional_aggregate",
        "is_dam_specific": False,
        "movement_nature": "aggregate_gateway_operations_by_status",
        "source": "Syria Economic Monitor (World Bank / Data Partnership)",
        "earliest_observed_date": "2024-01-01",
        "latest_observed_date": "2024-10-15",
        "total": len(rows),
        "count": len(rows),
        "warning": "The 2024 DAM_ALP_LTK series is a three-airport aggregate covering Damascus (DAM), Aleppo (ALP), and Latakia (LTK) combined. Zero DAM-specific disaggregation is available in source data. Cannot be used as DAM-specific movement counts.",
        "records": rows,
        "data": rows
    }

@app.get("/api/movements/observed")
@app.get("/api/movements/verified", deprecated=True)
@app.get("/api/movements/operational")
@app.get("/api/movements/commercially-reported")
def get_observed_movements(
    airport_id: Optional[str] = Query(None, description="Filter by airport ID (DAM, ALP, DEZ, etc.) or omit for all"),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    movement_type: Optional[str] = Query(None, description="arrival or departure"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0)
):
    """
    Returns commercially reported operational aircraft events (airline operational status updates
    with actual departure/arrival timestamps cross-matched from commercial feeds).
    Marketing codeshares and unverified schedule-only records are excluded.
    Direct on-field runway sensor telemetry remains pending.

    Canonical path is /api/movements/observed: these records are
    commercially observed, not independently "verified" -- the old
    /api/movements/verified alias is deprecated for that reason.
    """
    query = "SELECT * FROM flight_events WHERE record_nature = 'physical_movement'"
    params = []

    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if date:
        query += " AND flight_date = ?"
        params.append(date)
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    if movement_type:
        query += " AND movement_type = ?"
        params.append(movement_type.lower())

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]

        query += " ORDER BY flight_date DESC, (actual_dep_time || actual_arr_time || scheduled_dep_time || scheduled_arr_time) ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r.pop("raw_json", None)

        rows = _enrich_flight_records(rows, conn)

    return {
        "record_nature": "physical_movement",
        "canonical_endpoint": "/api/movements/observed",
        "deprecated_aliases": ["/api/movements/verified"],
        "event_classification": "commercially_reported_operational_event",
        "description": "Commercially reported operational events with actual departure/arrival status timestamps (excluding marketing codeshares and unverified schedule-only records). Direct on-ground runway sensor telemetry is pending.",
        "airport_filter": airport_id or "all_syrian_airports",
        "total": total_count,
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "movements": rows,
        "data": rows
    }

@app.get("/api/movements/comparison")
def get_movements_comparison(
    airport_id: Optional[str] = Query("DAM", description="Airport identifier e.g. DAM, ALP, DEZ, or 'all'"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
):
    """
    Returns comparative breakdown of scheduled timetable services vs commercially reported operational events.
    """
    query = """
        SELECT flight_date, airport_id,
               SUM(CASE WHEN record_nature = 'physical_movement' THEN 1 ELSE 0 END) as commercial_operational_event_count,
               SUM(CASE WHEN record_nature = 'scheduled_service' THEN 1 ELSE 0 END) as scheduled_record_count,
               SUM(CASE WHEN record_nature = 'marketing_codeshare' THEN 1 ELSE 0 END) as codeshare_record_count,
               SUM(CASE WHEN record_nature = 'unverified_movement' THEN 1 ELSE 0 END) as unverified_count,
               COUNT(DISTINCT CASE WHEN record_nature = 'physical_movement' THEN COALESCE(NULLIF(operating_flight_number, ''), flight_number) END) as unique_operating_flight_count,
               -- Each canonical physical row is one resolved leg.
               -- COUNT(DISTINCT flight_number) collapsed morning and
               -- evening rotations of the same service into one leg.
               SUM(CASE WHEN record_nature = 'physical_movement' THEN 1 ELSE 0 END) as resolved_commercial_movement_count,
               COUNT(*) as total_record_count
        FROM flight_events
        WHERE 1=1
    """
    params = []
    if airport_id and airport_id.lower() != "all":
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    query += " GROUP BY flight_date, airport_id ORDER BY flight_date ASC"

    codeshare_query = """
        SELECT 
            c.flight_date, c.airport_id,
            SUM(CASE WHEN p.flight_number IS NOT NULL THEN 1 ELSE 0 END) as matched,
            COUNT(DISTINCT CASE WHEN p.flight_number IS NULL THEN
                c.airport_id || '_' || c.flight_date || '_' || c.movement_type || '_'
                || COALESCE(NULLIF(c.operating_flight_number, ''), c.flight_number)
                || '_' || COALESCE(substr(COALESCE(c.scheduled_dep_time, c.scheduled_arr_time), 1, 13), '')
            END) as ambiguous_candidates,
            SUM(CASE WHEN p.flight_number IS NULL THEN 1 ELSE 0 END) as unmatched_rows
        FROM flight_events c
        LEFT JOIN (
            SELECT DISTINCT flight_date, airport_id, movement_type, flight_number,
                   connected_airport_iata
            FROM flight_events
            WHERE record_nature = 'physical_movement'
        ) p
          ON c.flight_date = p.flight_date
         AND c.airport_id = p.airport_id
         AND c.movement_type = p.movement_type
         AND REPLACE(UPPER(COALESCE(c.operating_flight_number, '')), ' ', '')
             = REPLACE(UPPER(p.flight_number), ' ', '')
         AND (c.connected_airport_iata IS NULL OR c.connected_airport_iata = ''
              OR p.connected_airport_iata IS NULL OR p.connected_airport_iata = ''
              OR UPPER(c.connected_airport_iata) = UPPER(p.connected_airport_iata))
        WHERE c.record_nature = 'marketing_codeshare'
    """
    cs_params = []
    if airport_id and airport_id.lower() != "all":
        codeshare_query += " AND c.airport_id = ?"
        cs_params.append(airport_id.upper())
    if start_date:
        codeshare_query += " AND c.flight_date >= ?"
        cs_params.append(start_date)
    if end_date:
        codeshare_query += " AND c.flight_date <= ?"
        cs_params.append(end_date)
    codeshare_query += " GROUP BY c.flight_date, c.airport_id"

    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        raw_rows = [dict(r) for r in cursor.fetchall()]

        cursor.execute(codeshare_query, cs_params)
        cs_map = {(r["flight_date"], r["airport_id"]): (r["matched"] or 0, r["ambiguous_candidates"] or 0, r["unmatched_rows"] or 0) for r in cursor.fetchall()}

    with get_connection() as conn:
        cursor = conn.cursor()
        comp_query = ("SELECT flight_status, COUNT(*) FROM flight_events "
                      "WHERE record_nature = 'scheduled_service'")
        comp_params = []
        if airport_id and airport_id.lower() != "all":
            comp_query += " AND airport_id = ?"
            comp_params.append(airport_id.upper())
        comp_query += " GROUP BY flight_status"
        cursor.execute(comp_query, comp_params)
        scheduled_status_composition = dict(cursor.fetchall())

    rows = []
    for r in raw_rows:
        key = (r["flight_date"], r["airport_id"])
        matched_cs, ambig_candidates, unmatched_cs_rows = cs_map.get(key, (0, 0, 0))
        # Absence of observation is not zero movement: on a day with no
        # physical_movement records the derived operating/movement counts
        # are unknown (null), while raw record counts stay numeric.
        observed = (r["commercial_operational_event_count"] or 0) > 0
        unique_operating = r["unique_operating_flight_count"] if observed else None
        resolved = r["resolved_commercial_movement_count"] if observed else None

        item = {
            "flight_date": r["flight_date"],
            "airport_id": r["airport_id"],
            "total_records": r["total_record_count"],
            "source_record_count": r["total_record_count"],
            "scheduled_record_count": r["scheduled_record_count"],
            "scheduled_service_count": r["scheduled_record_count"],
            "commercial_operational_event_count": r["commercial_operational_event_count"],
            "observed_physical_movement_count": r["commercial_operational_event_count"],
            "unverified_movement_count": r["unverified_count"],
            "marketing_codeshare_count": r["codeshare_record_count"],
            "codeshare_record_count": r["codeshare_record_count"],
            "matched_codeshare_record_count": matched_cs,
            "unmatched_codeshare_record_count": unmatched_cs_rows,
            "unverified_record_count": r["unverified_count"],
            "unique_operating_flight_count": unique_operating,
            "resolved_commercial_movement_count": resolved,
            "confirmed_unique_movement_count": resolved,
            "ambiguous_movement_identity_count": ambig_candidates,
            "unique_flight_movement_count": resolved,
            # unique_event_count is what the site column
            # "unique operating flights" displays: it must be the
            # resolved distinct movement count, never COUNT(*) over
            # scheduled+codeshare+unverified rows of the same leg.
            # The raw row count stays available as total_records.
            "observed_unique_movement_count": resolved,
            "unique_event_count": resolved,
            "codeshare_matched_to_operating_flight": matched_cs,
            "codeshare_ambiguous_or_unmatched": ambig_candidates,
            "scheduled_count": r["scheduled_record_count"],
            "commercially_reported_count": r["commercial_operational_event_count"],
            "codeshare_count": r["codeshare_record_count"],
            "unverified_count": r["unverified_count"],
            "total_events": r["total_record_count"],
            "observation_status": "observed" if observed else "no_operational_observation",
        }
        rows.append(item)

    return {
        "airport_id": airport_id or "all",
        "total_days": len(rows),
        "scheduled_status_composition": scheduled_status_composition,
        "comparison": rows,
        "warning": "Commercially reported events represent airline operational status updates, not physical runway radar sensor contacts. Marketing codeshares represent partner listings for existing operating aircraft and are not added to operational flight totals.",
        "field_definitions": {
            "total_records": "Total raw database event records for the airport and date across all categories.",
            "source_record_count": "Total raw/canonical database event records for the airport and date across all categories.",
            "scheduled_service_count": "Number of published commercial timetable slots (counting unit: scheduled timetable display records).",
            "scheduled_record_count": "Number of published commercial timetable slots (record_nature = 'scheduled_service').",
            "commercial_operational_event_count": "Number of commercially reported operational flights with actual departure/arrival status timestamps (record_nature = 'physical_movement').",
            "codeshare_record_count": "Number of secondary marketing partner ticket listings (record_nature = 'marketing_codeshare').",
            "matched_codeshare_record_count": "Codeshares whose operating flight number matches a commercially reported operational flight on that date and direction.",
            "unmatched_codeshare_record_count": "Codeshares with no matching operational flight record on that date (remain explicitly ambiguous).",
            "unverified_record_count": "Commercial board records lacking independent verification (record_nature = 'unverified_movement').",
            "unique_operating_flight_count": "Count of distinct operating flight service callsigns within the selected aerodrome and date. Counting unit: distinct airline service callsigns, NOT distinct physical aircraft airframes. Not an aircraft or movement count.",
            "resolved_commercial_movement_count": "Count of distinct commercial operational movement legs whose operational identity has been resolved using defensible multi-factor matching evidence. Counting unit: resolved operational flight legs. A flight number alone is insufficient to establish movement identity; direction, date, aerodrome, and verified operational telemetry anchor each leg. Does NOT imply runway radar sensor confirmation.",
            "confirmed_unique_movement_count": "Deprecated alias for 'resolved_commercial_movement_count'. Retained for backward compatibility; 'confirmed' refers to commercial identity resolution across listings, NOT ground radar or runway sensor contacts.",
            "ambiguous_movement_identity_count": "Count of candidate movements (such as unmatched marketing codeshares) whose operational identity cannot be confidently resolved on that date.",
            "unique_flight_movement_count": "Count of distinct operational movement legs (airport, date, direction, operating flight). Does not represent certified ground radar sensor contacts.",
            "observed_unique_movement_count": "Distinct resolved commercially reported movement legs; null on a day with no observation (unknown, not zero).",
            "unique_event_count": "Deprecated alias of observed_unique_movement_count (resolved commercially reported movement legs only). NOT the raw record count (see total_records); codeshare/scheduled/unverified rows do not raise it."
        },
        "deduplication_rules": [
            "Operating Flight Services: unique_operating_flight_count counts distinct service callsigns (operating flight numbers are commercial designations, NOT physical aircraft registrations or distinct flight legs).",
            "Movement Identity: resolved_commercial_movement_count establishes distinct movement legs using multi-factor identity anchors (aerodrome, date, direction, operating callsign, and verified actual operational telemetry).",
            "Repeated Flight Numbers: two flights operating under the same flight number (e.g. morning and evening legs, or turnaround legs) are counted as multiple resolved movements in resolved_commercial_movement_count, while unique_operating_flight_count counts the callsign once.",
            "Codeshares: marketing_codeshare records represent partner ticket listings on an operating aircraft leg; they do NOT inflate operating flight service or movement totals.",
            "Ambiguity Preservation: candidate records lacking defensible matching evidence (such as unmatched codeshares) remain classified in ambiguous_movement_identity_count and are never merged or silently discarded.",
            "Timetable Schedules: scheduled_service records represent published flight board slots without independent telemetry confirmation; they are kept separate from operational movements.",
            "Movement Separation: movements in different directions (arrival vs departure) or at different aerodromes are never merged together.",
            "Total Records: total_records represents raw database rows across all categories, not unique flight movements."
        ]
    }

@app.get("/api/movements/scheduled")
def get_scheduled_movements(
    airport_id: Optional[str] = Query(None, description="Filter by airport ID (DAM, ALP, DEZ, etc.) or omit for all"),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    movement_type: Optional[str] = Query(None, description="arrival or departure"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0)
):
    """
    Returns commercial scheduled flight slots published on airport flight boards
    (record_nature = 'scheduled_service') without independent ground radar telemetry confirmation.
    Unverified historical completions and marketing codeshares are excluded.
    """
    query = "SELECT * FROM flight_events WHERE record_nature = 'scheduled_service'"
    params = []

    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if date:
        query += " AND flight_date = ?"
        params.append(date)
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    if movement_type:
        query += " AND movement_type = ?"
        params.append(movement_type.lower())

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]

        query += " ORDER BY flight_date DESC, (scheduled_dep_time || scheduled_arr_time) ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r.pop("raw_json", None)

        rows = _enrich_flight_records(rows, conn)

    return {
        "record_nature": "scheduled_service",
        "description": "Published commercial timetable slots and airport authority flight board listings.",
        "airport_filter": airport_id or "all_syrian_airports",
        "total": total_count,
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "movements": rows,
        "data": rows
    }

@app.get("/api/movements/unverified")
def get_unverified_movements(
    airport_id: Optional[str] = Query(None, description="Filter by airport ID (DAM, ALP, DEZ, etc.) or omit for all"),
    date: Optional[str] = Query(None, description="Filter by YYYY-MM-DD"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    movement_type: Optional[str] = Query(None, description="arrival or departure"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0)
):
    """
    Returns unverified flight operations (record_nature = 'unverified_movement') that completed
    or departed on commercial flight boards or public portals but lack independent ADS-B ground
    radar telemetry to confirm runway movement. Records are never promoted to physical_movement
    merely because their flight_status is landed or departed.
    """
    query = "SELECT * FROM flight_events WHERE record_nature = 'unverified_movement'"
    params = []

    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if date:
        query += " AND flight_date = ?"
        params.append(date)
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)
    if movement_type:
        query += " AND movement_type = ?"
        params.append(movement_type.lower())

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total_count = cursor.fetchone()[0]

        query += " ORDER BY flight_date DESC, (actual_dep_time || actual_arr_time || scheduled_dep_time || scheduled_arr_time) ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]
        for r in rows:
            r.pop("raw_json", None)
            r["verification_limitation"] = "Lacks independent ADS-B ground radar telemetry confirmation."

        rows = _enrich_flight_records(rows, conn)

    return {
        "record_nature": "unverified_movement",
        "description": "Historical flight operations recorded on commercial boards but lacking independent radar telemetry.",
        "airport_filter": airport_id or "all_syrian_airports",
        "total": total_count,
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "movements": rows,
        "data": rows
    }

@app.get("/api/movements/stats")
def get_stats():
    with get_connection() as conn:
        cursor = conn.cursor()

        # Airport events counts. cnt is every stored record;
        # operating_cnt excludes marketing codeshare listings so
        # headline totals never count a partner listing as a flight.
        cursor.execute("""
        SELECT airport_id, COUNT(*) as cnt,
               SUM(CASE WHEN record_nature != 'marketing_codeshare'
                        THEN 1 ELSE 0 END) as operating_cnt,
               SUM(CASE WHEN record_nature = 'physical_movement'
                        THEN 1 ELSE 0 END)
                   as observed_physical_movement_count,
               SUM(CASE WHEN record_nature = 'scheduled_service'
                        THEN 1 ELSE 0 END) as scheduled_service_count,
               SUM(CASE WHEN record_nature = 'unverified_movement'
                        THEN 1 ELSE 0 END) as unverified_movement_count,
               SUM(CASE WHEN record_nature = 'marketing_codeshare'
                        THEN 1 ELSE 0 END) as codeshare_cnt,
               SUM(CASE WHEN record_nature = 'physical_movement'
                        THEN 1 ELSE 0 END) as observed_cnt,
               SUM(CASE WHEN record_nature = 'scheduled_service'
                        THEN 1 ELSE 0 END) as scheduled_cnt,
               SUM(CASE WHEN record_nature = 'unverified_movement'
                        THEN 1 ELSE 0 END) as unverified_cnt,
               COUNT(DISTINCT CASE WHEN record_nature = 'physical_movement'
                                   THEN flight_date END) as observed_dates_count,
               MAX(CASE WHEN record_nature = 'physical_movement'
                        THEN flight_date END) as latest_observed_date,
               MAX(CASE WHEN record_nature = 'scheduled_service'
                        THEN flight_date END) as furthest_scheduled_date,
               SUM(CASE WHEN record_nature = 'marketing_codeshare'
                        THEN 1 ELSE 0 END) as marketing_codeshare_count,
               MIN(flight_date) as min_date, MAX(flight_date) as max_date,
               COUNT(DISTINCT flight_date) as dates_count,
               COUNT(DISTINCT CASE WHEN record_nature != 'marketing_codeshare'
                                   THEN flight_date END) as operating_dates_count
        FROM flight_events
        GROUP BY airport_id
        """)
        apt_stats = [dict(r) for r in cursor.fetchall()]

        # Status counts: all records, plus operating-only (a landed
        # marketing listing is not a landed movement).
        cursor.execute("""
        SELECT flight_status, COUNT(*) as cnt
        FROM flight_events
        GROUP BY flight_status
        """)
        status_stats = dict(cursor.fetchall())
        cursor.execute("""
        SELECT flight_status, COUNT(*) as cnt
        FROM flight_events
        WHERE record_nature != 'marketing_codeshare'
        GROUP BY flight_status
        """)
        status_stats_operating = dict(cursor.fetchall())

        # Total unique aircraft and airlines (operating records;
        # marketing brands are reported separately, not as airlines
        # operating the leg).
        cursor.execute("SELECT COUNT(DISTINCT NULLIF(aircraft_registration, '')) FROM flight_events WHERE record_nature != 'marketing_codeshare';")
        unique_aircraft = cursor.fetchone()[0]

        # Airline names are normalised before counting: raw provider
        # strings (AJet/Ajet, Syrian Air/SyrianAir, 'empty', 'UN')
        # inflated the distinct count by roughly half.
        cursor.execute("SELECT airline_name FROM flight_events WHERE record_nature != 'marketing_codeshare';")
        unique_airlines = count_unique_airlines(
            r[0] for r in cursor.fetchall())
        cursor.execute("SELECT airline_name FROM flight_events WHERE record_nature = 'marketing_codeshare';")
        marketing_brands = count_unique_airlines(
            r[0] for r in cursor.fetchall())
        # Headline nature split + scheduled-status composition: the
        # scheduled bucket is not pure (it contains active/cancelled/
        # diverted/unknown statuses) and must be declared beside it.
        cursor.execute("""
        SELECT record_nature, COUNT(*) as cnt,
               COUNT(DISTINCT flight_date) as dates_count,
               MAX(flight_date) as max_date
        FROM flight_events GROUP BY record_nature
        """)
        nature_stats = {r["record_nature"]: dict(r)
                        for r in cursor.fetchall()}
        cursor.execute("""
        SELECT flight_status, COUNT(*) as cnt FROM flight_events
        WHERE record_nature = 'scheduled_service'
        GROUP BY flight_status
        """)
        scheduled_status = dict(cursor.fetchall())

        cursor.execute("SELECT COUNT(*) FROM flight_events WHERE airport_id = 'DAM';")
        dam_count = cursor.fetchone()[0]
        cursor.execute(
            "SELECT COUNT(*) FROM flight_events WHERE airport_id = 'DAM' "
            "AND record_nature = 'physical_movement';")
        dam_physical_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM historical_daily_movements_2024;")
        hist_2024_rows = cursor.fetchone()[0]

        # Top connected airports, operating records only.
        cursor.execute("""
        SELECT connected_airport_iata, COUNT(*) as cnt
        FROM flight_events
        WHERE connected_airport_iata IS NOT NULL AND connected_airport_iata != ''
          AND record_nature != 'marketing_codeshare'
        GROUP BY connected_airport_iata
        ORDER BY cnt DESC LIMIT 5;
        """)
        top_conn = [dict(r) for r in cursor.fetchall()]

    total_records = sum(v["cnt"] for v in nature_stats.values())
    marketing_count = nature_stats.get(
        "marketing_codeshare", {}).get("cnt", 0)
    return {
        "engine_version": "2.0-all-syrian-airports",
        "iata": "DAM",
        "airport_events_breakdown": apt_stats,
        # Observed / scheduled / unverified are three separate
        # headline counts, never one combined total: a scheduled
        # record does not prove the flight flew.
        "observed_commercially_reported_count": nature_stats.get(
            "physical_movement", {}).get("cnt", 0),
        "scheduled_record_count": nature_stats.get(
            "scheduled_service", {}).get("cnt", 0),
        "unverified_record_count": nature_stats.get(
            "unverified_movement", {}).get("cnt", 0),
        "marketing_codeshare_record_count": nature_stats.get(
            "marketing_codeshare", {}).get("cnt", 0),
        "observed_dates_count": nature_stats.get(
            "physical_movement", {}).get("dates_count", 0),
        "latest_observed_date": nature_stats.get(
            "physical_movement", {}).get("max_date"),
        "furthest_scheduled_date": nature_stats.get(
            "scheduled_service", {}).get("max_date"),
        "scheduled_status_composition": scheduled_status,
        "airports_with_records": sorted(
            r["airport_id"] for r in apt_stats if r["cnt"]),
        "total_record_count": total_records,
        "operating_record_count": total_records - marketing_count,
        "record_nature_breakdown": {
            "physical_movement": nature_stats.get("physical_movement", {}).get("cnt", 0),
            "scheduled_service": nature_stats.get("scheduled_service", {}).get("cnt", 0),
            "unverified_movement": nature_stats.get("unverified_movement", {}).get("cnt", 0),
            "marketing_codeshare": marketing_count,
        },
        "observed_physical_movement_count":
            nature_stats.get("physical_movement", {}).get("cnt", 0),
        "scheduled_service_count": nature_stats.get("scheduled_service", {}).get("cnt", 0),
        "unverified_movement_count":
            nature_stats.get("unverified_movement", {}).get("cnt", 0),
        "marketing_codeshare_count": marketing_count,
        "dam_total_record_count": dam_count,
        "dam_commercially_reported_movement_count": dam_physical_count,
        "dam_physical_movement_count": dam_physical_count,
        "flight_statuses": status_stats,
        "flight_statuses_operating": status_stats_operating,
        "marketing_codeshare_brands": marketing_brands,
        "counting_note": (
            "total_record_count mixes scheduled timetable records with "
            "commercially observed movements -- always read it with "
            "record_nature_breakdown: observed_physical_movement_count "
            "(record_nature='physical_movement', reported actual time) "
            "vs scheduled_service_count (published timetable, does not "
            "prove the flight operated) vs unverified_movement_count; "
            "marketing codeshare listings are not extra flights and are "
            "excluded from operating_record_count. There is no complete "
            "official denominator, so no execution/cancellation rate "
            "can be derived from these counts. "
            "airport_events_breakdown.cnt counts every stored record; "
            "operating_cnt, flight_statuses_operating, "
            "total_unique_airlines and top_connected_airports exclude "
            "marketing codeshare listings."),
        "total_unique_aircraft": unique_aircraft,
        "unique_aircraft_tracked": unique_aircraft,
        "distinct_reported_aircraft_registrations": unique_aircraft,
        "deprecated_metrics": {
            "total_verified_flights": "Removed: it counted only DAM physical_movement records while sounding like a verified all-airport total. Use observed_physical_movement_count (all airports) or dam_physical_movement_count (DAM only).",
            "dam_physical_movement_count": "Deprecated name: 'physical' overstates a commercially reported actual time. Use 'dam_commercially_reported_movement_count'.",
            "total_unique_aircraft": "Deprecated: equates commercial tail codes with verified airframes. Use 'distinct_reported_aircraft_registrations' instead.",
            "unique_aircraft_tracked": "Deprecated: implies continuous radar sensor tracking. Use 'distinct_reported_aircraft_registrations' instead."
        },
        "total_unique_airlines": unique_airlines,
        "top_connected_airports": top_conn,
        "historical_2024_rows": hist_2024_rows,
        "historical_2024_scope": "DAM_ALP_LTK",
    }

@app.get("/api/sources")
def get_sources():
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM source_registry ORDER BY scope, source_id;")
        rows = [dict(r) for r in cursor.fetchall()]
    return rows

@app.get("/api/deduplication")
def get_deduplication(
    airport_id: Optional[str] = Query(None),
    resolution: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0)
):
    query = "SELECT * FROM deduplication_audit WHERE 1=1"
    params = []
    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if resolution:
        query += " AND resolution_status = ?"
        params.append(resolution.upper())

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total = cursor.fetchone()[0]

        query += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]

    # Declared overlap audit: scheduled+observed rows for the same
    # leg and duplicated scheduled keys are counted and shown, never
    # silently merged or double-counted in headline figures (the
    # headline split keeps the natures separate).
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        SELECT COUNT(*) FROM (
          SELECT flight_date, airport_id, movement_type,
                 UPPER(REPLACE(flight_number, ' ', '')) AS fn
          FROM flight_events
          WHERE record_nature IN ('scheduled_service',
                                  'physical_movement')
          GROUP BY 1, 2, 3, 4
          HAVING COUNT(DISTINCT record_nature) = 2)
        """)
        sched_obs_pairs = cursor.fetchone()[0]
        cursor.execute("""
        SELECT flight_date, airport_id, movement_type, flight_number,
               COUNT(*) AS n
        FROM flight_events
        WHERE record_nature = 'scheduled_service'
        GROUP BY 1, 2, 3, 4 HAVING n > 1
        """)
        dup_scheduled = [dict(r) for r in cursor.fetchall()]
    return {
        "overlap_audit": {
            "scheduled_observed_same_leg_pairs": sched_obs_pairs,
            "duplicate_scheduled_keys": dup_scheduled,
            "note": "Same-leg scheduled+observed pairs and duplicated "
                    "scheduled keys are declared here; headline "
                    "counts keep observed/scheduled/unverified "
                    "separate so neither is double-counted as a "
                    "flight total."},
        "total_records": total,
        "total_comparisons_logged": total,
        "limit": limit,
        "offset": offset,
        "records": rows,
        "data": rows
    }

@app.get("/api/ingestion/health")
def get_ingestion_health():
    """
    Returns latest automated ingestion runs, per-source health status,
    success/failure metrics, and recent error traces.
    """
    with get_connection() as conn:
        cursor = conn.cursor()

        # Ingestion runs summary
        cursor.execute("""
            SELECT status, count(*) as count, sum(records_fetched) as total_records
            FROM ingestion_runs
            GROUP BY status
        """)
        status_summary = {r["status"]: {"count": r["count"], "records": r["total_records"] or 0} for r in cursor.fetchall()}

        # Recent runs
        cursor.execute("""
            SELECT run_id, run_timestamp, source_id, airport_id, status, records_fetched,
                   http_status, error_message, duration_seconds
            FROM ingestion_runs
            ORDER BY run_timestamp DESC
            LIMIT 25
        """)
        recent_runs = [dict(r) for r in cursor.fetchall()]

        # Source health status
        cursor.execute("""
            SELECT source_id, provider_name, source_type, supported_airports,
                   access_status, freshness_indicator, reliability_indicator,
                   last_successful_retrieval, known_limitations
            FROM source_registry
            ORDER BY source_id
        """)
        sources_status = [dict(r) for r in cursor.fetchall()]

        # Latest flight date actually present in the data, so consumers
        # can see how current the dataset itself is.
        cursor.execute("SELECT max(flight_date) AS latest_flight_date FROM flight_events")
        latest_flight_date = cursor.fetchone()["latest_flight_date"]
        cursor.execute("SELECT max(flight_date) FROM flight_events WHERE record_nature = 'physical_movement'")
        latest_observed_date = cursor.fetchone()[0]
        cursor.execute("SELECT max(flight_date) FROM flight_events WHERE record_nature = 'scheduled_service'")
        furthest_scheduled_date = cursor.fetchone()[0]

    # Freshness is computed from the age of each source's last successful
    # retrieval (see src/freshness.py); the stored freshness_indicator
    # never ages and must not be trusted on its own.  overall_status is
    # derived from those computed values, never hardcoded.
    now = datetime.now(timezone.utc)
    for source in sources_status:
        source.update(assess_source(source, now=now))

    last_successes = [s["data_as_of"] for s in sources_status if s["data_as_of"]]

    return {
        "overall_status": derive_overall_status(sources_status, recent_runs),
        "generated_at": now.isoformat(),
        "data_as_of": {
            "latest_flight_date": latest_flight_date,
            "latest_observed_date": latest_observed_date,
            "furthest_scheduled_date": furthest_scheduled_date,
            "last_successful_retrieval": max(last_successes) if last_successes else None,
        },
        "summary": status_summary,
        "recent_runs": recent_runs,
        "sources_health": sources_status
    }

@app.get("/api/coverage/matrix")
def get_coverage_matrix(
    airport_id: Optional[str] = Query(None, description="Airport identifier e.g. DAM, ALP, LTK, DEZ, KAC"),
    classification: Optional[str] = Query(None, description="verified_coverage, commercial_schedule_only, source_checked_no_records, unverified_data_gap, future_schedule"),
    start_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    end_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
    limit: int = Query(100, ge=1, le=5000),
    offset: int = Query(0, ge=0)
):
    """
    Returns 2024-2026 historical coverage matrix entries classifying every date into
    one of 5 strict empirical categories.
    """
    query = "SELECT * FROM historical_coverage_matrix WHERE 1=1"
    params = []

    if airport_id:
        query += " AND airport_id = ?"
        params.append(airport_id.upper())
    if classification:
        query += " AND coverage_classification = ?"
        params.append(classification.lower())
    if start_date:
        query += " AND flight_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND flight_date <= ?"
        params.append(end_date)

    count_query = query.replace("SELECT *", "SELECT COUNT(*)")
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total = cursor.fetchone()[0]

        # Classification counts within filtered criteria
        class_query = query.replace("SELECT *", "SELECT coverage_classification, COUNT(*) as count") + " GROUP BY coverage_classification"
        cursor.execute(class_query, params)
        class_counts = {r["coverage_classification"]: r["count"] for r in cursor.fetchall()}

        query += " ORDER BY flight_date DESC, airport_id ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        cursor.execute(query, params)
        rows = [dict(r) for r in cursor.fetchall()]

    return {
        "total_cells": total,
        "classification_breakdown": class_counts,
        "limit": limit,
        "offset": offset,
        "matrix": rows
    }

_AIRPORT_AR = {
    "DAM": "دمشق", "ALP": "حلب", "DEZ": "دير الزور",
    "LTK": "اللاذقية", "KAC": "القامشلي", "PMS": "تدمر",
}


@app.get("/api/coverage")
def get_coverage():
    """Coverage derived from the operational DB at request time.

    The previous implementation served reports/coverage_report.json, a
    hand-written October baseline that the static-site build restored
    from master while the flight data came from the accumulating
    data/daily state -- so coverage stayed frozen at the baseline
    while events moved on. Deriving from flight_events keeps the two
    in lockstep in both the live API and the static export.
    """
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT airport_id, source, record_nature, flight_date
            FROM flight_events
            """
        ).fetchall()
    # Operating records only for coverage counts/dates: a marketing
    # listing alone does not make a date "observed". Source strings
    # are composite tokens (a+b); split them so the same provider
    # is not listed as several distinct sources.
    by_airport = {}
    for row in rows:
        bucket = by_airport.setdefault(row["airport_id"], {
            "total": 0, "codeshare": 0, "dates": set(),
            "earliest": None, "latest": None, "sources": set(),
        })
        for token in str(row["source"] or "").split("+"):
            if token.strip():
                bucket["sources"].add(token.strip())
        if row["record_nature"] == "marketing_codeshare":
            bucket["codeshare"] += 1
            continue
        bucket["total"] += 1
        if row["flight_date"]:
            bucket["dates"].add(row["flight_date"])
            bucket["earliest"] = min(bucket["earliest"] or row["flight_date"],
                                     row["flight_date"])
            bucket["latest"] = max(bucket["latest"] or row["flight_date"],
                                   row["flight_date"])
    return [
        {
            "source": ",".join(sorted(bucket["sources"])),
            "scope": f"{_AIRPORT_AR.get(airport_id, airport_id)}"
                     f" ({airport_id})",
            "airport_id": airport_id,
            "earliest_observed_date": bucket["earliest"],
            "latest_observed_date": bucket["latest"],
            "observed_dates_count": len(bucket["dates"]),
            "total_observed_records": bucket["total"],
            "marketing_codeshare_records": bucket["codeshare"],
            "records_per_date": round(bucket["total"] / len(bucket["dates"]), 1)
            if bucket["dates"] else None,
            "generated_at": generated_at,
            "derived_from": "flight_events operating records (operational database)",
        }
        for airport_id, bucket in sorted(
            by_airport.items(), key=lambda kv: -kv[1]["total"])
    ]


@app.get("/api/quality")
def get_quality():
    """Quality audit recomputed from the operational DB at request time.

    Serving reports/quality_audit.json froze the published audit at
    the October baseline (1,830 events) even as the accumulating
    state grew; recomputing with persist=False reflects exactly the
    events the site displays, including honest failures.
    """
    from src.quality_checker import run_quality_audit

    with get_connection() as conn:
        events = [dict(r) for r in conn.execute("SELECT * FROM flight_events")]
        dam_daily = [dict(r) for r in conn.execute(
            "SELECT * FROM damascus_daily_movements")]
        all_daily = [dict(r) for r in conn.execute(
            "SELECT * FROM daily_airport_movements")]
        hist = [dict(r) for r in conn.execute(
            "SELECT * FROM historical_daily_movements_2024")]
    return run_quality_audit(
        events=events,
        dam_daily_movements=dam_daily,
        hist_records=hist,
        all_daily_movements=all_daily,
        persist=False,
    )

@app.get("/api/historical-coverage/timeline")
def get_historical_coverage_timeline():
    """
    Month-by-month coverage: the frozen 34-month audit window
    (2024-01 to 2026-10) plus a dynamic extension derived from the
    operational DB for every later month, so November/December
    captures do not vanish from the timeline. Extension months are
    labelled as operational records, never as audited history.
    """
    timeline_csv = REPORTS_DIR / "v2_18_1_coverage_correction.csv"
    timeline = []
    if timeline_csv.exists():
        import csv
        with open(timeline_csv, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ym = r["year_month"]
                cat = r["corrected_category"]
                raw_cnt = int(r["raw_records_count"])
                scope = r["airport_scope"]

                if cat == "regional_aggregate":
                    scope_desc = "DAM_ALP_LTK (Syrian Commercial Gateways Aggregate)"
                    ev_level = "multi_airport_macro_aggregate"
                    warning = "Three-airport regional aggregate (DAM, ALP, LTK combined); zero DAM-specific disaggregation available. Cannot be used as DAM movement counts."
                    is_dam = False
                    has_dam_obs = False
                elif cat == "no_verified_dam_data":
                    scope_desc = "NONE (Platform Data Gap)"
                    ev_level = "no_coverage"
                    warning = "Platform historical data gap; zero verified Damascus records recovered. Indicates absence of source data, never zero flights or airport closure."
                    is_dam = False
                    has_dam_obs = False
                elif cat == "dam_scheduled_fids":
                    scope_desc = "Damascus International Airport (DAM)"
                    ev_level = "scheduled_timetable_display"
                    warning = "Official archived FIDS schedule slots. Represents timetable records, not physical radar-confirmed movements."
                    is_dam = True
                    has_dam_obs = True
                elif cat == "live_regional_adsb":
                    scope_desc = "Damascus (DAM) & Regional Airspace"
                    ev_level = "regional_airspace_observation"
                    warning = "Live ADS-B sample query covering 15 regional overflights and 1 regional transit. Does not confirm direct runway movements."
                    is_dam = False
                    has_dam_obs = True
                else:
                    scope_desc = scope
                    ev_level = "unknown"
                    warning = "Unclassified temporal window."
                    is_dam = False
                    has_dam_obs = False

                timeline.append({
                    "source_period": ym,
                    "geographic_scope": scope_desc,
                    "dataset_category": cat,
                    "evidence_level": ev_level,
                    "record_count": raw_cnt,
                    "explicit_warning": warning,
                    "is_dam_specific": is_dam,
                    "contains_dam_observation": has_dam_obs
                })

    # Dynamic extension past the frozen audit window.
    audit_end = max((t["source_period"] for t in timeline), default="2026-10")
    try:
        with get_connection() as conn:
            ext_rows = conn.execute(
                """
                SELECT substr(flight_date, 1, 7) AS ym, record_nature,
                       COUNT(*) AS cnt
                FROM flight_events
                WHERE airport_id = 'DAM'
                  AND substr(flight_date, 1, 7) > ?
                GROUP BY ym, record_nature
                ORDER BY ym
                """, (audit_end,)).fetchall()
    except Exception:
        ext_rows = []
    ext_by_month = {}
    for r in ext_rows:
        bucket = ext_by_month.setdefault(r["ym"], {})
        bucket[r["record_nature"]] = r["cnt"]
    # Every month between audit end and the latest data month is
    # listed, including empty ones as explicit gaps.
    if ext_by_month:
        y, m = int(audit_end[:4]), int(audit_end[5:7])
        latest = max(ext_by_month)
        while True:
            m += 1
            if m > 12:
                y, m = y + 1, 1
            ym = f"{y:04d}-{m:02d}"
            if ym > latest:
                break
            counts = ext_by_month.get(ym, {})
            operating = sum(v for k, v in counts.items()
                            if k != "marketing_codeshare")
            timeline.append({
                "source_period": ym,
                "geographic_scope": "Damascus International Airport (DAM)",
                "dataset_category": (
                    "dam_operational_records" if operating
                    else "no_verified_dam_data"),
                "evidence_level": "operational_database_records",
                "record_count": operating,
                "marketing_codeshare_records": counts.get(
                    "marketing_codeshare", 0),
                "records_by_record_nature": counts,
                "explicit_warning": (
                    "Post-audit operational records derived from the "
                    "live database (scheduled and commercially "
                    "reported records kept separate in "
                    "records_by_record_nature); not part of the "
                    "34-month historical audit and not a complete "
                    "movement total."
                    if operating else
                    "No DAM operating records preserved for this "
                    "month; a coverage gap, never zero flights."),
                "is_dam_specific": True,
                "contains_dam_observation": bool(
                    counts.get("physical_movement")),
            })
    last_period = timeline[-1]["source_period"] if timeline else audit_end
    return {
        "audit_window": (
            f"2024-01 through {audit_end} (34-month audit) "
            f"plus operational extension to {last_period}"
            if last_period > audit_end else
            f"2024-01 through {audit_end} (34-month audit)"),
        "total_months": len(timeline),
        "timeline": timeline,
        "disclaimer": "Do not display regional aggregates, archived schedules, and live regional ADS-B samples as one continuous DAM movement series. Data gaps represent unrecovered platform coverage, never zero flights or airport closure."
    }


EXPORT_METADATA = {
    "all_syrian_flight_events": {
        "dataset_name": "All Syrian Aerodromes Flight Events",
        "geographic_scope": "All Syrian Aerodromes (DAM, ALP, LTK, DEZ, KAC)",
        "scope": "All Syrian Aerodromes",
        "dataset_category": "flight_events",
        "category": "flight_events",
        "evidence_level": "multi_tier_commercial_and_timetable",
        "source_provenance": "Official Syrian airport authority portals & Flightradar24 commercial feeds",
        "provenance": "Official Syrian airport authority portals & Flightradar24 commercial feeds",
        "source_observation_period": "2026-07-05 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Operational events represent commercial status messages; estimated timestamps are strictly separated into estimated_dep_time and estimated_arr_time; ground runway radar sensor telemetry is pending.",
    },
    "damascus_flight_events": {
        "dataset_name": "Damascus International Airport Flight Events",
        "geographic_scope": "Damascus International Airport (DAM / OSDI)",
        "scope": "Damascus International Airport (DAM / OSDI)",
        "dataset_category": "flight_events",
        "category": "flight_events",
        "evidence_level": "multi_tier_commercial_and_timetable",
        "source_provenance": "damairport.gov.sy official flight board & Flightradar24 commercial feeds",
        "provenance": "damairport.gov.sy official flight board & Flightradar24 commercial feeds",
        "source_observation_period": "2026-07-05 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Operational events represent commercial status updates with actual timestamps; estimated timestamps are strictly separated into estimated_dep_time and estimated_arr_time; direct runway radar telemetry is pending.",
    },
    "daily_airport_movements": {
        "dataset_name": "Daily Aerodrome Movements Rollup",
        "geographic_scope": "All Syrian Aerodromes (DAM, ALP, DEZ, LTK, KAC)",
        "scope": "All Syrian Aerodromes",
        "dataset_category": "daily_aggregates",
        "category": "daily_aggregates",
        "evidence_level": "operational_aggregates",
        "source_provenance": "Layer A operational database daily rollup",
        "provenance": "Layer A operational database daily rollup",
        "source_observation_period": "2026-07-05 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Aggregates commercial flight events and scheduled timetable services per airport.",
    },
    "damascus_daily_movements": {
        "dataset_name": "Damascus Daily Airport Movements",
        "geographic_scope": "Damascus International Airport (DAM / OSDI)",
        "scope": "Damascus International Airport (DAM / OSDI)",
        "dataset_category": "daily_aggregates",
        "category": "daily_aggregates",
        "evidence_level": "operational_aggregates",
        "source_provenance": "Layer A operational database Damascus daily rollup",
        "provenance": "Layer A operational database Damascus daily rollup",
        "source_observation_period": "2026-07-05 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Reflects normalized commercial operations and timetable listings for Damascus only.",
    },
    "historical_daily_movements_2024": {
        "dataset_name": "Syria Economic Monitor 2024 Commercial Gateways Aggregate",
        "geographic_scope": "DAM_ALP_LTK (Three-airport regional aggregate: Damascus, Aleppo, Latakia combined)",
        "scope": "DAM_ALP_LTK (Three-airport regional aggregate: Damascus, Aleppo, Latakia combined)",
        "dataset_category": "regional_aggregate",
        "category": "regional_aggregate",
        "evidence_level": "macro_commercial_gateway_series",
        "source_provenance": "Syria Economic Monitor (World Bank / Data Partnership)",
        "provenance": "Syria Economic Monitor (World Bank / Data Partnership)",
        "source_observation_period": "2024-01-01 to 2024-10-15",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Three-airport aggregate. Zero DAM-specific disaggregation available. Must not be counted as DAM-only movements.",
    },
    "syrian_airports_registry": {
        "dataset_name": "Syrian Aerodromes Authoritative Registry",
        "geographic_scope": "7 Syrian Aerodromes",
        "scope": "7 Syrian Aerodromes",
        "dataset_category": "infrastructure_reference",
        "category": "infrastructure_reference",
        "evidence_level": "authoritative_aeronautical_specifications",
        "source_provenance": "Syrian Civil Aviation Authority eAIP & OurAirports",
        "provenance": "Syrian Civil Aviation Authority eAIP & OurAirports",
        "source_observation_period": "2026-10-11",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Static aeronautical infrastructure reference specifications.",
    },
    "deduplication_audit": {
        "dataset_name": "Deterministic Deduplication Audit Log",
        "geographic_scope": "System-wide pairwise comparisons",
        "scope": "System-wide pairwise comparisons",
        "dataset_category": "audit_log",
        "category": "audit_log",
        "evidence_level": "deterministic_deduplication_trail",
        "source_provenance": "Automated deduplication and canonical resolution pipeline",
        "provenance": "Automated deduplication and canonical resolution pipeline",
        "source_observation_period": "2026-10-01 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Pairwise entity comparison logs resolving duplicate commercial feed items.",
    },
    "historical_coverage_matrix_2024_2026": {
        "dataset_name": "Historical Aerodrome Coverage Matrix (2024-2026)",
        "geographic_scope": "Syrian Aerodromes (2024-2026)",
        "scope": "Syrian Aerodromes (2024-2026)",
        "dataset_category": "coverage_matrix",
        "category": "coverage_matrix",
        "evidence_level": "empirical_coverage_classification",
        "source_provenance": "Multi-milestone verified historical coverage audit",
        "provenance": "Multi-milestone verified historical coverage audit",
        "source_observation_period": "2024-01-01 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Categorizes dates into macro aggregates, platform data gaps, FIDS schedules, and live ADS-B.",
    },
    "v2_18_damascus_coverage": {
        "dataset_name": "Damascus Historical Dataset Recovery Matrix",
        "geographic_scope": "Damascus (DAM) & Regional Airspace (34 months)",
        "scope": "Damascus (DAM) & Regional Airspace (34 months)",
        "dataset_category": "coverage_matrix",
        "category": "coverage_matrix",
        "evidence_level": "empirical_coverage_classification",
        "source_provenance": "V2.18 Historical Aviation Dataset Recovery",
        "provenance": "V2.18 Historical Aviation Dataset Recovery",
        "source_observation_period": "2024-01 to 2026-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Evaluates candidate datasets against Damascus physical movement criteria.",
    },
    "v2_18_1_coverage_correction": {
        "dataset_name": "34-Month Forensic Coverage Reconciliation",
        "geographic_scope": "Damascus (DAM) & Regional Airspace (34 months)",
        "scope": "Damascus (DAM) & Regional Airspace (34 months)",
        "dataset_category": "coverage_matrix",
        "category": "coverage_matrix",
        "evidence_level": "forensic_coverage_reconciliation",
        "source_provenance": "V2.18.1 Historical Coverage Integrity Audit",
        "provenance": "V2.18.1 Historical Coverage Integrity Audit",
        "source_observation_period": "2024-01 to 2026-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Quarantines 2024 regional aggregates; confirms 18-month data gap as no_verified_dam_data.",
    },
    "v2_18_1_dataset_scope_audit": {
        "dataset_name": "Public Candidate Dataset Scope Audit",
        "geographic_scope": "Public Candidate Datasets",
        "scope": "Public Candidate Datasets",
        "dataset_category": "audit_log",
        "category": "audit_log",
        "evidence_level": "forensic_dataset_evaluation",
        "source_provenance": "V2.18.1 Scope Audit",
        "provenance": "V2.18.1 Scope Audit",
        "source_observation_period": "2024 to 2026",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Evaluation of external candidate aviation archives.",
    },
    "v2_18_dataset_scoring": {
        "dataset_name": "Dataset Integrity & Feasibility Scoring",
        "geographic_scope": "Public Candidate Datasets",
        "scope": "Public Candidate Datasets",
        "dataset_category": "audit_log",
        "category": "audit_log",
        "evidence_level": "scoring_matrix",
        "source_provenance": "V2.18 Dataset Scoring",
        "provenance": "V2.18 Dataset Scoring",
        "source_observation_period": "2024 to 2026",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Quantitative feasibility scoring of potential historical repositories.",
    },
    "v2_18_dataset_inventory": {
        "dataset_name": "Public Historical Aviation Repository Catalog",
        "geographic_scope": "Public Candidate Repositories",
        "scope": "Public Candidate Repositories",
        "dataset_category": "dataset_inventory",
        "category": "dataset_inventory",
        "evidence_level": "repository_catalog",
        "source_provenance": "V2.18 Candidate Discovery",
        "provenance": "V2.18 Candidate Discovery",
        "source_observation_period": "2024 to 2026",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Catalog of publicly identified aviation repositories.",
    },
    "v2_19_2_physical_movement_audit": {
        "dataset_name": "Event-Level Operational Movement Provenance Audit",
        "geographic_scope": "All Syrian Aerodromes Physical Movements (131 records)",
        "scope": "All Syrian Aerodromes Physical Movements (131 records)",
        "dataset_category": "audit_log",
        "category": "audit_log",
        "evidence_level": "event_level_provenance_audit",
        "source_provenance": "V2.19.2 Forensic Physical Movement Audit",
        "provenance": "V2.19.2 Forensic Physical Movement Audit",
        "source_observation_period": "2026-10-09 to 2026-10-10",
        "generation_timestamp": "2026-10-11T17:45:00Z",
        "known_limitations": "Verifies 0 direct runway sensor contacts among 131 commercially reported operational events.",
    },
    "v2_20_6_mislabeled_evidence_audit": {
        "dataset_name": "Forensic Mislabeled Evidence Audit (76 Records)",
        "geographic_scope": "DAM & ALP Aerodromes",
        "scope": "DAM & ALP Aerodromes",
        "dataset_category": "audit_log",
        "category": "audit_log",
        "evidence_level": "event_level_provenance_audit",
        "source_provenance": "V2.20.6 Forensic Evidence Taxonomy Audit",
        "provenance": "V2.20.6 Forensic Evidence Taxonomy Audit",
        "source_observation_period": "2026-10-09 to 2026-10-10",
        "generation_timestamp": "2026-10-11T18:55:00Z",
        "known_limitations": "Complete inventory of 76 evidence rows derived from estimated timestamps rather than Mode-S telemetry. Immutable ledger preserved.",
    }
}

VALID_EXPORT_DATASETS = {
    "all_syrian_flight_events": "all_syrian_flight_events",
    "damascus_flight_events": "damascus_flight_events",
    "damascus_flights": "damascus_flight_events",
    "flight_events": "damascus_flight_events",
    "daily_airport_movements": "daily_airport_movements",
    "damascus_daily_movements": "damascus_daily_movements",
    "daily_movements": "damascus_daily_movements",
    "historical_2024": "historical_daily_movements_2024",
    "historical_daily_movements_2024": "historical_daily_movements_2024",
    "syrian_airports": "syrian_airports_registry",
    "airports": "syrian_airports_registry",
    "deduplication_audit": "deduplication_audit",
    "historical_coverage_matrix": "historical_coverage_matrix_2024_2026",
    "coverage_matrix": "historical_coverage_matrix_2024_2026",
    "v2_18_damascus_coverage": "v2_18_damascus_coverage",
    "damascus_coverage": "v2_18_damascus_coverage",
    "v2_18_1_coverage_correction": "v2_18_1_coverage_correction",
    "coverage_correction": "v2_18_1_coverage_correction",
    "v2_18_1_dataset_scope_audit": "v2_18_1_dataset_scope_audit",
    "dataset_scope_audit": "v2_18_1_dataset_scope_audit",
    "v2_18_dataset_scoring": "v2_18_dataset_scoring",
    "dataset_scoring": "v2_18_dataset_scoring",
    "v2_18_dataset_inventory": "v2_18_dataset_inventory",
    "dataset_inventory": "v2_18_dataset_inventory",
    "v2_19_2_physical_movement_audit": "v2_19_2_physical_movement_audit",
    "physical_movement_audit": "v2_19_2_physical_movement_audit",
    "v2_20_6_mislabeled_evidence_audit": "v2_20_6_mislabeled_evidence_audit",
    "mislabeled_evidence_audit": "v2_20_6_mislabeled_evidence_audit",
    "evidence_audit": "v2_20_6_mislabeled_evidence_audit",
}

@app.get("/api/export/{dataset}")
def export_dataset(
    dataset: str,
    format: str = Query("csv", pattern="^(csv|json)$"),
    include_metadata: bool = Query(False, description="Embed self-describing metadata envelope or header comments")
):
    dataset = dataset.lower().strip()
    if dataset not in VALID_EXPORT_DATASETS:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' not found. Valid: {list(VALID_EXPORT_DATASETS.keys())}")

    target_key = VALID_EXPORT_DATASETS[dataset]
    filename = f"{target_key}.{format}"
    file_path = PROCESSED_DATA_DIR / filename
    if not file_path.exists():
        file_path = REPORTS_DIR / filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Export file '{filename}' not found. Run backfill script first.")

    # Same live stamps as the sidecar: the static catalog froze
    # generation time/period at the October baseline and claimed an
    # official-portal provenance the GACA finding contradicts.
    meta = _dynamic_export_meta(target_key)
    headers = {
        "X-Dataset-Name": meta.get("dataset_name", target_key),
        "X-Dataset-Scope": meta.get("geographic_scope", meta.get("scope", "Unspecified")),
        "X-Dataset-Category": meta.get("dataset_category", meta.get("category", "unknown")),
        "X-Evidence-Level": meta.get("evidence_level", "unknown"),
        "X-Source-Provenance": meta.get("source_provenance", meta.get("provenance", "Unknown")),
        "X-Source-Observation-Period": meta.get("source_observation_period") or "Unknown",
        "X-Generation-Timestamp": meta.get("generation_timestamp", ""),
        "X-Known-Limitations": meta.get("known_limitations", "None"),
        "X-Generated-At": meta.get("generation_timestamp", "")  # backward compatibility
    }

    if not include_metadata:
        media_type = "text/csv" if format == "csv" else "application/json"
        return FileResponse(path=file_path, filename=filename, media_type=media_type, headers=headers)

    # Embedded self-describing export format
    if format == "json":
        with open(file_path, "r", encoding="utf-8") as f:
            content = json.load(f)
        enveloped = {
            "metadata": meta,
            "data": content
        }
        return Response(content=json.dumps(enveloped, indent=2), media_type="application/json", headers=headers)
    else:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        header_comment = (
            f"# METADATA\n"
            f"# dataset_name: {meta.get('dataset_name')}\n"
            f"# geographic_scope: {meta.get('geographic_scope')}\n"
            f"# dataset_category: {meta.get('dataset_category')}\n"
            f"# evidence_level: {meta.get('evidence_level')}\n"
            f"# source_provenance: {meta.get('source_provenance')}\n"
            f"# source_observation_period: {meta.get('source_observation_period')}\n"
            f"# generation_timestamp: {meta.get('generation_timestamp')}\n"
            f"# known_limitations: {meta.get('known_limitations')}\n"
        )
        return Response(content=header_comment + content, media_type="text/csv", headers=headers)

def _dynamic_export_meta(target_key: str) -> dict:
    """EXPORT_METADATA with live stamps from the operational DB.

    The static catalog froze generation_timestamp and the observation
    period at the October baseline and claimed an official-portal
    provenance that contradicts the GACA-republishes-Flightradar24
    finding. Stamp generation time, record count, observed period,
    license, and corrected provenance at request/export time.
    """
    meta = dict(EXPORT_METADATA.get(target_key, {}))
    now = datetime.now(timezone.utc)
    meta["generation_timestamp"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    if target_key == "historical_daily_movements_2024":
        # This aggregate comes from the World Bank Syria Economic
        # Monitor, not from any flight-tracking feed; naming
        # Flightradar24/GACA/AviationStack here misattributes it.
        meta["license"] = (
            "Derived data and methodology: CC BY 4.0 with attribution. "
            "Underlying aggregate: World Bank Syria Economic Monitor "
            "(Data Partnership), under its providers' terms. This "
            "dataset contains no Flightradar24, GACA-portal or "
            "AviationStack records; see DATA_LICENSE.md.")
    else:
        meta["license"] = (
            "Derived data and methodology: CC BY 4.0 with attribution. "
            "Raw source data remains under its providers' terms "
            "(Flightradar24, republished by the GACA portal -- not an "
            "independent official source -- and AviationStack); see "
            "DATA_LICENSE.md.")
    today = now.strftime("%Y-%m-%d")
    # flight_date extends past generation day for published future
    # schedules, so MIN..MAX is a data period, not an observation
    # period. Split the two: observation ends at generation day, the
    # future tail is reported as the scheduled horizon.
    queries = {
        "damascus_flight_events": (
            "SELECT COUNT(*), MIN(flight_date), MAX(flight_date), "
            "MAX(CASE WHEN flight_date <= ? THEN flight_date END), "
            "SUM(CASE WHEN flight_date > ? THEN 1 ELSE 0 END) "
            "FROM flight_events WHERE airport_id = 'DAM'"),
        "all_syrian_flight_events": (
            "SELECT COUNT(*), MIN(flight_date), MAX(flight_date), "
            "MAX(CASE WHEN flight_date <= ? THEN flight_date END), "
            "SUM(CASE WHEN flight_date > ? THEN 1 ELSE 0 END) "
            "FROM flight_events"),
        "historical_daily_movements_2024": (
            "SELECT COUNT(*), MIN(flight_date), MAX(flight_date), "
            "MAX(CASE WHEN flight_date <= ? THEN flight_date END), "
            "SUM(CASE WHEN flight_date > ? THEN 1 ELSE 0 END) "
            "FROM historical_daily_movements_2024"),
    }
    if target_key in queries:
        with get_connection() as conn:
            count, earliest, latest, observed_latest, future_count = (
                conn.execute(queries[target_key], (today, today))
                .fetchone())
        meta["record_count"] = count
        if earliest and latest:
            meta["data_period"] = f"{earliest} to {latest}"
            # All-future edge: observed_latest is None when every
            # record is a future schedule; falling back to earliest
            # would publish a future "observation" period.
            meta["source_observation_period"] = (
                f"{earliest} to {observed_latest}"
                if observed_latest else None)
            meta["scheduled_horizon_end"] = (
                latest if latest > today else None)
            meta["future_scheduled_record_count"] = future_count or 0
            meta["period_semantics"] = (
                "source_observation_period spans record dates up "
                "to the generation date and INCLUDES "
                "scheduled_service records, which are published "
                "schedules, not observations of movement; only "
                "physical_movement records are commercially "
                "reported movements. Records dated later are "
                "future schedules, reported separately as "
                "scheduled_horizon_end / "
                "future_scheduled_record_count. data_period "
                "spans all records.")
    if target_key in ("damascus_flight_events", "all_syrian_flight_events"):
        meta["source_provenance"] = (
            "Flightradar24 commercial feed, including records "
            "republished by the Syrian GACA portal (not an independent "
            "official source), plus AviationStack; per-record source "
            "is in the data itself.")
        meta["provenance"] = meta["source_provenance"]
    return meta


@app.get("/api/export/{dataset}/sidecar")
def get_export_sidecar(dataset: str):
    dataset = dataset.lower().strip()
    if dataset not in VALID_EXPORT_DATASETS:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' not found. Valid: {list(VALID_EXPORT_DATASETS.keys())}")

    target_key = VALID_EXPORT_DATASETS[dataset]
    meta = _dynamic_export_meta(target_key)
    headers = {
        "Content-Disposition": f'attachment; filename="{target_key}.metadata.json"',
        "X-Dataset-Name": meta.get("dataset_name", target_key),
        "X-Dataset-Scope": meta.get("geographic_scope", "Unspecified"),
        "X-Dataset-Category": meta.get("dataset_category", "unknown"),
        "X-Evidence-Level": meta.get("evidence_level", "unknown"),
        "X-Source-Provenance": meta.get("source_provenance", "Unknown"),
        # All-future datasets have source_observation_period=None;
        # a None header value would crash the response.
        "X-Source-Observation-Period": (
            meta.get("source_observation_period") or "Unknown"),
        "X-Generation-Timestamp": meta.get("generation_timestamp", "2026-10-11T17:45:00Z"),
        "X-Known-Limitations": meta.get("known_limitations", "None")
    }
    return Response(content=json.dumps(meta, indent=2), media_type="application/json", headers=headers)

@app.get("/api/export/{dataset}/metadata")
def get_export_metadata(dataset: str):
    dataset = dataset.lower().strip()
    if dataset not in VALID_EXPORT_DATASETS:
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset}' not found. Valid: {list(VALID_EXPORT_DATASETS.keys())}")

    target_key = VALID_EXPORT_DATASETS[dataset]
    meta = _dynamic_export_meta(target_key)
    return {
        "dataset_key": dataset,
        "canonical_target": target_key,
        "metadata": meta
    }
