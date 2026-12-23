import logging
import time
from typing import Dict, Any, List
from datetime import datetime, timezone

from src.adapters.official_portal import OfficialAirportAdapter, OFFICIAL_PORTAL_CONFIGS
from src.adapters.flightradar24 import Flightradar24Adapter
from src.adapters.aviationstack import AviationStackAdapter
from src.adapters.restricted_sources import get_restricted_sources

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

def run_ingestion_pipeline(airports: List[str] = None) -> Dict[str, Any]:
    """
    Executes idempotent multi-source aviation data ingestion workflow across Syrian aerodromes.
    Collects official flight boards, live ADS-B radar, and commercial feeds.
    Preserves all raw responses with SHA-256 payload hashes and timestamped snapshots.
    Retries transient failures with exponential backoff and never fabricates records.
    """
    start_time = time.time()
    if airports is None:
        airports = ["DAM", "ALP", "KAC", "DEZ"]

    summary = {
        "pipeline_started_at": datetime.now(timezone.utc).isoformat(),
        "airports_targeted": airports,
        "runs": [],
        "sources_succeeded": 0,
        "sources_failed": 0,
        "sources_empty": 0,
        "sources_skipped": 0,
        "total_records_fetched": 0,
        "duration_seconds": 0.0
    }

    logging.info(f"Starting Ingestion Pipeline for aerodromes: {airports}")

    def tally(res: Dict[str, Any]) -> None:
        """Count every adapter outcome; nothing falls through uncounted.

        SKIPPED (e.g. AviationStack without a key) is counted separately
        so it is visible without failing the run; any other unexpected
        status counts as a failure.
        """
        status = res.get("status")
        if status == "SUCCESS":
            summary["sources_succeeded"] += 1
            summary["total_records_fetched"] += res.get("records_fetched", 0)
        elif status == "EMPTY":
            summary["sources_empty"] += 1
        elif status == "SKIPPED":
            summary["sources_skipped"] += 1
        else:
            summary["sources_failed"] += 1

    # 1. Official Airport Portals
    for aid in airports:
        if aid.upper() in OFFICIAL_PORTAL_CONFIGS:
            adapter = OfficialAirportAdapter(aid)
            logging.info(f"Polling official portal for {aid} ({adapter.default_url})...")
            res = adapter.fetch_and_save()
            summary["runs"].append({"adapter": adapter.source_id, "airport_id": aid, **res})
            tally(res)

    # 2. Flightradar24 Live Ground Radar Feeds
    fr24 = Flightradar24Adapter()
    for aid in ["DAM", "ALP", "LTK", "KAC", "DEZ"]:
        logging.info(f"Querying Flightradar24 radar feed for {aid}...")
        res = fr24.fetch_airport_movements(aid)
        summary["runs"].append({"adapter": "flightradar24", "airport_id": aid, **res})
        tally(res)

    # 3. AviationStack Feed (if key configured) -- the ONLY
    # AviationStack querier in the run. fetch_all() used to re-query
    # the same airports/directions, doubling quota burn (12 requests
    # per run for 10 answers); it no longer does. Owner decision:
    # DAM+ALP both directions (4 requests), morning capture only,
    # on 24 evenly spread days/month = 96 of the free 100/month
    # (4/day every day would be 112-124/month and break the quota).
    # Evening runs and non-capture mornings are SKIPPED once with a
    # quota reason -- visible, not a failure, nothing queried.
    # Without a key the source is likewise SKIPPED exactly once.
    avstack = AviationStackAdapter()
    decision = avstack.capture_decision()
    if not avstack.api_key or not decision["capture"]:
        reason = ("AVIATIONSTACK_KEY not configured. "
                  "Preserving existing verified raw snapshots."
                  if not avstack.api_key else decision["reason"])
        res = {
            "status": "SKIPPED",
            "airport_id": None,
            "records_fetched": 0,
            "capture_slot": decision["slot"],
            "error": reason,
        }
        logging.info(f"AviationStack skipped: {reason}")
        summary["runs"].append({"adapter": "aviationstack_live", **res})
        tally(res)
    else:
        capture_mode = "forced" if decision["slot"] == "forced" else "scheduled"
        for aid in avstack.supported_airports:
            res = avstack.fetch_airport_flights(aid, capture_mode=capture_mode)
            directions = res.get("directions") or []
            if directions:
                for dir_res in directions:
                    summary["runs"].append(
                        {"adapter": "aviationstack_live", **dir_res})
                    tally(dir_res)
            else:
                summary["runs"].append(
                    {"adapter": "aviationstack_live", "airport_id": aid, **res})
                tally(res)

    # 4. Formally Log Restricted Source Checks
    for rsrc in get_restricted_sources():
        info = rsrc.check_access_status()
        summary["runs"].append({"adapter": rsrc.source_id, "status": "COMPLIANT_RESTRICTED", **info})

    summary["duration_seconds"] = round(time.time() - start_time, 2)
    summary["pipeline_finished_at"] = datetime.now(timezone.utc).isoformat()
    logging.info(f"Ingestion pipeline finished in {summary['duration_seconds']}s. "
                 f"Succeeded: {summary['sources_succeeded']}, Empty: {summary['sources_empty']}, "
                 f"Skipped: {summary['sources_skipped']}, Failed: {summary['sources_failed']}.")
    return summary

if __name__ == "__main__":
    res = run_ingestion_pipeline()
    print(f"Ingestion result: {res['sources_succeeded']} succeeded, {res['total_records_fetched']} records fetched.")
