import calendar
import os
import time
import json
from datetime import date, datetime, timezone
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config import AVIATIONSTACK_KEY, PROCESSED_DATA_DIR
from src.adapters.base import BaseSourceAdapter

# Persistent quota ledger. It lives under data/processed/ on purpose:
# scripts/data_state.py snapshots data/processed/* (and data/raw/*.json
# plus the DB) into the accumulating data/daily state and restores it
# before the next run, so the ledger survives across CI runners. A
# ledger anywhere else (repo root, reports/) would be lost between
# runs and a re-run would burn quota again. It must not live in
# data/raw/*.json either: the aggregator ingests every raw JSON file
# into raw_source_records as if it were a source payload.
QUOTA_LEDGER_FILENAME = "aviationstack_quota_ledger.json"
QUOTA_LEDGER_ENV = "AVIATIONSTACK_QUOTA_LEDGER_PATH"


class QuotaLedgerError(RuntimeError):
    """The quota ledger exists but cannot be trusted (unreadable or
    malformed). Callers must fail closed: no ledger, no query."""


def quota_ledger_path(env: Optional[Dict[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    override = (env.get(QUOTA_LEDGER_ENV) or "").strip()
    if override:
        return Path(override)
    return PROCESSED_DATA_DIR / QUOTA_LEDGER_FILENAME


def load_quota_ledger(path: Path) -> Dict[str, Any]:
    """Load the reservation ledger; a missing file means no requests
    have been reserved yet. A present-but-malformed file raises
    QuotaLedgerError so the caller refuses to query rather than
    assuming a fresh quota."""
    if not path.is_file():
        return {"schema_version": 1, "reservations": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise QuotaLedgerError(f"unreadable quota ledger {path}: {exc}") from exc
    reservations = data.get("reservations") if isinstance(data, dict) else None
    if not isinstance(reservations, list) or any(
        not isinstance(r, dict)
        or not isinstance(r.get("month"), str)
        or not isinstance(r.get("capture_date"), str)
        or not isinstance(r.get("airport_id"), str)
        or not isinstance(r.get("direction"), str)
        for r in reservations
    ):
        raise QuotaLedgerError(f"malformed quota ledger {path}")
    return data


def save_quota_ledger(path: Path, ledger: Dict[str, Any]) -> None:
    """Atomically persist the ledger (tmp file + os.replace in the
    same directory) so a crash mid-write cannot corrupt the count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)


def quota_requests_used(ledger: Dict[str, Any], month: str) -> int:
    """Requests reserved in one calendar month (Asia/Damascus). The
    count is derived from the reservation entries, never stored
    separately, so it cannot drift from the audit trail."""
    return sum(1 for r in ledger["reservations"] if r["month"] == month)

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

    The calendar alone cannot stop a re-run (GitHub re-run, manual
    dispatch, repeated force) from querying again, so every request
    is reserved in a persistent ledger *before* it is issued (see
    QUOTA_LEDGER_FILENAME above): a scheduled capture never re-queries
    an airport/direction already reserved that Asia/Damascus day and
    never exceeds 96 requests in a calendar month; a forced capture
    may re-query but never exceeds the hard free-tier cap of 100.
    A corrupt/unwritable ledger fails closed (no query). Note the
    ledger assumes the provider quota resets with the calendar
    month; that reset cycle is not documented in this repo and
    still needs confirming against the AviationStack dashboard.
    """
    CAPTURE_AIRPORTS = ["DAM", "ALP"]
    REQUESTS_PER_CAPTURE = 4  # 2 airports x 2 directions
    CAPTURE_DAYS_PER_MONTH = 24
    MONTHLY_REQUEST_BUDGET = REQUESTS_PER_CAPTURE * CAPTURE_DAYS_PER_MONTH  # 96 of 100
    MONTHLY_REQUEST_HARD_CAP = 100  # free tier; forced captures stop here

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
                         env: Optional[Dict[str, str]] = None,
                         ledger_path: Optional[Path] = None) -> Dict[str, Any]:
        """Decide whether this run may query AviationStack.

        Slot mechanism: AVIATIONSTACK_CAPTURE_SLOT=morning|evening
        (the workflow sets it from the cron schedule); when unset,
        fall back to UTC hour (<12 morning, >=12 evening) -- the
        scheduled captures are 03:17 and 15:17 UTC. Only the morning
        slot queries, and only on a quota capture day (Asia/Damascus
        date). AVIATIONSTACK_FORCE_CAPTURE=1 overrides slot and
        calendar for a manual capture.

        Neither path overrides the persistent quota ledger: a
        scheduled capture is refused when all 4 airport/direction
        units were already reserved today (a re-run must not burn
        another 4 requests) or when the month would exceed the
        96-request budget; a forced capture may re-query today but
        is refused past the 100-request hard cap. An unreadable
        ledger refuses the capture (fail closed).
        """
        env = os.environ if env is None else env
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        local = now.astimezone(ZoneInfo("Asia/Damascus"))
        capture_date = local.date().isoformat()
        month = capture_date[:7]
        forced = env.get("AVIATIONSTACK_FORCE_CAPTURE", "").strip() == "1"
        if forced:
            slot = "forced"
        else:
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
            days_in_month = calendar.monthrange(local.year, local.month)[1]
            if not AviationStackAdapter.is_quota_capture_day(local.day, days_in_month):
                return {"capture": False, "slot": slot,
                        "reason": "quota: not an AviationStack capture day "
                                  f"({capture_date}); 24 capture days/month "
                                  "x 4 requests = 96 of the free 100/month"}

        path = ledger_path if ledger_path is not None else quota_ledger_path(env)
        try:
            ledger = load_quota_ledger(path)
        except QuotaLedgerError as exc:
            return {"capture": False, "slot": slot, "capture_date": capture_date,
                    "reason": f"quota: {exc}; refusing to query AviationStack "
                              "without a trustworthy request counter"}
        used = quota_requests_used(ledger, month)
        cap = (AviationStackAdapter.MONTHLY_REQUEST_HARD_CAP if forced
               else AviationStackAdapter.MONTHLY_REQUEST_BUDGET)
        already_today = {
            (r["airport_id"], r["direction"])
            for r in ledger["reservations"]
            if r["capture_date"] == capture_date
        }
        all_units = {(aid, direction)
                     for aid in AviationStackAdapter.CAPTURE_AIRPORTS
                     for direction in ("departures", "arrivals")}
        remaining_units = (AviationStackAdapter.REQUESTS_PER_CAPTURE if forced
                           else len(all_units - already_today))
        base = {"slot": slot, "capture_date": capture_date,
                "quota_requests_used": used, "quota_budget": cap}
        if remaining_units == 0:
            return {**base, "capture": False,
                    "reason": f"quota: AviationStack already captured on "
                              f"{capture_date} (all 4 DAM+ALP units reserved; "
                              f"{used}/{cap} requests used in {month}); "
                              "re-run does not query again"}
        if used + remaining_units > cap:
            return {**base, "capture": False,
                    "reason": f"quota: AviationStack monthly budget exhausted "
                              f"({used}/{cap} requests used in {month}); "
                              "refusing to exceed the free-tier plan"}
        if forced:
            reason = ("forced manual capture (AVIATIONSTACK_FORCE_CAPTURE=1); "
                      f"burns 4 quota requests ({used}/{cap} used in {month})")
        elif already_today:
            reason = (f"morning quota capture day ({capture_date}); "
                      f"{len(already_today)} of 4 units already reserved today, "
                      f"only the remaining {remaining_units} will query "
                      f"({used}/{cap} used in {month})")
        else:
            reason = (f"morning quota capture day (DAM+ALP, 4 requests; "
                      f"{used}/{cap} used in {month})")
        return {**base, "capture": True, "reason": reason}

    def __init__(self, ledger_path: Optional[Path] = None):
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
        self.ledger_path = ledger_path if ledger_path is not None else quota_ledger_path()

    def _reserve_quota_unit(self, capture_date: date, airport_id: str,
                            direction: str, capture_mode: str) -> Tuple[bool, str, int]:
        """Reserve one request in the persistent ledger *before* it is
        issued, so a crash or re-run afterwards cannot re-burn it.

        Scheduled mode refuses a unit already reserved that day and
        stops at the 96-request monthly budget; forced mode may
        re-query the same unit but stops at the 100 hard cap. Any
        ledger read/write problem refuses the request (fail closed).
        Returns (allowed, reason, requests_used_this_month)."""
        month = capture_date.isoformat()[:7]
        cap = (self.MONTHLY_REQUEST_HARD_CAP if capture_mode == "forced"
               else self.MONTHLY_REQUEST_BUDGET)
        try:
            ledger = load_quota_ledger(self.ledger_path)
        except QuotaLedgerError as exc:
            return False, f"quota: {exc}; not querying", 0
        used = quota_requests_used(ledger, month)
        if capture_mode != "forced" and any(
            r["capture_date"] == capture_date.isoformat()
            and r["airport_id"] == airport_id
            and r["direction"] == direction
            for r in ledger["reservations"]
        ):
            return False, (f"quota: {airport_id} {direction} already captured on "
                           f"{capture_date.isoformat()} ({used}/{cap} requests "
                           f"used in {month}); re-run does not query again"), used
        if used + 1 > cap:
            return False, (f"quota: AviationStack monthly budget exhausted "
                           f"({used}/{cap} requests used in {month}); "
                           "refusing to exceed the free-tier plan"), used
        ledger["reservations"].append({
            "month": month,
            "capture_date": capture_date.isoformat(),
            "airport_id": airport_id,
            "direction": direction,
            "mode": capture_mode,
            "reserved_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            save_quota_ledger(self.ledger_path, ledger)
        except OSError as exc:
            return False, (f"quota: cannot persist quota ledger "
                           f"{self.ledger_path}: {exc}; not querying"), used
        return True, "", used + 1

    def fetch_airport_flights(self, airport_code: str,
                              capture_mode: str = "scheduled",
                              now: Optional[datetime] = None) -> Dict[str, Any]:
        """
        Queries AviationStack if API key is provided in environment.
        Preserves existing verified snapshots when key is not configured.

        Every direction request is first reserved in the persistent
        quota ledger (see _reserve_quota_unit); a refused reservation
        is a SKIPPED direction and no request is issued.

        Returns an aggregate status plus a per-direction breakdown
        ("directions") so callers can count each airport/direction
        query as its own source unit: SUCCESS (records), EMPTY
        (200, zero records), FAILED, or SKIPPED (quota guard). A
        partial failure (one direction down, the other fine) stays
        visible in the breakdown instead of being hidden behind the
        aggregate.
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

        if capture_mode not in ("scheduled", "forced"):
            return {
                "status": "SKIPPED",
                "airport_id": code_upper,
                "records_fetched": 0,
                "directions": [],
                "message": f"quota: unknown capture_mode={capture_mode!r}; not querying.",
                "error": None
            }

        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        capture_date = now.astimezone(ZoneInfo("Asia/Damascus")).date()

        start_t = time.time()
        directions: List[Dict[str, Any]] = []
        quota_used: Optional[int] = None

        for direction, iata_param in [("departures", "dep_iata"), ("arrivals", "arr_iata")]:
            allowed, reason, quota_used = self._reserve_quota_unit(
                capture_date, code_upper, direction, capture_mode)
            if not allowed:
                directions.append({
                    "direction": direction,
                    "airport_id": code_upper,
                    "records_fetched": 0,
                    "http_status": 0,
                    "status": "SKIPPED",
                    "error": reason,
                })
                continue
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
                            duration_seconds=round(time.time() - start_t, 2),
                            direction=direction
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
                    direction=direction,
                )
            directions.append(dir_result)

        duration = round(time.time() - start_t, 2)
        total_fetched = sum(d["records_fetched"] for d in directions)
        statuses = [d["status"] for d in directions]
        if "SUCCESS" in statuses:
            aggregate = "SUCCESS"
        elif "FAILED" in statuses:
            aggregate = "FAILED"
        elif "EMPTY" in statuses:
            aggregate = "EMPTY"
        else:
            aggregate = "SKIPPED"
        errors = [d["error"] for d in directions
                  if d["error"] and d["status"] == "FAILED"]
        if not errors and aggregate == "SKIPPED":
            errors = [d["error"] for d in directions if d["error"]]
        return {
            "status": aggregate,
            "airport_id": code_upper,
            "records_fetched": total_fetched,
            "directions": directions,
            "http_status": directions[-1]["http_status"] if directions else 0,
            "duration_seconds": duration,
            "capture_date": capture_date.isoformat(),
            "capture_mode": capture_mode,
            "quota_requests_used": quota_used,
            "error": "; ".join(errors) if errors else None,
        }
