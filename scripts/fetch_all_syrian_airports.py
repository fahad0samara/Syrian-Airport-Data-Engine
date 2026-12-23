import urllib.request
import urllib.error
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
import sys
root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from src.config import RAW_DATA_DIR, AVIATIONSTACK_KEY
from src.adapters.flightradar24 import Flightradar24Adapter
from src.adapters.gaca_portal import (
    GacaPortalError, fetch_gaca_payload, payload_is_stale, save_html_snapshot,
)

logger = logging.getLogger(__name__)

# Official portals: (source name, URL, raw filename, timeout, airport).
# DAM/ALP/DEZ migrated to gaca.gov.sy pages embedding todays_flights
# (FR24-republished data, hence the gaca_fr24_* source identity — not
# the retired official-board identity). KAC has no GACA page and its
# legacy endpoint still answers (currently zero flights).
OFFICIAL_PORTALS = [
    ("gaca_fr24_dam", "https://gaca.gov.sy/ar/airports/dam",
     "gaca_fr24_dam_flights_raw.json", 15, "DAM"),
    ("gaca_fr24_alp", "https://gaca.gov.sy/ar/airports/alp",
     "gaca_fr24_alp_flights_raw.json", 15, "ALP"),
    ("qamishliairport_official", "https://qamishliairport.gov.sy/api/flights.php",
     "qamishliairport_official_flights_raw.json", 10, "KAC"),
    ("gaca_fr24_dez", "https://gaca.gov.sy/ar/airports/dez",
     "gaca_fr24_dez_flights_raw.json", 10, "DEZ"),
]

FR24_AIRPORT_CODES = ["dam", "alp", "ltk", "kac", "dez"]
AVIATIONSTACK_AIRPORT_CODES = ["DAM", "ALP", "LTK", "KAC", "DEZ"]


def save_payload(filename: str, data: any) -> Path:
    raw_dir = RAW_DATA_DIR
    snapshot_dir = raw_dir / "snapshots"
    raw_dir.mkdir(parents=True, exist_ok=True)
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    p = raw_dir / filename
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    sp = snapshot_dir / f"{ts_str}_{filename}"
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    count = len(data) if isinstance(data, list) else len(data.get("flights", []))
    print(f" -> Saved {filename} ({count} items)")
    return p


def _fetch_json(url: str, timeout: int, user_agent: str = "Mozilla/5.0"):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_all() -> dict:
    """Fetch every raw source, continuing past individual failures.

    Returns a summary dict so callers (daily_refresh, schedulers) can
    see and count failures instead of them being printed and forgotten:

        {
            "sources_succeeded": int,
            "sources_failed": int,
            "sources_skipped": int,   # e.g. AviationStack without a key
            "failures": [{"source": str, "error": str}, ...],
            "warnings": [{"source": str, "error": str}, ...],  # partial data
        }

    A source unit is one portal, one Flightradar24 airport, or one
    AviationStack airport/direction query.
    """
    summary = {
        "sources_succeeded": 0,
        "sources_failed": 0,
        "sources_empty": 0,
        "sources_skipped": 0,
        "failures": [],
        "warnings": [],
    }

    def record_failure(source: str, error: Exception) -> None:
        # Classify so the summary says why: endpoint_gone (404, portal
        # migrated), blocked (401/403/418/429), unreachable (DNS/
        # connection/timeout), or http_error. Failures still count
        # toward the exit code; classification never hides them.
        from src.adapters.base import classify_fetch_error
        if isinstance(error, GacaPortalError):
            category = error.error_category
        elif isinstance(error, urllib.error.HTTPError):
            category = classify_fetch_error(error.code, str(error))
        elif isinstance(error, (urllib.error.URLError, TimeoutError, OSError)):
            category = "unreachable"
        else:
            category = classify_fetch_error(0, str(error)) if "HTTP Error 404" in str(error) else "error"
            if "404" in str(error):
                category = "endpoint_gone"
        summary["sources_failed"] += 1
        summary["failures"].append(
            {"source": source, "error": str(error), "error_category": category})
        print(f"Error fetching {source} [{category}]: {error}")
        logger.error("fetch_all: source %s failed [%s]: %s", source, category, error)

    print("=" * 60)
    print("FETCHING REAL AVIATION DATA FOR ALL SYRIAN AIRPORTS")
    print("=" * 60)

    # 1-4. Official airport portals (GACA pages + legacy KAC)
    for idx, (source, url, filename, timeout, airport) in enumerate(OFFICIAL_PORTALS, start=1):
        print(f"\n[{idx}] Fetching {source} ({url})...")
        try:
            if source.startswith("gaca_fr24_"):
                def _fetch_text(_url, _timeout=timeout):
                    req = urllib.request.Request(
                        _url, headers={"User-Agent": "Mozilla/5.0"})
                    with urllib.request.urlopen(req, timeout=_timeout) as res:
                        return res.read().decode("utf-8", errors="replace")
                html_holder = {}
                def _capture(_url):
                    html_holder["html"] = _fetch_text(_url)
                    return html_holder["html"]
                data = fetch_gaca_payload(airport, _capture)
                save_html_snapshot(html_holder["html"], airport)
                if payload_is_stale(data):
                    # Stale upstream data: EMPTY, never a success,
                    # and do not overwrite the raw file with it.
                    summary["sources_empty"] += 1
                    summary["warnings"].append(
                        {"source": source, "error": "GACA payload meta.stale=true",
                         "error_category": "stale_source"})
                    print(f" -> {source}: EMPTY (stale_source)")
                    logger.warning("fetch_all: %s EMPTY (stale_source)", source)
                    continue
            else:
                data = _fetch_json(url, timeout)
            save_payload(filename, data)
            count = len(data) if isinstance(data, list) else len(data.get("flights", []))
            if count > 0:
                summary["sources_succeeded"] += 1
            else:
                # 200 with no flights is EMPTY, not a success.
                summary["sources_empty"] += 1
                print(f" -> {source}: EMPTY (200, 0 flights)")
                logger.warning("fetch_all: %s EMPTY (200, 0 flights)", source)
        except Exception as e:
            record_failure(source, e)

    # 5. Flightradar24 airport schedules for Syrian airports
    print("\n[5] Querying Flightradar24 feeds for Syrian airports...")
    for code in FR24_AIRPORT_CODES:
        source = f"flightradar24_{code}"
        arr_all = []
        dep_all = []
        page_errors = []
        for page in [-1, 1]:
            try:
                url = f"https://api.flightradar24.com/common/v1/airport.json?code={code}&plugin[]=&plugin-setting[extended][medata]=1&page={page}"
                data = _fetch_json(
                    url, 15,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                )
                sched = data.get("result", {}).get("response", {}).get("airport", {}).get("pluginData", {}).get("schedule", {})
                arr_all.extend(sched.get("arrivals", {}).get("data", []))
                dep_all.extend(sched.get("departures", {}).get("data", []))
            except Exception as e:
                page_errors.append(f"page {page}: {e}")

        if arr_all or dep_all:
            try:
                fr_adapter = Flightradar24Adapter()
                arr_merged = fr_adapter.merge_rolling_records(f"flightradar24_{code}_arrivals_raw.json", arr_all)
                dep_merged = fr_adapter.merge_rolling_records(f"flightradar24_{code}_departures_raw.json", dep_all)
                save_payload(f"flightradar24_{code}_arrivals_raw.json", arr_merged)
                save_payload(f"flightradar24_{code}_departures_raw.json", dep_merged)
                summary["sources_succeeded"] += 1
                if page_errors:
                    # Partial data was saved, but one page failed: surface
                    # it as a warning instead of swallowing it silently.
                    warning = "; ".join(page_errors)
                    summary["warnings"].append({"source": source, "error": warning})
                    logger.warning("fetch_all: %s partial failure: %s", source, warning)
            except Exception as e:
                record_failure(source, e)
        elif page_errors:
            record_failure(source, RuntimeError("; ".join(page_errors)))
        else:
            # Reachable but genuinely no flights: EMPTY, not success
            # and not failure.
            summary["sources_empty"] += 1
            print(f" -> FR24 {code.upper()}: EMPTY (0 flights reported)")

    # 6. AviationStack (if key is set)
    if AVIATIONSTACK_KEY:
        print("\n[6] Querying AviationStack API for Syrian airports...")
        for code in AVIATIONSTACK_AIRPORT_CODES:
            for direction, iata_param in [("departures", "dep_iata"), ("arrivals", "arr_iata")]:
                source = f"aviationstack_{code.lower()}_{direction}"
                try:
                    url = f"https://api.aviationstack.com/v1/flights?access_key={AVIATIONSTACK_KEY}&{iata_param}={code}&limit=100"
                    as_data = _fetch_json(url, 15)
                    save_payload(f"{source}_raw.json", as_data)
                    summary["sources_succeeded"] += 1
                except Exception as e:
                    record_failure(source, e)
    else:
        summary["sources_skipped"] += 1
        print("\n[6] AVIATIONSTACK_KEY not configured in env. Existing verified snapshots preserved.")

    print("\n" + "=" * 60)
    print(
        "RAW DATA FETCHING COMPLETED: "
        f"{summary['sources_succeeded']} succeeded, "
        f"{summary['sources_empty']} empty, "
        f"{summary['sources_failed']} failed, "
        f"{summary['sources_skipped']} skipped"
    )
    print("=" * 60)
    return summary


if __name__ == "__main__":
    result = fetch_all()
    sys.exit(1 if result["sources_failed"] else 0)
