import logging
import time
import json
from typing import Dict, Any, List
from pathlib import Path

from src.config import RAW_DATA_DIR
from src.adapters.base import BaseSourceAdapter

logger = logging.getLogger(__name__)

class Flightradar24Adapter(BaseSourceAdapter):
    """
    Adapter for Flightradar24 airport operational feeds.
    Retrieves rolling active flights, airframe registrations, hex identifiers,
    and terrestrial ADS-B wheels-off and wheels-down timestamps.
    """
    def __init__(self):
        super().__init__(
            source_id="flightradar24",
            provider_name="Flightradar24 Airport Live Radar Feed",
            source_type="terrestrial_adsb_radar",
            licensing="Flightradar24 proprietary / personal/research use",
            supported_airports=["DAM", "ALP", "LTK", "KAC", "DEZ"],
            data_nature="live_and_recent_movements",
            default_url="https://api.flightradar24.com/common/v1/airport.json"
        )

    def fetch_airport_movements(self, airport_code: str) -> Dict[str, Any]:
        """
        Polls Flightradar24 airport schedule for arrivals and departures (pages -1 and 1).
        """
        start_t = time.time()
        code_lower = airport_code.lower()
        code_upper = airport_code.upper()
        arr_all = []
        dep_all = []
        last_status = 200
        last_error = None

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }

        for page in [-1, 1]:
            url = f"{self.default_url}?code={code_lower}&plugin[]=&plugin-setting[extended][medata]=1&page={page}"
            status_code, content, error = self.fetch_with_retry(url, headers=headers, timeout=15, max_retries=2)
            last_status = status_code
            if status_code == 200 and content:
                try:
                    data = json.loads(content.decode("utf-8"))
                    sched = data.get("result", {}).get("response", {}).get("airport", {}).get("pluginData", {}).get("schedule", {})
                    arr_all.extend(sched.get("arrivals", {}).get("data", []))
                    dep_all.extend(sched.get("departures", {}).get("data", []))
                except Exception as ex:
                    last_error = f"JSON parse error on page {page}: {ex}"
            else:
                last_error = error or f"HTTP {status_code}"

        duration = round(time.time() - start_t, 2)
        # Pages -1 and 1 overlap at the boundary: the same flight can
        # appear in both. De-duplicate per direction before counting,
        # so the per-run flow never double-counts a boundary flight.
        arr_all = self._dedupe_records(arr_all)
        dep_all = self._dedupe_records(dep_all)
        total_fetched = len(arr_all) + len(dep_all)

        if total_fetched > 0:
            arr_merged = self.merge_rolling_records(f"flightradar24_{code_lower}_arrivals_raw.json", arr_all)
            dep_merged = self.merge_rolling_records(f"flightradar24_{code_lower}_departures_raw.json", dep_all)

            # One ingestion_runs row per direction. The persisted
            # payload is the merged cumulative stock; the flow of this
            # run is what this fetch returned for that direction. A
            # direction that returned nothing is EMPTY even though its
            # rolling file is non-empty.
            self.save_raw_payload(
                filename=f"flightradar24_{code_lower}_arrivals_raw.json",
                data=arr_merged,
                airport_id=code_upper,
                source_url=f"{self.default_url}?code={code_lower}",
                http_status=last_status,
                duration_seconds=duration / 2,
                direction="arrivals",
                records_fetched_this_run=len(arr_all)
            )
            self.save_raw_payload(
                filename=f"flightradar24_{code_lower}_departures_raw.json",
                data=dep_merged,
                airport_id=code_upper,
                source_url=f"{self.default_url}?code={code_lower}",
                http_status=last_status,
                duration_seconds=duration / 2,
                direction="departures",
                records_fetched_this_run=len(dep_all)
            )
            return {
                "status": "SUCCESS",
                "airport_id": code_upper,
                "arrivals_fetched": len(arr_all),
                "departures_fetched": len(dep_all),
                "records_fetched": total_fetched,
                "http_status": last_status,
                "duration_seconds": duration,
                "error": last_error
            }
        elif last_status == 200 and last_error is None:
            # Reachable but empty in both directions: log one EMPTY
            # row per direction (flow 0, stock = untouched rolling
            # file) instead of leaving no trace of the run.
            for direction in ("arrivals", "departures"):
                stock = self.merge_rolling_records(
                    f"flightradar24_{code_lower}_{direction}_raw.json", [])
                self.record_empty(
                    code_upper,
                    direction=direction,
                    http_status=200,
                    duration_seconds=duration / 2,
                    records_total_after_merge=len(stock),
                )
            return {
                "status": "EMPTY",
                "airport_id": code_upper,
                "arrivals_fetched": 0,
                "departures_fetched": 0,
                "records_fetched": 0,
                "http_status": 200,
                "duration_seconds": duration,
                "error": None
            }
        else:
            # Includes a 200 whose body failed to parse: a failure,
            # never an EMPTY. The fetch is combined, so one row.
            self.record_failure(code_upper, last_error or "FR24 query failed",
                                last_status, duration, direction="combined")
            return {
                "status": "FAILED",
                "airport_id": code_upper,
                "arrivals_fetched": 0,
                "departures_fetched": 0,
                "records_fetched": 0,
                "http_status": last_status,
                "duration_seconds": duration,
                "error": last_error
            }

    def merge_rolling_records(self, filename: str, new_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Merges new rolling schedule records with existing accumulated raw records by flight ID.
        Prevents historical movements from being lost when they age out of FR24's 24-hour buffer.
        """
        raw_path = RAW_DATA_DIR / filename
        existing = []
        if raw_path.exists():
            try:
                with open(raw_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    if isinstance(d, list):
                        existing = d
            except Exception:
                # Corrupt/unreadable rolling file: starting fresh loses
                # accumulated history, so make it visible in the log.
                logger.exception(
                    "Could not read existing rolling records %s; starting fresh",
                    raw_path,
                )
                existing = []

        by_key = {}
        for item in existing:
            fid = self._record_key(item)
            if fid:
                by_key[fid] = item

        for item in new_items:
            fid = self._record_key(item)
            if fid:
                by_key[fid] = item

        return list(by_key.values())

    @staticmethod
    def _record_key(item: Dict[str, Any]):
        """Identity of one FR24 schedule record: flight id when present,
        else (flight number, scheduled time)."""
        if not isinstance(item, dict):
            return None
        flight = item.get("flight", {}) or {}
        identification = flight.get("identification", {}) or {}
        fid = identification.get("id")
        if fid:
            return fid
        number = (identification.get("number", {}) or {}).get("default")
        scheduled = (flight.get("time", {}) or {}).get("scheduled", {}) or {}
        when = scheduled.get("arrival") or scheduled.get("departure")
        if number is None and when is None:
            return None
        return (number, when)

    @classmethod
    def _dedupe_records(cls, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Drop duplicate records (same flight on both FR24 pages),
        keeping the last occurrence, matching merge_rolling_records."""
        by_key = {}
        unkeyed = []
        for item in items:
            fid = cls._record_key(item)
            if fid:
                by_key[fid] = item
            else:
                unkeyed.append(item)
        return list(by_key.values()) + unkeyed
