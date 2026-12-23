"""Tests for the medium-priority improvements PR.

Covers: CSV cache behaviour, /health endpoint, timestamp helper extraction
(backward-compatible re-export), and SQLite connection pragmas.
"""
import os
import time

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api import app, normalize_timestamp_to_utc as normalize_from_api
from src.time_utils import normalize_timestamp_to_utc
from src.air_traffic_api import load_primary_flight_events, REQUIRED_COLUMNS
from src.database import get_connection

client = TestClient(app)


def test_health_endpoint():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_timestamp_helper_extraction_is_backward_compatible():
    assert normalize_from_api is normalize_timestamp_to_utc
    assert normalize_timestamp_to_utc("1791638817") == "2026-10-10T13:26:57Z"
    assert normalize_timestamp_to_utc(None) is None
    # Naive timestamps are never inferred
    assert normalize_timestamp_to_utc("2026-10-10T13:26:57") is None


def _write_csv(path, rows):
    df = pd.DataFrame(rows, columns=REQUIRED_COLUMNS)
    df.to_csv(path, index=False)


def _row(event_id):
    return {
        "event_id": event_id,
        "airport_id": "DAM",
        "source": "test",
        "movement_type": "arrival",
        "record_nature": "scheduled_service",
        "flight_status": "scheduled",
        "flight_date": "2026-10-01",
        "airline_name": "Test Air",
        "connected_airport_iata": "BEY",
        "flight_number": "XX100",
        "aircraft_model": "A320",
        "observed_or_derived": "scheduled",
    }


def test_csv_cache_returns_copy_and_refreshes_on_change(tmp_path):
    csv_path = tmp_path / "events.csv"
    _write_csv(csv_path, [_row("e1")])

    df1 = load_primary_flight_events(csv_path)
    assert len(df1) == 1

    # Mutating the returned frame must not poison the cache
    df1.loc[0, "airport_id"] = "XXX"
    df2 = load_primary_flight_events(csv_path)
    assert df2.loc[0, "airport_id"] == "DAM"

    # Changing the file (size + mtime) must invalidate the cache
    _write_csv(csv_path, [_row("e1"), _row("e2")])
    future = time.time() + 2
    os.utime(csv_path, (future, future))
    df3 = load_primary_flight_events(csv_path)
    assert len(df3) == 2


def test_missing_csv_error_does_not_leak_path(tmp_path):
    missing = tmp_path / "nope.csv"
    with pytest.raises(Exception) as exc_info:
        load_primary_flight_events(missing)
    assert "is missing" in str(exc_info.value.detail)
    assert str(tmp_path) not in str(exc_info.value.detail)


def test_sqlite_connection_pragmas():
    with get_connection() as conn:
        assert conn.execute("PRAGMA foreign_keys;").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout;").fetchone()[0] == 5000
