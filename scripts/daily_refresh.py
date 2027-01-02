import json
import os
import sys
import logging
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from scripts.fetch_all_syrian_airports import fetch_all
from src.ingestion import run_ingestion_pipeline
from src.normalizer import load_and_normalize_all_events
from src.aggregator import (
    aggregate_damascus_daily_movements,
    aggregate_daily_airport_movements,
    load_historical_sem_series,
    persist_all_to_database_and_exports,
)
from src.quality_checker import run_quality_audit
from src.historical_coverage import build_historical_coverage_matrix
from src.coverage import build_coverage_reports

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

def run_daily_refresh():
    logging.info("Starting Daily Flight Data Refresh for All Syrian Airports & Damascus Deep-Dive...")

    # 1. Fetch live and rolling flight updates using multi-source adapters
    logging.info("Step 1: Running multi-source ingestion pipeline with retry, hashing, and snapshot preservation...")
    # Each fetch stage is counted separately: a failure in one must not
    # stop the other, nor the publish steps below, which still process
    # whatever the successful sources delivered. The failure count is
    # reported at the end so the exit code reflects partial failure.
    sources_failed = 0
    sources_succeeded = 0
    sources_empty = 0
    try:
        ingest_summary = run_ingestion_pipeline()
        failed = ingest_summary.get('sources_failed', 0)
        sources_failed += failed
        sources_succeeded += ingest_summary.get('sources_succeeded', 0)
        sources_empty += ingest_summary.get('sources_empty', 0)
        logging.info(f"Ingestion pipeline: {ingest_summary['sources_succeeded']} succeeded, {ingest_summary.get('sources_empty', 0)} empty, {failed} failed, {ingest_summary.get('sources_skipped', 0)} skipped, {ingest_summary['total_records_fetched']} records fetched.")
        for run in ingest_summary.get('runs', []):
            if run.get('status') == 'FAILED':
                logging.error(f"Ingestion source failed: {run.get('adapter')} [{run.get('error_category', 'error')}]: {run.get('error')}")
    except Exception:
        sources_failed += 1
        logging.exception("Ingestion pipeline raised; continuing with fetch_all and existing data.")

    try:
        fetch_summary = fetch_all() or {}
        failed = fetch_summary.get('sources_failed', 0)
        sources_failed += failed
        sources_succeeded += fetch_summary.get('sources_succeeded', 0)
        sources_empty += fetch_summary.get('sources_empty', 0)
        logging.info(f"fetch_all: {fetch_summary.get('sources_succeeded', 0)} succeeded, {fetch_summary.get('sources_empty', 0)} empty, {failed} failed, {fetch_summary.get('sources_skipped', 0)} skipped.")
        for failure in fetch_summary.get('failures', []):
            logging.error(f"fetch_all source failed: {failure['source']} [{failure.get('error_category', 'error')}]: {failure['error']}")
    except Exception:
        sources_failed += 1
        logging.exception("fetch_all raised; continuing with existing data.")

    # FlyItalyADSB Damascus witness: at most one unauthenticated
    # nightly-file call per day (skipped once today's file is
    # archived), archived daily under data/processed/flyitaly_*.json
    # so the accumulating state snapshot carries the series.  It is a
    # partial observed sample in its own CC BY-SA file, never merged
    # into the flight-event categories above.  A failure does not
    # block publishing the main capture, but it is logged and written
    # to the status file, and the panel keeps showing the previous
    # file's generated date -- staleness stays visible, never silent.
    flyitaly_witness = "failed"
    try:
        from scripts.flyitaly_witness import refresh as _flyitaly_refresh
        flyitaly_witness = _flyitaly_refresh(root_dir / "data" / "processed")
        logging.info(f"FlyItalyADSB Damascus witness: {flyitaly_witness}.")
    except Exception:
        logging.exception("FlyItalyADSB witness refresh failed; "
                          "previous dated witness file stays published.")

    try:
        # 2. Normalize and deduplicate
        logging.info("Step 2: Normalizing and deduplicating flight events across all airports...")
        events, audit_log, audit_summary = load_and_normalize_all_events()
        logging.info(f"Processed {len(events)} events (merged {audit_summary['merged_verified_count']}, flagged {audit_summary['flagged_ambiguous_count']}, split legs {audit_summary['split_distinct_leg_count']}).")

        # 3. Aggregate daily movements per airport
        logging.info("Step 3: Updating daily movement aggregates per airport...")
        all_daily_movements = aggregate_daily_airport_movements(events)
        dam_daily_movements = aggregate_damascus_daily_movements(events)

        # 4. Load historical baseline
        logging.info("Step 4: Reconciling with historical gateway baseline (DAM_ALP_LTK)...")
        hist_records = load_historical_sem_series()

        # 5. Persist to DB and refresh exports
        logging.info("Step 5: Updating database tables and exporting CSV/JSON...")
        summary = persist_all_to_database_and_exports(
            events=events,
            dam_daily_movements=dam_daily_movements,
            all_daily_movements=all_daily_movements,
            hist_records=hist_records,
            audit_log=audit_log
        )
        logging.info(f"Updated: {summary['total_canonical_events']} stored records "
                     f"({summary.get('operating_events_excluding_marketing_codeshares')} operating, "
                     f"{summary.get('marketing_codeshare_records')} marketing codeshare listings) across airports.")

        # 6. Quality audit over the PERSISTED population. Auditing
        # only the incoming canonical events (pre-reconcile) scored
        # a subset while the site displays the accumulated state,
        # so real failures in retained records stayed invisible.
        logging.info("Step 6: Running quality assurance checks...")
        from src.database import get_connection
        with get_connection() as conn:
            db_events = [dict(r) for r in conn.execute(
                "SELECT * FROM flight_events")]
            db_dam_daily = [dict(r) for r in conn.execute(
                "SELECT * FROM damascus_daily_movements")]
            db_all_daily = [dict(r) for r in conn.execute(
                "SELECT * FROM daily_airport_movements")]
            db_hist = [dict(r) for r in conn.execute(
                "SELECT * FROM historical_daily_movements_2024")]
        quality = run_quality_audit(
            events=db_events,
            dam_daily_movements=db_dam_daily,
            hist_records=db_hist,
            all_daily_movements=db_all_daily,
            persist=True
        )
        logging.info(f"Quality Audit: {quality['overall_status']} ({quality['passed_checks']}/{quality['total_checks']} checks passed).")

        # 7. Historical Coverage Matrix
        logging.info("Step 7: Building evidence-backed 2024-2026 historical coverage matrix...")
        matrix_summary = build_historical_coverage_matrix()
        logging.info(f"Coverage matrix updated ({matrix_summary['total_matrix_cells']} cells).")

        # 8. Coverage reports
        logging.info("Step 8: Regenerating comprehensive coverage reports...")
        build_coverage_reports()

    except Exception:
        logging.exception("Daily refresh publish steps failed.")
        _write_status(publish_completed=False, sources_failed=sources_failed,
                      sources_succeeded=sources_succeeded, sources_empty=sources_empty,
                      flyitaly_witness=flyitaly_witness)
        return False

    # Publish completed: the operational state is consistent even if a
    # source failed, so the data-branch snapshot may proceed.  The exit
    # code still reports the partial failure for alerting.
    _write_status(publish_completed=True, sources_failed=sources_failed,
                  sources_succeeded=sources_succeeded, sources_empty=sources_empty,
                      flyitaly_witness=flyitaly_witness)
    if sources_succeeded == 0:
        # Publishing still proceeds (state/backfill consistency), but
        # nothing was captured: the manifest's
        # last_successful_capture_at does not advance, so the site
        # banner keeps ageing instead of reading fresh.
        logging.error("No live source succeeded this run; publishing "
                      "existing data only, freshness does not advance.")

    # A partial failure still publishes the successful sources' data,
    # but the run as a whole failed: report it so schedulers and
    # alerting can react instead of seeing a silent success.
    if sources_failed:
        logging.error(f"Daily refresh completed with {sources_failed} failed source(s).")
        return False

    logging.info("Daily refresh completed successfully.")
    return True


def _write_status(*, publish_completed: bool, sources_failed: int,
                  sources_succeeded: int = 0, sources_empty: int = 0,
                  flyitaly_witness: str = "not_run") -> None:
    """Machine-readable outcome for the workflow's state-snapshot step.

    Path from DAILY_REFRESH_STATUS_FILE; unset (local runs) is a no-op.
    Never let a status-write failure mask the refresh result."""
    status_file = os.environ.get("DAILY_REFRESH_STATUS_FILE")
    if not status_file:
        return
    try:
        Path(status_file).write_text(
            json.dumps(
                {
                    "publish_completed": publish_completed,
                    "sources_failed": sources_failed,
                    "sources_succeeded": sources_succeeded,
                    "sources_empty": sources_empty,
                    "flyitaly_witness": flyitaly_witness,
                }
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        logging.exception("Could not write daily refresh status file.")

if __name__ == '__main__':
    sys.exit(0 if run_daily_refresh() else 1)
