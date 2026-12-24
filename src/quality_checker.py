import json
from collections import Counter
from datetime import datetime, timezone
from typing import Dict, Any, List

from src.config import REPORTS_DIR, SYRIAN_AIRPORTS_REGISTRY, SYRIAN_AIRPORT_IATAS
from src.database import get_connection


def _check(name: str, status: str, metric_value: float, details: str) -> Dict[str, Any]:
    """One audit check. ``passed`` stays 1/0 for existing consumers;
    ``status`` distinguishes a genuine failure from a check that could
    not be evaluated because its input population is absent. Absence
    is never a pass: not_evaluable always has passed == 0."""
    return {
        "check_name": name,
        "passed": 1 if status == "passed" else 0,
        "status": status,
        "metric_value": float(metric_value),
        "details": details,
    }


def _not_evaluable(name: str, population: str) -> Dict[str, Any]:
    return _check(
        name, "not_evaluable", 0.0,
        f"Not evaluable: no {population} supplied; absence of data "
        f"is not a pass.",
    )


def _sample(values, limit: int = 10) -> str:
    values = sorted(str(v) for v in values)
    shown = ", ".join(values[:limit])
    if len(values) > limit:
        shown += f", ... (+{len(values) - limit} more)"
    return shown


def run_quality_audit(
    events: List[Dict[str, Any]],
    dam_daily_movements: List[Dict[str, Any]],
    hist_records: List[Dict[str, Any]],
    all_daily_movements: List[Dict[str, Any]] = None,
    persist: bool = True
) -> Dict[str, Any]:
    """Run the ten data-quality checks over the supplied populations.

    Every check examines a named population (flight events, daily
    movements, the historical 2024 series, the Damascus daily table).
    When that population is empty the check is not_evaluable and counts
    as not passed, so an empty database scores 0/10 -- never a vacuous
    pass -- and a single event without historical/daily records cannot
    score 10/10. Details text is conditional on the outcome: a failing
    or unevaluable check never claims verification.
    """
    events = list(events or [])
    dam_daily_movements = list(dam_daily_movements or [])
    hist_records = list(hist_records or [])
    checks = []

    # 1. Airport Identifiers Validity
    # All events must map to a recognized Syrian airport in the registry
    if not events:
        checks.append(_not_evaluable(
            "airport_identifiers_validity", "flight events"))
    else:
        valid_airport_ids = set(SYRIAN_AIRPORTS_REGISTRY.keys())
        invalid_airports = [e for e in events
                            if e.get("airport_id") not in valid_airport_ids]
        if invalid_airports:
            checks.append(_check(
                "airport_identifiers_validity", "failed",
                len(invalid_airports),
                f"FAILED: {len(invalid_airports)} of {len(events)} events "
                f"had unrecognized airport IDs: "
                f"{_sample({e.get('airport_id') for e in invalid_airports})}.",
            ))
        else:
            checks.append(_check(
                "airport_identifiers_validity", "passed", 0.0,
                f"All {len(events)} events have valid Syrian airport IDs "
                f"({sorted(valid_airport_ids)}).",
            ))

    # 2. No synthetic zero fill on missing dates
    # Verify that every entry in daily movements corresponds to actual
    # observed events. An explicitly empty all_daily_movements is an
    # empty population, not a cue to fall back to the Damascus table.
    if all_daily_movements is not None:
        target_daily = list(all_daily_movements)
        daily_population = "daily_airport_movements rows"
    else:
        target_daily = [{"airport_id": "DAM", **d}
                        for d in dam_daily_movements]
        daily_population = "damascus_daily_movements rows"
    if not events or not target_daily:
        missing = []
        if not events:
            missing.append("flight events")
        if not target_daily:
            missing.append(daily_population)
        checks.append(_not_evaluable(
            "no_synthetic_zeros_on_missing_dates", " or ".join(missing)))
    else:
        event_dates_by_apt = {(e.get("airport_id"), e.get("flight_date"))
                              for e in events}
        malformed_daily = [d for d in target_daily
                           if not d.get("airport_id")
                           or not d.get("flight_date")]
        daily_dates_by_apt = {(d.get("airport_id"), d.get("flight_date"))
                              for d in target_daily} - {(None, None)}
        unobserved_dates = {pair for pair in daily_dates_by_apt
                            if None not in pair} - event_dates_by_apt
        pair_counts = Counter(
            (d.get("airport_id"), d.get("flight_date"))
            for d in target_daily
            if d.get("airport_id") and d.get("flight_date"))
        duplicate_pairs = {pair for pair, n in pair_counts.items()
                           if n > 1}
        problems = (len(unobserved_dates) + len(malformed_daily)
                    + len(duplicate_pairs))
        if problems:
            parts = []
            if duplicate_pairs:
                parts.append(
                    f"{len(duplicate_pairs)} airport/date pairs have "
                    f"duplicate daily rows: "
                    f"{_sample(f'{a} {d}' for a, d in duplicate_pairs)}")
            if unobserved_dates:
                parts.append(
                    f"{len(unobserved_dates)} daily rows have no matching "
                    f"observed events (synthetic or stale dates): "
                    f"{_sample(f'{a} {d}' for a, d in unobserved_dates)}")
            if malformed_daily:
                parts.append(
                    f"{len(malformed_daily)} daily rows are missing "
                    f"airport_id/flight_date")
            checks.append(_check(
                "no_synthetic_zeros_on_missing_dates", "failed", problems,
                "FAILED: " + "; ".join(parts) + ".",
            ))
        else:
            checks.append(_check(
                "no_synthetic_zeros_on_missing_dates", "passed", 0.0,
                f"All {len(target_daily)} daily movement rows correspond "
                f"to dates with genuine observed flights; no zero-filled "
                f"synthetic dates.",
            ))

    # 3. No estimated passenger or cargo figures
    if not events:
        checks.append(_not_evaluable(
            "no_speculative_passenger_or_cargo_estimates", "flight events"))
    else:
        forbidden_keys = {"passenger_count", "estimated_passengers",
                          "cargo_tonnage", "cargo_weight_kg",
                          "estimated_cargo"}
        forbidden_found = Counter(
            k for e in events for k in forbidden_keys if k in e)
        # Daily aggregates carry passengers/cargo columns that must
        # stay null; a non-null value there is a speculative estimate
        # even though no event row carries the forbidden keys.
        for row in list(dam_daily_movements) + list(all_daily_movements or []):
            for key in ("passengers", "cargo"):
                if row.get(key) is not None:
                    forbidden_found[key] += 1
        if forbidden_found:
            checks.append(_check(
                "no_speculative_passenger_or_cargo_estimates", "failed",
                sum(forbidden_found.values()),
                f"FAILED: found forbidden passenger/cargo estimate keys "
                f"in flight events: "
                f"{_sample(f'{k} x{v}' for k, v in forbidden_found.items())}. "
                f"Passenger/cargo figures must not be generated from "
                f"aircraft capacity.",
            ))
        else:
            checks.append(_check(
                "no_speculative_passenger_or_cargo_estimates", "passed", 0.0,
                f"Verified: zero estimated passenger counts or cargo "
                f"tonnages in {len(events)} events.",
            ))

    # 4. Valid operational statuses
    if not events:
        checks.append(_not_evaluable(
            "flight_status_taxonomy_validity", "flight events"))
    else:
        allowed_statuses = {"landed", "departed", "active", "scheduled",
                            "cancelled", "diverted", "unknown"}
        invalid_statuses = [e for e in events
                            if e.get("flight_status") not in allowed_statuses]
        if invalid_statuses:
            checks.append(_check(
                "flight_status_taxonomy_validity", "failed",
                len(invalid_statuses),
                f"FAILED: {len(invalid_statuses)} of {len(events)} events "
                f"have flight_status outside {sorted(allowed_statuses)}: "
                f"{_sample({e.get('flight_status') for e in invalid_statuses})}.",
            ))
        else:
            checks.append(_check(
                "flight_status_taxonomy_validity", "passed", 0.0,
                f"All {len(events)} events adhere to standard statuses "
                f"{sorted(allowed_statuses)}.",
            ))

    # 5. Route Classification Integrity
    # If connected airport is Syrian, must be domestic; if foreign,
    # must be international. Events without a connected airport cannot
    # be classified and do not count as examined.
    routable = [e for e in events
                if (e.get("connected_airport_iata") or "").strip()]
    if not routable:
        checks.append(_not_evaluable(
            "route_classification_integrity",
            "flight events with a connected airport"))
    else:
        misclassified_routes = []
        for e in routable:
            conn = (e.get("connected_airport_iata") or "").strip().upper()
            rtype = e.get("route_type")
            if conn == str(e.get("airport_id") or "").strip().upper():
                # Self-pair (DAM->DAM) is not a domestic route.
                misclassified_routes.append(e.get("event_id"))
                continue
            if conn in SYRIAN_AIRPORT_IATAS and rtype != "domestic":
                misclassified_routes.append(e.get("event_id"))
            elif conn not in SYRIAN_AIRPORT_IATAS and rtype != "international":
                misclassified_routes.append(e.get("event_id"))
        if misclassified_routes:
            checks.append(_check(
                "route_classification_integrity", "failed",
                len(misclassified_routes),
                f"FAILED: {len(misclassified_routes)} of {len(routable)} "
                f"routable events are misclassified against the Syrian "
                f"domestic vs international registry.",
            ))
        else:
            checks.append(_check(
                "route_classification_integrity", "passed", 0.0,
                f"Route classification matches the IATA/ICAO territorial "
                f"registry for all {len(routable)} routable events "
                f"(Syrian domestic vs international); "
                f"0 misclassifications.",
            ))

    # 6. Deduplication Uniqueness
    # Key semantics are unchanged: a genuine duplicate-key failure in
    # the accumulated data must stay visible (and named) here, never
    # be redefined away.
    if not events:
        checks.append(_not_evaluable(
            "deduplication_uniqueness", "flight events"))
    else:
        seen_keys = set()
        dup_keys = []
        for e in events:
            if e.get("movement_type") == "arrival":
                ref_ts = (e.get("scheduled_arr_time")
                          or e.get("actual_arr_time")
                          or e.get("scheduled_dep_time")
                          or e.get("actual_dep_time") or "")
            else:
                ref_ts = (e.get("scheduled_dep_time")
                          or e.get("actual_dep_time")
                          or e.get("scheduled_arr_time")
                          or e.get("actual_arr_time") or "")
            k = (e.get("airport_id"), e.get("movement_type"),
                 e.get("flight_number"), e.get("flight_date"),
                 str(ref_ts)[:13])
            if k in seen_keys:
                dup_keys.append(k)
            seen_keys.add(k)
        if dup_keys:
            checks.append(_check(
                "deduplication_uniqueness", "failed", len(dup_keys),
                f"FAILED: found {len(dup_keys)} duplicate keys among "
                f"{len(events)} events (airport, movement type, flight "
                f"number, date, hourly slot): "
                f"{_sample(' '.join(str(p) for p in k) for k in dup_keys)}. "
                f"These are genuine duplicate legs until deduplication "
                f"is repaired; they are not hidden by this audit.",
            ))
        else:
            checks.append(_check(
                "deduplication_uniqueness", "passed", 0.0,
                f"All {len(events)} normalized events are unique per "
                f"airport, movement type, flight number, date, and "
                f"hourly slot.",
            ))

    # 7. Timestamp ISO 8601 formatting
    examined_ts = 0
    invalid_ts = 0
    for e in events:
        for f in ("scheduled_dep_time", "actual_dep_time",
                  "scheduled_arr_time", "actual_arr_time",
                  "estimated_dep_time", "estimated_arr_time"):
            v = e.get(f)
            if v:
                examined_ts += 1
                try:
                    parsed = datetime.fromisoformat(
                        str(v).replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        # ISO-shaped but timezone-naive: calling it
                        # UTC-compliant would invent an offset.
                        invalid_ts += 1
                except ValueError:
                    invalid_ts += 1
    if examined_ts == 0:
        checks.append(_not_evaluable(
            "timestamp_iso8601_utc_compliance",
            "flight events with timestamps"))
    elif invalid_ts:
        checks.append(_check(
            "timestamp_iso8601_utc_compliance", "failed", invalid_ts,
            f"FAILED: {invalid_ts} of {examined_ts} examined timestamps "
            f"do not parse as timezone-aware ISO 8601 UTC.",
        ))
    else:
        checks.append(_check(
            "timestamp_iso8601_utc_compliance", "passed", 0.0,
            f"All {examined_ts} examined timestamps comply with the "
            f"ISO 8601 UTC standard. Invalid count: 0.",
        ))

    # 8. Multi-Airport Scope Isolation
    # Verify historical 2024 series is explicitly marked with scope
    # DAM_ALP_LTK and never labeled as Damascus only. No historical
    # records means the isolation claim cannot be evaluated.
    if not hist_records:
        checks.append(_not_evaluable(
            "multi_airport_scope_isolation", "historical 2024 records"))
    else:
        mislabelled_scopes = [h for h in hist_records
                              if h.get("scope") != "DAM_ALP_LTK"]
        if mislabelled_scopes:
            checks.append(_check(
                "multi_airport_scope_isolation", "failed",
                len(mislabelled_scopes),
                f"FAILED: {len(mislabelled_scopes)} of {len(hist_records)} "
                f"historical records are not marked scope DAM_ALP_LTK: "
                f"{_sample({h.get('scope') for h in mislabelled_scopes})}.",
            ))
        else:
            checks.append(_check(
                "multi_airport_scope_isolation", "passed", 0.0,
                f"Verified: all {len(hist_records)} historical 2024 "
                f"records are strictly marked with scope DAM_ALP_LTK and "
                f"never mislabeled as Damascus-only.",
            ))

    # 9. Damascus Layer B Separation
    # Examine the damascus_daily_movements table itself (not merely
    # the DAM subset of events): every row must belong to DAM, cover
    # exactly the dates that have DAM events, appear once per date,
    # and -- where arrival/departure counts are supplied, as the real
    # table and aggregator always supply them -- reconcile with the
    # DAM event counts per direction. A polluted or stale table fails.
    dam_events = [e for e in events if e.get("airport_id") == "DAM"]
    if not dam_daily_movements or not dam_events:
        missing = []
        if not dam_daily_movements:
            missing.append("damascus_daily_movements rows")
        if not dam_events:
            missing.append("DAM flight events")
        checks.append(_not_evaluable(
            "damascus_layer_b_separation", " or ".join(missing)))
    else:
        problems = []

        polluted = [d for d in dam_daily_movements
                    if d.get("airport_id") not in (None, "DAM")]
        if polluted:
            problems.append(
                f"{len(polluted)} rows belong to non-DAM airports: "
                + _sample("{} {}".format(d.get("airport_id"), d.get("flight_date")) for d in polluted))

        undated = [d for d in dam_daily_movements
                   if not d.get("flight_date")]
        if undated:
            problems.append(
                f"{len(undated)} rows are missing flight_date")

        table_dates = Counter(d.get("flight_date")
                              for d in dam_daily_movements
                              if d.get("flight_date"))
        duplicate_dates = [d for d, n in table_dates.items() if n > 1]
        if duplicate_dates:
            problems.append(
                f"duplicate table rows for dates: "
                f"{_sample(duplicate_dates)}")

        dam_event_dates = {e.get("flight_date") for e in dam_events
                           if e.get("flight_date")}
        table_only_dates = set(table_dates) - dam_event_dates
        if table_only_dates:
            problems.append(
                f"table dates with no DAM events (polluted or stale): "
                f"{_sample(table_only_dates)}")
        missing_dates = dam_event_dates - set(table_dates)
        if missing_dates:
            problems.append(
                f"DAM event dates missing from the table (stale table): "
                f"{_sample(missing_dates)}")

        # Count reconciliation per direction where counts are supplied.
        rows_with_counts = [d for d in dam_daily_movements
                            if "arrival_count" in d
                            or "departure_count" in d]
        counts_note = ""
        if rows_with_counts:
            # Daily arrival/departure counts are operating counts:
            # marketing listings are excluded by the aggregator, so
            # reconcile against operating DAM events only.
            arrivals_by_date = Counter(
                e.get("flight_date") for e in dam_events
                if e.get("movement_type") == "arrival"
                and e.get("record_nature") != "marketing_codeshare")
            departures_by_date = Counter(
                e.get("flight_date") for e in dam_events
                if e.get("movement_type") == "departure"
                and e.get("record_nature") != "marketing_codeshare")
            mismatches = []
            for d in dam_daily_movements:
                date = d.get("flight_date")
                if date not in dam_event_dates:
                    continue  # already reported as table-only above
                if ("arrival_count" not in d
                        or "departure_count" not in d
                        or d.get("arrival_count") is None
                        or d.get("departure_count") is None):
                    mismatches.append(
                        f"{date}: arrival/departure counts missing")
                elif (d["arrival_count"] != arrivals_by_date.get(date, 0)
                      or d["departure_count"]
                      != departures_by_date.get(date, 0)):
                    mismatches.append(
                        f"{date}: table arrivals/departures "
                        f"{d['arrival_count']}/{d['departure_count']} != "
                        f"DAM events {arrivals_by_date.get(date, 0)}/"
                        f"{departures_by_date.get(date, 0)}")
            if mismatches:
                problems.append(
                    "count mismatches against DAM events: "
                    + _sample(mismatches))
        else:
            counts_note = (" Arrival/departure counts were not supplied, "
                           "so only date-level separation was verified.")

        if problems:
            checks.append(_check(
                "damascus_layer_b_separation", "failed", len(problems),
                f"FAILED: damascus_daily_movements ({len(dam_daily_movements)} "
                f"rows) does not cleanly separate the Damascus layer from "
                f"{len(dam_events)} DAM events: "
                + "; ".join(problems) + ".",
            ))
        else:
            checks.append(_check(
                "damascus_layer_b_separation", "passed", 0.0,
                f"Verified: damascus_daily_movements contains "
                f"{len(dam_daily_movements)} DAM-only daily rows covering "
                f"exactly the {len(dam_event_dates)} dates with "
                f"{len(dam_events)} DAM events, without pollution."
                + counts_note,
            ))

    # 10. Codeshare integrity
    # Marketing listings must name a different operating leg; a
    # self-referential or operating-unknown listing cannot be
    # resolved and must stay visible. Absence of marketing rows in
    # a non-empty population is a genuine pass (examined, none bad);
    # an empty population is not evaluable.
    if not events:
        checks.append(_not_evaluable(
            "codeshare_integrity", "flight events"))
    else:
        def _norm_num(v):
            return str(v or "").replace(" ", "").upper()
        bad_codeshares = []
        marketing_rows = [e for e in events
                          if e.get("record_nature") == "marketing_codeshare"]
        for e in marketing_rows:
            op = _norm_num(e.get("operating_flight_number"))
            own = _norm_num(e.get("flight_number"))
            if not op or op == own:
                bad_codeshares.append(e.get("event_id") or own)
        if bad_codeshares:
            checks.append(_check(
                "codeshare_integrity", "failed", len(bad_codeshares),
                f"FAILED: {len(bad_codeshares)} of {len(marketing_rows)} "
                f"marketing codeshare records have a missing or "
                f"self-referential operating flight number: "
                f"{_sample(bad_codeshares)}. They cannot be resolved "
                f"to an operating leg and must not be counted as one.",
            ))
        else:
            checks.append(_check(
                "codeshare_integrity", "passed", 0.0,
                f"All {len(marketing_rows)} marketing codeshare "
                f"records name a distinct operating flight number; "
                f"none is self-referential or operating-unknown.",
            ))

    overall_passed = all(c["passed"] == 1 for c in checks)
    audit_report = {
        "audit_timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overall_status": "PASSED" if overall_passed else "FAILED",
        "total_checks": len(checks),
        "passed_checks": sum(c["passed"] for c in checks),
        # Genuine failures only; not_evaluable is reported
        # separately and must not be read as a failed check.
        "failed_checks": sum(1 for c in checks if c["status"] == "failed"),
        "not_evaluable_checks": sum(
            1 for c in checks if c["status"] == "not_evaluable"),
        "checks": checks,
    }

    if persist:
        with get_connection() as conn:
            cursor = conn.cursor()
            for c in checks:
                cursor.execute("""
                INSERT INTO data_quality_audit (check_name, passed, metric_value, details)
                VALUES (?, ?, ?, ?)
                """, (c["check_name"], c["passed"], c["metric_value"], c["details"]))
            conn.commit()

        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        with open(REPORTS_DIR / "quality_audit.json", "w", encoding="utf-8") as f:
            json.dump(audit_report, f, indent=2, ensure_ascii=False)

    return audit_report
