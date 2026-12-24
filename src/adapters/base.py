import logging
import urllib.request
import urllib.error
import json
import time
import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from src.config import RAW_DATA_DIR, DB_PATH
from src.database import (
    ensure_column_migrations, ensure_source_registry_rows, get_connection,
)

logger = logging.getLogger(__name__)

# ingestion_runs.direction values. NULL is reserved for rows written
# before the direction migration (direction unknown); every new row
# states its direction explicitly, using "combined" for a single
# fetch that returns arrivals and departures together.
INGESTION_DIRECTIONS = ("arrivals", "departures", "combined")


def _validate_direction(direction: Optional[str]) -> None:
    if direction is not None and direction not in INGESTION_DIRECTIONS:
        raise ValueError(
            f"direction must be one of {INGESTION_DIRECTIONS} or None, "
            f"got {direction!r}"
        )


def classify_fetch_error(http_status: int = 0, error: Optional[str] = None) -> str:
    """Classify a fetch failure so logs/summaries say *why* a source failed.

    - endpoint_gone: HTTP 404 — the URL itself no longer exists (the
      official portals migrated to gaca.gov.sy in 2026 and
      /api/flights.php vanished); retrying or waiting will not help.
    - blocked: 401/403/418/429 — the source refused this client.
    - unreachable: DNS/connection/timeout — no HTTP response at all.
    - http_error: any other HTTP status.
    """
    if http_status == 404:
        return "endpoint_gone"
    if http_status in (401, 403, 418, 429):
        return "blocked"
    if http_status:
        return "http_error"
    return "unreachable"


class BaseSourceAdapter:
    """
    Abstract base adapter for Syrian aviation data feeds.
    Provides idempotent retrieval, transient error retries with exponential backoff,
    SHA-256 payload hashing, timestamped snapshot preservation, and automated audit logging.
    """
    def __init__(
        self,
        source_id: str,
        provider_name: str,
        source_type: str,
        licensing: str,
        supported_airports: List[str],
        data_nature: str = "scheduled_and_operational",
        default_url: Optional[str] = None
    ):
        self.source_id = source_id
        self.provider_name = provider_name
        self.source_type = source_type
        self.licensing = licensing
        self.supported_airports = supported_airports
        self.data_nature = data_nature
        self.default_url = default_url

    def fetch_with_retry(
        self,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 15,
        max_retries: int = 3,
        backoff_factor: float = 1.5
    ) -> Tuple[int, Optional[bytes], Optional[str]]:
        """
        Executes HTTP GET request with retries and exponential backoff.
        Returns: (http_status, response_bytes, error_message)
        """
        req_headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SyrianAirportDataEngine/2.1"}
        if headers:
            req_headers.update(headers)

        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                req = urllib.request.Request(url, headers=req_headers)
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status = resp.getcode()
                    content = resp.read()
                    return status, content, None
            except urllib.error.HTTPError as e:
                last_error = f"HTTP {e.code}: {e.reason}"
                # Do not retry when the endpoint is gone (404) or the
                # client is blocked / rate-limited (401/403/418/429):
                # retrying cannot help, only hammers the source and,
                # for quota-metered APIs, burns paid/free requests.
                if e.code in (401, 403, 404, 418, 429):
                    return e.code, None, last_error
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_error = str(e)

            if attempt < max_retries:
                sleep_sec = backoff_factor ** attempt
                time.sleep(sleep_sec)

        return 0, None, last_error

    def _record_run(
        self,
        *,
        airport_id: Optional[str],
        direction: Optional[str],
        status: str,
        records_fetched_this_run: int,
        records_total_after_merge: Optional[int],
        payload_hash: Optional[str],
        http_status: int,
        error_message: Optional[str],
        duration_seconds: float,
        iso_ts: str,
        ts_str: str,
    ) -> None:
        """Insert one ingestion_runs row and update source freshness.

        Semantics (the fix for the duplicate-looking FR24 pairs):
        - direction distinguishes the arrivals row from the departures
          row of one logical fetch ('combined' when not split).
        - records_fetched and records_fetched_this_run are the FLOW of
          this run only, so SUM(records_fetched) over new rows counts
          fetched records once. They are written together, always
          equal; the explicit column is NULL on pre-migration rows
          whose records_fetched may be cumulative stock.
        - records_total_after_merge is the STOCK: size of the payload
          persisted by this run (for rolling sources, the whole
          accumulated file after merging). NULL when no payload was
          persisted (failure).
        - SUCCESS is derived from the flow by the caller, never from
          stock, so an empty fetch over a non-empty rolling file is
          EMPTY and does not refresh freshness.
        """
        _validate_direction(direction)
        with get_connection() as conn:
            # The tracked baseline DB predates the direction/flow
            # columns; add them idempotently before inserting, or the
            # audit row is lost on any path that ingests before
            # init_db()/publish runs the migration.
            ensure_column_migrations(conn)
            # Seed GACA registry rows first, else the freshness UPDATE
            # below is a silent no-op for the live FR24 line.
            ensure_source_registry_rows(conn)
            cur = conn.cursor()
            run_id = f"run_{self.source_id}_{airport_id or 'ALL'}_{ts_str}_{uuid.uuid4().hex[:6]}"
            cur.execute("""
            INSERT INTO ingestion_runs (
                run_id, run_timestamp, source_id, airport_id, direction,
                status, records_fetched, records_fetched_this_run,
                records_total_after_merge, payload_hash, http_status,
                error_message, duration_seconds
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                run_id, iso_ts, self.source_id, airport_id, direction,
                status, records_fetched_this_run,
                records_fetched_this_run, records_total_after_merge,
                payload_hash, http_status, error_message, duration_seconds
            ))

            # Update source_registry freshness. Only a fetch that
            # actually returned records counts as a successful
            # retrieval: an EMPTY 200 (reachable but no flight data)
            # must not refresh freshness, or a dead board looks alive
            # forever.
            if status == "SUCCESS":
                cur.execute("""
                UPDATE source_registry
                SET last_successful_retrieval = ?,
                    freshness_indicator = 'fresh',
                    last_checked_at = CURRENT_TIMESTAMP
                WHERE source_id = ?
                """, (iso_ts, self.source_id))
            elif status == "EMPTY":
                cur.execute("""
                UPDATE source_registry
                SET last_checked_at = CURRENT_TIMESTAMP
                WHERE source_id = ?
                """, (self.source_id,))
            elif status == "FAILED":
                cur.execute("""
                UPDATE source_registry
                SET freshness_indicator = 'stale_error',
                    last_checked_at = CURRENT_TIMESTAMP
                WHERE source_id = ?
                """, (self.source_id,))

            conn.commit()

    def save_raw_payload(
        self,
        filename: str,
        data: Any,
        airport_id: Optional[str] = None,
        source_url: Optional[str] = None,
        http_status: int = 200,
        error_message: Optional[str] = None,
        duration_seconds: float = 0.0,
        direction: Optional[str] = None,
        records_fetched_this_run: Optional[int] = None
    ) -> Path:
        """
        Saves raw payload with timestamped snapshot, computes SHA-256 hash,
        and logs the ingestion run to the SQLite database.

        `data` is the payload persisted to disk; for rolling sources it
        is the merged cumulative stock, whose size is recorded as
        records_total_after_merge. Callers whose payload is such a
        merged stock MUST pass records_fetched_this_run (what this
        fetch actually returned) so records_fetched stays a per-run
        flow. When omitted, the payload itself is the fetch result
        (non-rolling sources) and flow == payload size.
        """
        _validate_direction(direction)
        if records_fetched_this_run is not None and records_fetched_this_run < 0:
            raise ValueError("records_fetched_this_run must be >= 0")

        RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
        snapshot_dir = RAW_DATA_DIR / "snapshots"
        snapshot_dir.mkdir(parents=True, exist_ok=True)

        now_utc = datetime.now(timezone.utc)
        ts_str = now_utc.strftime("%Y%m%d_%H%M%S")
        iso_ts = now_utc.isoformat()

        # Format payload as bytes and calculate hash
        payload_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        payload_hash = hashlib.sha256(payload_bytes).hexdigest()

        # 1. Primary raw file
        primary_path = RAW_DATA_DIR / filename
        with open(primary_path, "wb") as f:
            f.write(payload_bytes)

        # 2. Historical snapshot
        snapshot_path = snapshot_dir / f"{ts_str}_{filename}"
        with open(snapshot_path, "wb") as f:
            f.write(payload_bytes)

        # Stock: records in the persisted payload. Flow: records this
        # fetch returned. Status follows the flow, not the stock.
        if isinstance(data, list):
            stock_count = len(data)
        elif isinstance(data, dict):
            stock_count = len(data.get("flights") or data.get("data") or [])
        else:
            stock_count = 0
        flow_count = stock_count if records_fetched_this_run is None else records_fetched_this_run

        status = "SUCCESS" if flow_count > 0 else ("EMPTY" if http_status == 200 else "FAILED")

        # 3. Record in database (ingestion_runs)
        try:
            self._record_run(
                airport_id=airport_id,
                direction=direction,
                status=status,
                records_fetched_this_run=flow_count,
                records_total_after_merge=stock_count,
                payload_hash=payload_hash,
                http_status=http_status,
                error_message=error_message,
                duration_seconds=duration_seconds,
                iso_ts=iso_ts,
                ts_str=ts_str,
            )
        except Exception:
            # The payload file is saved, but the audit log failed: never
            # swallow that silently, or ingestion_runs quietly diverges
            # from what was actually fetched.
            logger.exception(
                "Failed to record ingestion run for source %s (airport %s)",
                self.source_id, airport_id,
            )

        return primary_path

    def record_empty(
        self,
        airport_id: Optional[str],
        direction: Optional[str] = None,
        http_status: int = 200,
        duration_seconds: float = 0.0,
        records_total_after_merge: Optional[int] = None,
        error_message: Optional[str] = None
    ):
        """Log a reachable-but-empty fetch (flow 0) without persisting
        a payload or refreshing freshness. records_total_after_merge
        may carry the untouched rolling stock for context.
        error_message carries the EMPTY reason/warning into
        ingestion_runs, where consumers read it; default None keeps
        existing callers unchanged."""
        _validate_direction(direction)
        now_utc = datetime.now(timezone.utc)
        try:
            self._record_run(
                airport_id=airport_id,
                direction=direction,
                status="EMPTY",
                records_fetched_this_run=0,
                records_total_after_merge=records_total_after_merge,
                payload_hash=None,
                http_status=http_status,
                error_message=error_message,
                duration_seconds=duration_seconds,
                iso_ts=now_utc.isoformat(),
                ts_str=now_utc.strftime("%Y%m%d_%H%M%S"),
            )
        except Exception:
            logger.exception(
                "Failed to record empty ingestion run for source %s (airport %s)",
                self.source_id, airport_id,
            )

    def record_failure(
        self,
        airport_id: Optional[str],
        error_message: str,
        http_status: int = 0,
        duration_seconds: float = 0.0,
        direction: Optional[str] = None
    ):
        """
        Logs a failed ingestion run without deleting or corrupting existing data.
        """
        _validate_direction(direction)
        now_utc = datetime.now(timezone.utc)
        try:
            self._record_run(
                airport_id=airport_id,
                direction=direction,
                status="FAILED",
                records_fetched_this_run=0,
                records_total_after_merge=None,
                payload_hash=None,
                http_status=http_status,
                error_message=error_message,
                duration_seconds=duration_seconds,
                iso_ts=now_utc.isoformat(),
                ts_str=now_utc.strftime("%Y%m%d_%H%M%S"),
            )
        except Exception:
            logger.exception(
                "Failed to record ingestion failure for source %s (airport %s): %s",
                self.source_id, airport_id, error_message,
            )
