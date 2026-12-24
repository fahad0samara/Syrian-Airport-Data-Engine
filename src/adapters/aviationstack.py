import calendar
import logging
import os
import re
import time
import json
from datetime import date, datetime, timezone
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
from zoneinfo import ZoneInfo

from src.config import AVIATIONSTACK_KEY, PROCESSED_DATA_DIR, RAW_DATA_DIR
from src.adapters.base import BaseSourceAdapter

logger = logging.getLogger(__name__)

# Persistent quota ledger. It lives under data/processed/ on purpose:
# scripts/data_state.py snapshots data/processed/* (and non-licensed
# data/raw/*.json plus the DB; licensed raw payloads are excluded) into the accumulating data/daily state and restores it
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
    # Provider-quota stops (see _record_provider_quota_stop) are part
    # of the trusted state: a malformed stop list must fail closed
    # too, never be silently ignored and re-query a quota the
    # provider already refused today.
    stops = data.get("provider_quota_stops", [])
    if not isinstance(stops, list) or any(
        not isinstance(s, dict)
        or not isinstance(s.get("capture_date"), str)
        or not isinstance(s.get("reason"), str)
        for s in stops
    ):
        raise QuotaLedgerError(f"malformed quota ledger {path}")
    # The consecutive-stop streak counter (see
    # consecutive_provider_quota_stop_days) is trusted state too:
    # a malformed counter must fail closed, never silently reset
    # the escalation signal to zero.
    streak = data.get("provider_quota_stop_streak")
    if streak is not None and (
        not isinstance(streak, dict)
        or not isinstance(streak.get("count"), int)
        or isinstance(streak.get("count"), bool)
        or streak.get("count", 0) < 0
        or not isinstance(streak.get("last_capture_date"), str)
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


def provider_quota_stop_for(ledger: Dict[str, Any],
                            capture_date: str) -> Optional[Dict[str, Any]]:
    """The provider-quota stop recorded for one Asia/Damascus day,
    if the provider already refused a request that day for quota /
    rate-limit reasons (HTTP 429 or a quota error object)."""
    for stop in reversed(ledger.get("provider_quota_stops", [])):
        if stop.get("capture_date") == capture_date:
            return stop
    return None


# Capture days are at most 2 calendar days apart (24 evenly spread
# days/month, incl. day 1 and the last day, so the month boundary
# is a 1-day gap). Two provider-quota stops at most 2 days apart
# therefore hit consecutive capture days with no successful probe
# in between; a wider gap means at least one capture day passed
# without a stop (or a run was missed), so the streak resets.
MAX_CONSECUTIVE_STOP_GAP_DAYS = 2
ESCALATION_STOP_STREAK = 2


def consecutive_provider_quota_stop_days(
        stop_dates, capture_date: str) -> Tuple[int, List[str]]:
    """(count, dates) of the provider-quota stop streak ending on
    capture_date, oldest first. capture_date must itself be a stop
    date (callers recording today's stop pass it in); otherwise the
    streak ending that day is (0, [])."""
    try:
        end = date.fromisoformat(capture_date)
    except ValueError:
        return 0, []
    days = set()
    for raw in stop_dates:
        try:
            days.add(date.fromisoformat(raw))
        except (TypeError, ValueError):
            continue
    if end not in days:
        return 0, []
    streak = [end]
    cursor = end
    while True:
        previous = [d for d in days
                    if d < cursor
                    and (cursor - d).days <= MAX_CONSECUTIVE_STOP_GAP_DAYS]
        if not previous:
            break
        cursor = max(previous)
        streak.append(cursor)
    streak.reverse()
    return len(streak), [d.isoformat() for d in streak]


def _stop_escalation_suffix(count: int, dates: List[str]) -> str:
    """Explicit escalation text once stops repeat on consecutive
    capture days: without it a transient-looking 429 repeated for
    days stays a green SKIPPED and the source is lost silently.
    No automatic issue is created (no such pattern exists in this
    repo); the warning rides the run result / decision reason,
    which is what the ingestion summary and log surface."""
    if count < ESCALATION_STOP_STREAK:
        return ""
    return (f"; ESCALATION: provider quota/rate limit has now "
            f"stopped AviationStack on {count} consecutive capture "
            f"days ({', '.join(dates)}); the run stays green "
            f"(SKIPPED) while this source is lost -- owner "
            f"attention needed (check AviationStack quota/key/plan)")


# AviationStack quota/rate-limit error identification. Deliberately
# narrow: only exhaustion language matches. A bare "quota" (e.g. a
# plan/function rejection mentioning a quota feature), a bare
# "monthly/request limit" (e.g. an invalid limit parameter), or a
# bare "limit" must stay FAILED -- only quota exhaustion is a
# reported SKIPPED, because only it is an expected free-tier state
# rather than a defect. Known provider code: 104 usage_limit_reached.
_QUOTA_ERROR_RE = re.compile(
    r"usage[ _-]?limit"
    r"|rate[ _-]?limit[ _-]?(?:reached|exceeded)"
    r"|quota\b[^.]{0,24}\b(?:reached|exceeded|exhausted)\b"
    r"|exceed\w*\b[^.]{0,24}\bquota\b"
    r"|(?:monthly|request|api) limit (?:reached|exceeded)"
    r"|limit (?:reached|exceeded)"
    r"|too many requests",
    re.IGNORECASE,
)


def is_provider_quota_error(api_error: Any) -> bool:
    """True when a 200-with-error-object payload is the provider
    reporting quota / rate-limit exhaustion."""
    if isinstance(api_error, dict):
        code = str(api_error.get("code", "")).strip().lower()
        if code in ("104", "429", "usage_limit_reached",
                    "rate_limit_reached", "quota_exceeded"):
            return True
        # The status may arrive as a string ("429"), not only int.
        for field in ("status", "status_code", "http_status"):
            value = api_error.get(field)
            if isinstance(value, bool):
                continue
            if value == 429 or str(value).strip() == "429":
                return True
        text = f"{code} {api_error.get('message', '')}"
    else:
        text = str(api_error)
    return bool(_QUOTA_ERROR_RE.search(text))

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

    Provider-side quota exhaustion (HTTP 429, or a 200 error object
    reporting a usage/rate limit) is likewise a reported SKIPPED,
    never a FAILED: it is the expected free-tier end state, not a
    defect, and must not turn every later capture day red. The
    first such refusal is recorded in the ledger as a
    provider-quota stop for that Asia/Damascus day and every
    remaining unit that day (both directions, DAM and ALP, re-runs
    and forced captures included) is SKIPPED without issuing a
    request. The stop is day-scoped on purpose: a transient rate
    limit must not block the rest of the month, so the next capture
    day probes once and stops again the same way if the provider
    still refuses. Non-quota API errors (invalid key, restricted
    function) stay FAILED.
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
        stop = provider_quota_stop_for(ledger, capture_date)
        if stop is not None:
            streak_count, streak_dates = \
                consecutive_provider_quota_stop_days(
                    [st["capture_date"]
                     for st in ledger.get("provider_quota_stops", [])],
                    capture_date)
            suffix = _stop_escalation_suffix(streak_count, streak_dates)
            if suffix and "ESCALATION:" not in stop["reason"]:
                stop = {**stop, "reason": stop["reason"] + suffix}
            # The provider itself refused for quota/rate-limit
            # reasons today. Forced captures do not override this:
            # forcing re-queries a quota the provider just said is
            # exhausted. Tomorrow probes again (day-scoped stop).
            return {**base, "capture": False,
                    "provider_quota_stop_streak": streak_count,
                    "reason": f"quota: provider quota/rate limit already "
                              f"reported on {capture_date} "
                              f"({stop['reason']}); skipping the remaining "
                              "AviationStack units today without querying"}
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
        # In-process mirror of today's provider-quota stop, so the
        # remaining units of this run stop even if persisting the
        # stop to the ledger fails (the ledger copy covers re-runs
        # and the other airport in a fresh process).
        self._provider_quota_stops: Dict[str, str] = {}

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
        stop_reason = self._provider_quota_stops.get(capture_date.isoformat())
        if stop_reason is None:
            stop = provider_quota_stop_for(ledger, capture_date.isoformat())
            stop_reason = stop["reason"] if stop is not None else None
        if stop_reason is not None:
            streak_count, streak_dates = \
                consecutive_provider_quota_stop_days(
                    [st["capture_date"]
                     for st in ledger.get("provider_quota_stops", [])],
                    capture_date.isoformat())
            suffix = _stop_escalation_suffix(streak_count, streak_dates)
            if suffix and "ESCALATION:" not in stop_reason:
                stop_reason = stop_reason + suffix
            return False, (f"quota: provider quota/rate limit already "
                           f"reported on {capture_date.isoformat()} "
                           f"({stop_reason}); skipping the remaining "
                           "AviationStack units today without querying"), used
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

    def _record_provider_quota_stop(self, capture_date: date,
                                    airport_id: str, direction: str,
                                    http_status: int, detail: str) -> str:
        """Record that the provider refused for quota/rate-limit
        reasons today, so every remaining unit today is SKIPPED
        without a request. Persisted in the quota ledger (survives
        re-runs) and mirrored in-process (covers this run even if
        persistence fails, which is then stated in the reason --
        never silently dropped). The ledger also stores the
        consecutive-capture-day stop streak; at >= 2 the returned
        reason carries an explicit ESCALATION warning, so repeated
        stops cannot stay a silent green SKIPPED. Returns the
        explicit SKIPPED reason for the refused direction."""
        base_reason = (f"quota: provider quota/rate limit for {airport_id} "
                       f"{direction} on {capture_date.isoformat()} "
                       f"(HTTP {http_status}: {detail}); skipping the "
                       "remaining AviationStack units today without querying")
        reason = base_reason
        try:
            ledger = load_quota_ledger(self.ledger_path)
            existing_dates = [st["capture_date"] for st in
                              ledger.get("provider_quota_stops", [])]
            streak_count, streak_dates = \
                consecutive_provider_quota_stop_days(
                    existing_dates + [capture_date.isoformat()],
                    capture_date.isoformat())
            reason = base_reason + _stop_escalation_suffix(
                streak_count, streak_dates)
            self._provider_quota_stops[capture_date.isoformat()] = reason
            if provider_quota_stop_for(ledger, capture_date.isoformat()) is None:
                ledger.setdefault("provider_quota_stops", []).append({
                    "capture_date": capture_date.isoformat(),
                    "month": capture_date.isoformat()[:7],
                    "airport_id": airport_id,
                    "direction": direction,
                    "http_status": http_status,
                    "consecutive_stop_days": streak_count,
                    "reason": reason,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                })
                ledger["provider_quota_stop_streak"] = {
                    "count": streak_count,
                    "last_capture_date": capture_date.isoformat(),
                    "dates": streak_dates,
                }
                save_quota_ledger(self.ledger_path, ledger)
        except (QuotaLedgerError, OSError) as exc:
            reason += (f"; WARNING: could not persist the provider-quota "
                       f"stop to {self.ledger_path}: {exc}; remaining "
                       "units this run are still skipped, but a re-run "
                       "today may probe once more")
            self._provider_quota_stops[capture_date.isoformat()] = reason
            logger.warning("AviationStack %s", reason)
        return reason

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
        (200, zero records; previous raw payload preserved, never
        overwritten), FAILED, or SKIPPED (quota guard, including
        provider-side 429/quota errors, which also stop the
        remaining units today). A partial failure (one direction
        down, the other fine) stays visible in the breakdown
        instead of being hidden behind the aggregate, and a
        truncated page (pagination.total > count at limit=100) is
        a SUCCESS only with an explicit truncation warning on the
        direction, the aggregate "warnings", and the log.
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
                    "warning": None,
                    "truncated": False,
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
                "warning": None,
                "truncated": False,
            }
            if status_code == 429:
                # Provider quota / rate limit: a reported SKIPPED,
                # never FAILED (no red run for the expected
                # free-tier end state), and the remaining units
                # today stop without issuing requests.
                dir_result["status"] = "SKIPPED"
                dir_result["error"] = self._record_provider_quota_stop(
                    capture_date, code_upper, direction, status_code,
                    error or "HTTP 429 Too Many Requests")
                logger.warning("AviationStack %s", dir_result["error"])
            elif status_code == 200 and content:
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
                        # Never an EMPTY success, and the raw file
                        # must not be overwritten. A quota/rate-limit
                        # error is a reported SKIPPED that stops the
                        # remaining units today; any other API error
                        # (invalid key, restricted function) is a
                        # FAILED defect and the other direction is
                        # still attempted.
                        if isinstance(api_error, dict):
                            detail = (api_error.get("message")
                                      or api_error.get("code") or api_error)
                        else:
                            detail = api_error
                        if is_provider_quota_error(api_error):
                            dir_result["status"] = "SKIPPED"
                            dir_result["error"] = \
                                self._record_provider_quota_stop(
                                    capture_date, code_upper, direction,
                                    status_code, str(detail))
                            logger.warning("AviationStack %s",
                                           dir_result["error"])
                        else:
                            dir_result["status"] = "FAILED"
                            dir_result["error"] = \
                                f"AviationStack API error for {direction}: {detail}"
                    else:
                        items = data.get("data", []) if isinstance(data, dict) else []
                        if not isinstance(items, list):
                            dir_result["status"] = "FAILED"
                            dir_result["error"] = (
                                f"AviationStack malformed payload for "
                                f"{direction}: 'data' is not a list")
                            items = []
                        else:
                            # Truncation guard: limit=100 with no
                            # offset paging (paging would burn quota;
                            # that is an owner decision). If the
                            # provider says more records exist than
                            # this page carries, the partial page is
                            # still saved -- it is real data -- but
                            # never as a silent SUCCESS: explicit
                            # warning on the direction, in the log,
                            # in the aggregate, and in the
                            # ingestion_runs error_message.
                            pagination = (data.get("pagination")
                                          if isinstance(data, dict) else None)
                            warning = None
                            if isinstance(pagination, dict):
                                total = pagination.get("total")
                                count = pagination.get("count")
                                if isinstance(total, int) \
                                        and not isinstance(total, bool):
                                    page = count if isinstance(count, int) \
                                        and not isinstance(count, bool) \
                                        else len(items)
                                    if total > page or total > len(items):
                                        warning = (
                                            f"truncated: AviationStack "
                                            f"{code_upper} {direction} "
                                            f"pagination.total={total} > "
                                            f"count={page} "
                                            f"(fetched={len(items)}, "
                                            f"limit=100, no offset paging); "
                                            f"{total - len(items)} record(s) "
                                            "missing from this capture")
                            if items:
                                self.save_raw_payload(
                                    filename=f"aviationstack_{code_lower}_{direction}_raw.json",
                                    data=data,
                                    airport_id=code_upper,
                                    source_url=f"{self.default_url}?{iata_param}={code_upper}",
                                    http_status=status_code,
                                    error_message=warning,
                                    duration_seconds=round(time.time() - start_t, 2),
                                    direction=direction
                                )
                                dir_result["records_fetched"] = len(items)
                                dir_result["status"] = "SUCCESS"
                            else:
                                # EMPTY must never overwrite the
                                # previous raw payload: a zero-record
                                # page (provider hiccup, empty
                                # window) would erase the last real
                                # capture's raw continuity. Log the
                                # EMPTY run without persisting a
                                # payload, exactly like FR24.
                                filename = (f"aviationstack_{code_lower}_"
                                            f"{direction}_raw.json")
                                previous = RAW_DATA_DIR / filename
                                empty_warning = (
                                    f"EMPTY response for {code_upper} "
                                    f"{direction}; previous raw payload "
                                    f"{'preserved' if previous.is_file() else 'absent, none created'} "
                                    f"({filename} not overwritten)")
                                # Persist the EMPTY reason in
                                # ingestion_runs.error_message (where
                                # consumers read it), not only in
                                # the returned dict; include any
                                # truncation warning alongside it.
                                self.record_empty(
                                    code_upper,
                                    direction=direction,
                                    http_status=status_code,
                                    duration_seconds=round(
                                        time.time() - start_t, 2),
                                    error_message=(
                                        f"{warning}; {empty_warning}"
                                        if warning else empty_warning),
                                )
                                dir_result["status"] = "EMPTY"
                                dir_result["warning"] = empty_warning
                            if warning:
                                dir_result["truncated"] = True
                                if dir_result["warning"]:
                                    warning = (f"{warning}; "
                                               f"{dir_result['warning']}")
                                dir_result["warning"] = warning
                                dir_result["error"] = warning
                                logger.warning("AviationStack %s", warning)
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
        # Explicit warnings (truncation, EMPTY-preserved, provider
        # quota stop beside a successful direction) ride the
        # aggregate too, so a SUCCESS aggregate is never silent
        # about a partial capture. Deduplicated, order preserved.
        warnings: List[str] = []
        for d in directions:
            for text in (d.get("warning"),
                         d["error"] if d["status"] == "SKIPPED" else None):
                # Keep the text in "warnings" even when it also
                # rides "error" (all-SKIPPED aggregate): consumers
                # reading warnings must see e.g. the quota-stop
                # ESCALATION, not only consumers reading error.
                if text and text not in warnings:
                    warnings.append(text)
        if warnings and aggregate != "SKIPPED":
            errors = errors + warnings
        # Current consecutive-capture-day stop streak (0 when today
        # had no provider-quota stop), read back from the ledger so
        # the run result states it explicitly beside any ESCALATION
        # warning in "warnings"/"error".
        stop_streak = 0
        try:
            stop_streak, _ = consecutive_provider_quota_stop_days(
                [st["capture_date"] for st in
                 load_quota_ledger(self.ledger_path).get(
                     "provider_quota_stops", [])],
                capture_date.isoformat())
        except QuotaLedgerError:
            stop_streak = 0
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
            "provider_quota_stop_streak": stop_streak,
            "warnings": warnings,
            "truncated": any(d.get("truncated") for d in directions),
            "error": "; ".join(errors) if errors else None,
        }
