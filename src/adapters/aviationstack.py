import calendar
import os
import time
import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config import AVIATIONSTACK_KEY, RAW_DATA_DIR
from src.adapters.base import BaseSourceAdapter

class AviationStackAdapter(BaseSourceAdapter):
    """
    Adapter for AviationStack Commercial Flight Tracking API.
    Collects rolling flights with airline codes and codeshared relationships.
    Strictly observes licensing and free-tier access terms.

    This adapter is the ONLY AviationStack querier in a daily run:
    fetch_all() deliberately does not query AviationStack, because the
    free-tier quota is per request and the previous double fetch
    (pipeline DAM + fetch_all 5 airports) burned 12 requests per run
    for 10 airport/direction answers.

    Owner decision (2026-12-23): DAM + ALP only, both directions,
    morning capture only, inside the free 100 requests/month quota.
    That is 4 requests per capture. 4 x 31 days = 124 > 100, so a
    capture every calendar day cannot fit the free quota; instead
    captures run on 24 evenly spread days per month (96 requests,
    4 spare for a manual/forced capture). The evening run and
    non-capture mornings are SKIPPED honestly with a quota reason,
    never counted as failure and never queried. No retries: a retry
    is another quota-metered request.
    """
    CAPTURE_AIRPORTS = ["DAM", "ALP"]
    REQUESTS_PER_CAPTURE = 4  # 2 airports x 2 directions
    CAPTURE_DAYS_PER_MONTH = 24
    MONTHLY_REQUEST_BUDGET = REQUESTS_PER_CAPTURE * CAPTURE_DAYS_PER_MONTH  # 96 of 100

    @staticmethod
    def is_quota_capture_day(day: int, days_in_month: int) -> bool:
        """24 capture days spread evenly over the month, incl. day 1
        and the last day; the other mornings skip for quota."""
        if day == 1:
            return True
        budget = AviationStackAdapter.CAPTURE_DAYS_PER_MONTH
        return ((day - 1) * budget) // days_in_month > \
            ((day - 2) * budget) // days_in_month

    @staticmethod
    def capture_decision(now: Optional[datetime] = None,
                         env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Decide whether this run may query AviationStack.

        Slot mechanism: AVIATIONSTACK_CAPTURE_SLOT=morning|evening
        (the workflow sets it from the cron schedule); when unset,
        fall back to UTC hour (<12 morning, >=12 evening) -- the
        scheduled captures are 03:17 and 15:17 UTC. Only the morning
        slot queries, and only on a quota capture day (Asia/Damascus
        date). AVIATIONSTACK_FORCE_CAPTURE=1 overrides both for a
        manual capture and burns 4 requests of quota.
        """
        env = os.environ if env is None else env
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        if env.get("AVIATIONSTACK_FORCE_CAPTURE", "").strip() == "1":
            return {"capture": True, "slot": "forced",
                    "reason": "forced manual capture "
                              "(AVIATIONSTACK_FORCE_CAPTURE=1); burns 4 quota requests"}
        slot = env.get("AVIATIONSTACK_CAPTURE_SLOT", "").strip().lower()
        if not slot:
            slot = "morning" if now.astimezone(timezone.utc).hour < 12 else "evening"
        if slot not in ("morning", "evening"):
            return {"capture": False, "slot": slot,
                    "reason": f"quota: unknown AVIATIONSTACK_CAPTURE_SLOT={slot!r}; "
                              "not querying to protect the free quota"}
        if slot == "evening":
            return {"capture": False, "slot": slot,
                    "reason": "quota: evening capture does not query AviationStack "
                              "(DAM+ALP morning only, free 100 requests/month)"}
        local = now.astimezone(ZoneInfo("Asia/Damascus"))
        days_in_month = calendar.monthrange(local.year, local.month)[1]
        if not AviationStackAdapter.is_quota_capture_day(local.day, days_in_month):
            return {"capture": False, "slot": slot,
                    "reason": "quota: not an AviationStack capture day "
                              f"({local.date().isoformat()}); 24 capture days/month "
                              "x 4 requests = 96 of the free 100/month"}
        return {"capture": True, "slot": slot,
                "reason": "morning quota capture day (DAM+ALP, 4 requests)"}

    def __init__(self):
        super().__init__(
            source_id="aviationstack_live",
            provider_name="AviationStack Flight Tracking API",
            source_type="commercial_api_feed",
            licensing="AviationStack API terms (Free/Standard)",
            supported_airports=list(AviationStackAdapter.CAPTURE_AIRPORTS),
            data_nature="rolling_operational_feed",
            default_url="https://api.aviationstack.com/v1/flights"
        )
        self.api_key = AVIATIONSTACK_KEY

    def fetch_airport_flights(self, airport_code: str) -> Dict[str, Any]:
        """
        Queries AviationStack if API key is provided in environment.
        Preserves existing verified snapshots when key is not configured.

        Returns an aggregate status plus a per-direction breakdown
        ("directions") so callers can count each airport/direction
        query as its own source unit: SUCCESS (records), EMPTY
        (200, zero records), or FAILED. A partial failure (one
        direction down, the other fine) stays visible in the
        breakdown instead of being hidden behind the aggregate.
        """
        code_upper = airport_code.upper()
        code_lower = airport_code.lower()
        if code_upper not in self.CAPTURE_AIRPORTS:
            return {
                "status": "SKIPPED",
                "airport_id": code_upper,
                "records_fetched": 0,
                "directions": [],
                "message": "quota: AviationStack capture scope is DAM+ALP only "
                           "(free 100 requests/month).",
                "error": None
            }
        if not self.api_key:
            return {
                "status": "SKIPPED",
                "airport_id": code_upper,
                "records_fetched": 0,
                "directions": [],
                "message": "AVIATIONSTACK_KEY not configured. Preserving existing verified raw snapshots.",
                "error": None
            }

        start_t = time.time()
        directions: List[Dict[str, Any]] = []

        for direction, iata_param in [("departures", "dep_iata"), ("arrivals", "arr_iata")]:
            url = f"{self.default_url}?access_key={self.api_key}&{iata_param}={code_upper}&limit=100"
            status_code, content, error = self.fetch_with_retry(url, timeout=15, max_retries=1)
            dir_result: Dict[str, Any] = {
                "direction": direction,
                "airport_id": code_upper,
                "records_fetched": 0,
                "http_status": status_code,
                "error": None,
            }
            if status_code == 200 and content:
                try:
                    data = json.loads(content.decode("utf-8"))
                except Exception as ex:
                    data = None
                    dir_result["status"] = "FAILED"
                    dir_result["error"] = f"JSON parse error for {direction}: {ex}"
                if data is not None:
                    api_error = data.get("error") if isinstance(data, dict) else None
                    if api_error:
                        # AviationStack can answer 200 with an error
                        # object (bad key, quota, restricted function).
                        # That is a failure, never an EMPTY success,
                        # and the raw file must not be overwritten.
                        detail = api_error.get("message") or api_error.get("code") or api_error
                        dir_result["status"] = "FAILED"
                        dir_result["error"] = f"AviationStack API error for {direction}: {detail}"
                    else:
                        self.save_raw_payload(
                            filename=f"aviationstack_{code_lower}_{direction}_raw.json",
                            data=data,
                            airport_id=code_upper,
                            source_url=f"{self.default_url}?{iata_param}={code_upper}",
                            http_status=status_code,
                            duration_seconds=round(time.time() - start_t, 2)
                        )
                        items = data.get("data", []) if isinstance(data, dict) else []
                        dir_result["records_fetched"] = len(items)
                        dir_result["status"] = "SUCCESS" if items else "EMPTY"
            else:
                dir_result["status"] = "FAILED"
                dir_result["error"] = error or f"HTTP {status_code}"

            if dir_result["status"] == "FAILED":
                self.record_failure(
                    code_upper,
                    dir_result["error"] or "AviationStack query failed",
                    status_code,
                    round(time.time() - start_t, 2),
                )
            directions.append(dir_result)

        duration = round(time.time() - start_t, 2)
        total_fetched = sum(d["records_fetched"] for d in directions)
        statuses = [d["status"] for d in directions]
        if "SUCCESS" in statuses:
            aggregate = "SUCCESS"
        elif "FAILED" in statuses:
            aggregate = "FAILED"
        else:
            aggregate = "EMPTY"
        errors = [d["error"] for d in directions if d["error"]]
        return {
            "status": aggregate,
            "airport_id": code_upper,
            "records_fetched": total_fetched,
            "directions": directions,
            "http_status": directions[-1]["http_status"] if directions else 0,
            "duration_seconds": duration,
            "error": "; ".join(errors) if errors else None,
        }
