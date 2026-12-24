import sqlite3
import json
import csv
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from zoneinfo import ZoneInfo

from src.config import PROCESSED_DATA_DIR
from src.database import get_connection

SEM_GATEWAY_AIRPORTS = {"DAM", "ALP", "LTK"}
ALL_EVALUATED_AIRPORTS = ["DAM", "ALP", "LTK", "DEZ", "KAC"]

START_DATE = date(2024, 1, 1)
# Published-schedule horizon past the retrieval date. The original
# frozen matrix ran 2026-10-10 (retrieval) to 2026-10-31 (end);
# keeping the same 21-day horizon dynamically preserves that shape
# without freezing the classification of new data.
FUTURE_HORIZON_DAYS = 21


def retrieval_date(today: Optional[date] = None) -> date:
    """The date this matrix is built as of (Asia/Damascus operational
    date). Dynamic on purpose: the previous hard-coded 2026-10-10
    cutoff classified every later event -- including physically
    observed December movements -- as a future published schedule."""
    if today is not None:
        return today
    return datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Damascus")).date()


def coverage_end_date(today: Optional[date] = None) -> date:
    return retrieval_date(today) + timedelta(days=FUTURE_HORIZON_DAYS)


def generate_date_range(start: date, end: date) -> List[str]:
    curr = start
    dates = []
    while curr <= end:
        dates.append(curr.strftime("%Y-%m-%d"))
        curr += timedelta(days=1)
    return dates


def build_historical_coverage_matrix(
    today: Optional[date] = None,
    connection: Optional[sqlite3.Connection] = None,
    processed_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Constructs an evidence-backed historical coverage matrix from
    2024-01-01 to the current Asia/Damascus date plus a 21-day
    published-schedule horizon, for all Syrian aerodromes
    (DAM, ALP, LTK, DEZ, KAC). Rebuilt daily, so both the retrieval
    cutoff and the end date move with the run date.

    Strictly distinguishes the 5 required categories:
    - verified_coverage: physical movements recorded on/before the
      retrieval date (sources listed are the events' actual sources)
    - commercial_schedule_only: flight board published slot without
      a recorded physical movement
    - source_checked_no_records: retained category; only claimed
      with explicit per-day source-check evidence, which the current
      ingestion ledger does not provide, so it is not asserted here
    - unverified_data_gap: no data retrieved / no records preserved;
      never presented as confirmed zero operations
    - future_schedule: dates after the retrieval date with
      published timetable slots
    """
    retrieved_on = retrieval_date(today)
    end_date = coverage_end_date(retrieved_on)
    out_dir = processed_dir if processed_dir is not None else PROCESSED_DATA_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    all_dates = generate_date_range(START_DATE, end_date)

    own_connection = connection is None
    conn = get_connection() if own_connection else connection
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # 1. Observed canonical events grouped by
        # (airport_id, flight_date, record_nature), with the actual
        # sources behind them so sources_checked is derived from the
        # records, never a hard-coded claim.
        cur.execute("""
            SELECT airport_id, flight_date, record_nature, source, count(*) as cnt
            FROM flight_events
            GROUP BY airport_id, flight_date, record_nature, source
        """)
        events_by_date: Dict[Any, Dict[str, Any]] = {}
        for r in cur.fetchall():
            key = (r["airport_id"], r["flight_date"])
            bucket = events_by_date.setdefault(
                key, {"counts": {}, "sources": {}, "all_sources": set()})
            bucket["counts"][r["record_nature"]] = (
                bucket["counts"].get(r["record_nature"], 0) + r["cnt"])
            bucket["sources"].setdefault(r["record_nature"], set()).add(r["source"])
            bucket["all_sources"].add(r["source"])

        # 2. SEM historical records for 2024 (DAM_ALP_LTK scope)
        cur.execute("""
            SELECT flight_date, total_recorded_operations, coverage_status, status_note
            FROM historical_daily_movements_2024
            WHERE movement_type = 'departure'
        """)
        sem_by_date = {r["flight_date"]: dict(r) for r in cur.fetchall()}

        matrix_rows = []
        classification_counts = {
            "verified_coverage": 0,
            "commercial_schedule_only": 0,
            "source_checked_no_records": 0,
            "unverified_data_gap": 0,
            "future_schedule": 0
        }

        for aid in ALL_EVALUATED_AIRPORTS:
            for d_str in all_dates:
                d_obj = datetime.strptime(d_str, "%Y-%m-%d").date()
                bucket = events_by_date.get(
                    (aid, d_str),
                    {"counts": {}, "sources": {}, "all_sources": set()})
                ev_counts = bucket["counts"]
                phys_count = ev_counts.get("physical_movement", 0)
                codeshare_count = ev_counts.get("marketing_codeshare", 0)
                sched_count = (ev_counts.get("scheduled_service", 0)
                               + ev_counts.get("unverified_movement", 0))
                # Commercial operating records only: a marketing
                # listing alone is not schedule coverage.
                comm_count = sched_count
                all_sources = "; ".join(sorted(bucket["all_sources"]))
                phys_sources = "; ".join(
                    sorted(bucket["sources"].get("physical_movement", set())))

                classification = "unverified_data_gap"
                evidence = "No empirical public records preserved for this calendar date."
                sources_checked = ""
                notes = None

                if d_obj > retrieved_on:
                    # Future relative to this build: anything recorded
                    # is a published slot, never an observed movement.
                    if (phys_count + comm_count + codeshare_count) > 0:
                        classification = "future_schedule"
                        sources_checked = all_sources
                        evidence = (
                            f"{phys_count + comm_count} published timetable flight "
                            f"slots recorded for a date after the retrieval date "
                            f"{retrieved_on.isoformat()}.")
                        notes = "Timetable schedule published in advance of physical aircraft operation."
                    else:
                        classification = "unverified_data_gap"
                        evidence = (
                            f"Future date after the retrieval date "
                            f"{retrieved_on.isoformat()}; no published schedule "
                            "recorded for this aerodrome.")
                        notes = "Absence of a published slot is not confirmed zero operations."
                elif phys_count > 0:
                    # Physical movements on/before today are coverage,
                    # whenever they occurred -- the old frozen cutoff
                    # misclassified post-2026-10-10 observations as
                    # future schedules. Evidence names the records'
                    # actual sources and claims no telemetry type the
                    # source itself does not establish.
                    classification = "verified_coverage"
                    sources_checked = phys_sources
                    evidence = (
                        f"{phys_count} physical movements recorded "
                        f"(record_nature=physical_movement) from: {phys_sources}.")
                    notes = (f"{comm_count} accompanying scheduled/unverified "
                             f"records and {codeshare_count} marketing "
                             f"codeshare listings recorded.")
                elif comm_count > 0:
                    classification = "commercial_schedule_only"
                    sources_checked = all_sources
                    evidence = (
                        f"{comm_count} scheduled / unverified flight records "
                        f"from: {all_sources}; no physical movement recorded."
                        + (f" Plus {codeshare_count} marketing codeshare "
                           f"listings, not counted as schedule coverage."
                           if codeshare_count else ""))
                    notes = "Individual flight records preserved without a recorded physical movement."
                elif codeshare_count > 0:
                    classification = "unverified_data_gap"
                    sources_checked = all_sources
                    evidence = (
                        f"Only {codeshare_count} marketing codeshare "
                        f"listing(s) preserved from: {all_sources}; no "
                        f"operating record, so no schedule or movement "
                        f"coverage is claimed.")
                    notes = "A partner listing alone does not prove the operating leg was captured."
                elif d_str in sem_by_date:
                    # 2024 Syria Economic Monitor series
                    # (DAM_ALP_LTK gateways aggregate)
                    sem_info = sem_by_date[d_str]
                    sources_checked = "Syria Economic Monitor (World Bank / Data Partnership)"
                    if aid in SEM_GATEWAY_AIRPORTS:
                        if sem_info["coverage_status"] == "unverified_data_gap" or sem_info["total_recorded_operations"] == 0:
                            classification = "unverified_data_gap"
                            evidence = f"Provider feed outage documented in SEM historical series ({sem_info['status_note']})."
                            notes = "Missing date in external provider feed; preserved as data gap (never zero-filled)."
                        else:
                            classification = "unverified_data_gap"
                            evidence = f"SEM Syrian gateways aggregate ({sem_info['total_recorded_operations']} recorded daily ops across DAM_ALP_LTK)."
                            notes = "Preserved as multi-airport aggregate; individual aerodrome movement counts were not disaggregated."
                    else:
                        classification = "unverified_data_gap"
                        evidence = f"Airport {aid} not tracked in Syria Economic Monitor 2024 gateway series."
                        notes = "Regional aerodrome excluded from gateway monitor; historical archive unavailable."
                else:
                    # No records preserved for a past/current date.
                    # Without a per-day source-check ledger this is a
                    # gap, not "checked, no records" and not zero ops.
                    classification = "unverified_data_gap"
                    evidence = "No empirical public records preserved for this calendar date."
                    notes = "Absence of preserved records is not confirmed zero operations."

                classification_counts[classification] += 1
                matrix_rows.append({
                    "airport_id": aid,
                    "flight_date": d_str,
                    "coverage_classification": classification,
                    "verified_movements_count": phys_count if d_obj <= retrieved_on else 0,
                    "commercial_records_count": comm_count,
                    "marketing_codeshare_count": codeshare_count,
                    "sources_checked": sources_checked,
                    "evidence_basis": evidence,
                    "notes": notes or ""
                })

        # Persist to SQLite
        cur.execute("DELETE FROM historical_coverage_matrix;")
        for m in matrix_rows:
            cur.execute("""
            INSERT INTO historical_coverage_matrix (
                airport_id, flight_date, coverage_classification, verified_movements_count,
                commercial_records_count, sources_checked, evidence_basis, notes
            ) VALUES (
                :airport_id, :flight_date, :coverage_classification, :verified_movements_count,
                :commercial_records_count, :sources_checked, :evidence_basis, :notes
            )
            """, m)
        conn.commit()
    finally:
        if own_connection:
            conn.close()

    # Export to CSV & JSON using standard library
    csv_path = out_dir / "historical_coverage_matrix_2024_2026.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        fieldnames = [
            "airport_id", "flight_date", "coverage_classification",
            "verified_movements_count", "commercial_records_count",
            "marketing_codeshare_count",
            "sources_checked", "evidence_basis", "notes"
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(matrix_rows)

    json_path = out_dir / "historical_coverage_matrix_2024_2026.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(matrix_rows, f, indent=2, ensure_ascii=False)

    summary = {
        "start_date": str(START_DATE),
        "retrieval_date": str(retrieved_on),
        "end_date": str(end_date),
        "total_days_evaluated": len(all_dates),
        "total_matrix_cells": len(matrix_rows),
        "airports_evaluated": ALL_EVALUATED_AIRPORTS,
        "classification_breakdown": classification_counts,
        "csv_path": str(csv_path),
        "json_path": str(json_path),
    }
    return summary

if __name__ == "__main__":
    res = build_historical_coverage_matrix()
    print("Historical coverage matrix generated:")
    print(f"Retrieval date: {res['retrieval_date']}, end date: {res['end_date']}")
    print(f"Total cells: {res['total_matrix_cells']}")
    for k, v in res["classification_breakdown"].items():
        print(f"  {k}: {v}")
