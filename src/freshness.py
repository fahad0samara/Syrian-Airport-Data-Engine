"""Honest source-freshness computation for ingestion health reporting.

Historically ``source_registry.freshness_indicator`` was set to ``'fresh'``
on a successful fetch and never aged, and ``/api/ingestion/health`` returned
a hardcoded ``overall_status`` of ``"OPERATIONAL"``.  A source that had not
succeeded in weeks therefore still looked fresh.  This module derives
freshness from the *age* of ``last_successful_retrieval`` instead, so the
reported status cannot silently drift away from reality.

SLA policy
----------
Live sources are polled by the daily refresh, so they are expected to
succeed at least once per day.  Their SLA is 26 hours: one daily cycle
plus a two-hour grace period for a late or retried run.  The one
exception is ``aviationstack_live``: its free-tier quota plan captures
on only 24 evenly spread days per month (mornings only), so planned
gaps reach two days in 28-31-day months.  Its per-source SLA is
therefore 50 hours (two-day planned gap + 2h grace, same logic);
a 26h SLA would report it stale and degrade overall status on
~4-7 days every month for a deliberate quota skip.  Static or
archival sources (geospatial reference data, regulatory publications,
historical research aggregates) do not change on a daily cadence, carry
no SLA, and are reported as ``archival`` regardless of age.  Sources
whose access is blocked (paywall/institutional restrictions) are
reported as ``blocked`` and excluded from the overall status, since
their silence is a known, documented limitation rather than an outage.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Mapping, Optional

# Daily polling cadence + 2h grace for a late/retried run.
DAILY_SOURCE_SLA_HOURS = 26.0

# Per-source SLA overrides (hours), keyed by source_id, for sources
# whose planned capture cadence is not daily. AviationStack captures
# 24 evenly spread mornings/month (quota plan in
# src/adapters/aviationstack.py), so the longest planned gap is two
# days; 50h = that gap + the same 2h grace as the daily SLA.
SOURCE_ID_SLA_HOURS: Dict[str, float] = {
    "aviationstack_live": 50.0,
}

# source_type -> SLA in hours (None = static/archival, no SLA applies).
SOURCE_TYPE_SLA_HOURS: Dict[str, Optional[float]] = {
    # Live sources polled by the daily refresh.
    "official_portal": DAILY_SOURCE_SLA_HOURS,
    "republished_commercial_feed": DAILY_SOURCE_SLA_HOURS,
    "terrestrial_adsb_radar": DAILY_SOURCE_SLA_HOURS,
    "commercial_api_feed": DAILY_SOURCE_SLA_HOURS,
    # Static / archival sources: age alone never makes them "stale".
    "geospatial_open_data": None,
    "regulatory_publication": None,
    "research_aggregate": None,
    # Restricted sources are never polled; see access_status handling.
    "commercial_adsb_archive": None,
    "commercial_proprietary_api": None,
    "academic_adsb_archive": None,
}


def parse_timestamp(value: Any) -> Optional[datetime]:
    """Parse a stored timestamp into an aware UTC datetime, or None.

    Accepts datetimes, ISO-8601 strings (with ``Z`` or an offset), and
    the naive ``"YYYY-MM-DD HH:MM:SS"`` format SQLite stores, which is
    interpreted as UTC (matching how ingestion writes it).
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def sla_hours_for_source(
    source_type: Optional[str],
    access_status: Optional[str] = None,
    source_id: Optional[str] = None,
) -> Optional[float]:
    """Return the freshness SLA for a source, or None if none applies.

    Blocked sources never carry an SLA.  A per-source override
    (``SOURCE_ID_SLA_HOURS``, e.g. AviationStack's quota-planned
    non-daily cadence) wins over the type SLA.  An unknown but
    available source type defaults to the daily SLA so a newly added
    live source cannot silently present as fresh forever.
    """
    if access_status and access_status.startswith("blocked"):
        return None
    if source_id in SOURCE_ID_SLA_HOURS:
        return SOURCE_ID_SLA_HOURS[source_id]
    if source_type in SOURCE_TYPE_SLA_HOURS:
        return SOURCE_TYPE_SLA_HOURS[source_type]
    return DAILY_SOURCE_SLA_HOURS


def compute_source_freshness(
    last_successful_retrieval: Any,
    now: Optional[datetime] = None,
    sla_hours: Optional[float] = DAILY_SOURCE_SLA_HOURS,
) -> str:
    """Classify one source: fresh / stale / never_succeeded / archival."""
    if sla_hours is None:
        return "archival"
    last_success = parse_timestamp(last_successful_retrieval)
    if last_success is None:
        return "never_succeeded"
    age_hours = _age_hours(last_success, now)
    return "fresh" if age_hours <= sla_hours else "stale"


def _age_hours(last_success: datetime, now: Optional[datetime]) -> float:
    reference = parse_timestamp(now) if now is not None else datetime.now(timezone.utc)
    # A future timestamp (clock skew) is age zero, never negative.
    return max(0.0, (reference - last_success).total_seconds() / 3600.0)


def assess_source(
    source: Mapping[str, Any], now: Optional[datetime] = None
) -> Dict[str, Any]:
    """Return computed freshness fields to merge into a source record.

    Adds ``computed_freshness``, ``age_hours``, ``sla_hours`` and
    ``data_as_of`` (the last successful retrieval, ISO-8601 UTC).
    The stored ``freshness_indicator`` is left untouched for backward
    compatibility; consumers should prefer ``computed_freshness``.
    """
    access_status = source.get("access_status")
    sla_hours = sla_hours_for_source(
        source.get("source_type"), access_status, source.get("source_id")
    )
    last_success = parse_timestamp(source.get("last_successful_retrieval"))

    if access_status and access_status.startswith("blocked"):
        computed = "blocked"
    else:
        computed = compute_source_freshness(last_success, now=now, sla_hours=sla_hours)

    return {
        "computed_freshness": computed,
        "age_hours": round(_age_hours(last_success, now), 2) if last_success else None,
        "sla_hours": sla_hours,
        "data_as_of": last_success.isoformat() if last_success else None,
    }


def derive_overall_status(
    assessed_sources: Iterable[Mapping[str, Any]],
    recent_runs: Iterable[Mapping[str, Any]] = (),
) -> str:
    """Derive overall ingestion status from computed source freshness.

    Only SLA-bearing sources count; archival and blocked sources are
    excluded.  Returns:

    - ``OPERATIONAL``: every SLA source is fresh and the most recent
      ingestion run did not fail.
    - ``DEGRADED``: some (but not all) SLA sources are stale/never
      succeeded, a source's last attempt errored, or the most recent
      run failed while data is still within SLA.
    - ``STALE``: every SLA source is stale or has never succeeded.
    - ``UNKNOWN``: no SLA-bearing sources are registered.
    """
    sla_sources = [s for s in assessed_sources if s.get("sla_hours") is not None]
    if not sla_sources:
        return "UNKNOWN"

    unhealthy = [
        s for s in sla_sources if s.get("computed_freshness") != "fresh"
    ]
    if len(unhealthy) == len(sla_sources):
        return "STALE"
    if unhealthy:
        return "DEGRADED"

    # Data is within SLA, but a failed latest attempt means the pipeline
    # is not healthy right now and must not claim to be operational.
    if any(s.get("freshness_indicator") == "stale_error" for s in sla_sources):
        return "DEGRADED"
    runs = list(recent_runs)
    if runs and str(runs[0].get("status", "")).upper() == "FAILED":
        return "DEGRADED"

    return "OPERATIONAL"
