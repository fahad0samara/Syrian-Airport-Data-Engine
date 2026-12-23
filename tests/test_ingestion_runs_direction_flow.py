"""ingestion_runs direction/flow semantics.

Regression: FR24 arrivals/departures rows were indistinguishable
(no direction column) and records_fetched held the cumulative
rolling-file stock, so SUM(records_fetched) re-counted the whole
stock on every run and an empty fetch over a non-empty file still
looked like SUCCESS. Now: direction per row, records_fetched ==
records_fetched_this_run == this-run flow, stock in
records_total_after_merge, status derived from the flow.
"""
import json
import sqlite3

import pytest

import src.adapters.base as base_module
import src.adapters.flightradar24 as fr24_module
import src.database as database_module
from src.adapters.base import BaseSourceAdapter
from src.adapters.flightradar24 import Flightradar24Adapter
from src.database import ensure_column_migrations

LEGACY_SCHEMA = """
CREATE TABLE ingestion_runs (
    run_id TEXT PRIMARY KEY,
    run_timestamp TIMESTAMP NOT NULL,
    source_id TEXT NOT NULL,
    airport_id TEXT,
    status TEXT NOT NULL,
    records_fetched INTEGER DEFAULT 0,
    payload_hash TEXT,
    http_status INTEGER,
    error_message TEXT,
    duration_seconds REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE source_registry (
    source_id TEXT PRIMARY KEY,
    last_successful_retrieval TIMESTAMP,
    freshness_indicator TEXT DEFAULT 'fresh',
    last_checked_at TIMESTAMP
);
"""


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Legacy (pre-migration) DB + isolated raw dir."""
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(LEGACY_SCHEMA)
    conn.execute(
        "INSERT INTO ingestion_runs (run_id, run_timestamp, source_id,"
        " airport_id, status, records_fetched, http_status)"
        " VALUES ('legacy1', '2026-12-23T08:19:00+00:00', 'flightradar24',"
        " 'DAM', 'SUCCESS', 215, 200)")
    for source_id in ("flightradar24", "test_source"):
        conn.execute(
            "INSERT INTO source_registry (source_id,"
            " last_successful_retrieval, freshness_indicator)"
            " VALUES (?, '2000-01-01T00:00:00+00:00', 'stale')",
            (source_id,))
    conn.commit()
    conn.close()

    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    monkeypatch.setattr(database_module, "DB_PATH", db_path)
    monkeypatch.setattr(base_module, "RAW_DATA_DIR", raw_dir)
    monkeypatch.setattr(fr24_module, "RAW_DATA_DIR", raw_dir)
    return db_path, raw_dir


def rows(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    out = [dict(r) for r in conn.execute(
        "SELECT * FROM ingestion_runs ORDER BY rowid")]
    conn.close()
    return out


def registry(db_path, source_id):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute(
        "SELECT * FROM source_registry WHERE source_id = ?",
        (source_id,)).fetchone())
    conn.close()
    return row


def make_adapter():
    return BaseSourceAdapter(
        source_id="test_source", provider_name="Test", source_type="test",
        licensing="test", supported_airports=["DAM"])


def fr24_item(fid):
    return {"flight": {
        "identification": {"id": fid, "number": {"default": f"XX{fid}"}},
        "time": {"scheduled": {"arrival": "2026-12-23T10:00:00",
                               "departure": "2026-12-23T09:00:00"}},
    }}


def fr24_page(arrivals, departures):
    return (200, json.dumps({"result": {"response": {"airport": {
        "pluginData": {"schedule": {
            "arrivals": {"data": arrivals},
            "departures": {"data": departures},
        }}}}}}).encode(), None)


def seed_rolling(raw_dir, direction, count, prefix):
    (raw_dir / f"flightradar24_dam_{direction}_raw.json").write_text(
        json.dumps([fr24_item(f"{prefix}{i}") for i in range(count)]))


# --- migration -------------------------------------------------------

def test_migration_idempotent_and_legacy_row_untouched(env):
    db_path, _ = env
    conn = sqlite3.connect(db_path)
    added = ensure_column_migrations(conn)
    assert "ingestion_runs.direction" in added
    assert "ingestion_runs.records_fetched_this_run" in added
    assert "ingestion_runs.records_total_after_merge" in added
    assert ensure_column_migrations(conn) == []
    conn.close()

    legacy = rows(db_path)[0]
    # Legacy stock value is preserved, never reinterpreted as flow.
    assert legacy["records_fetched"] == 215
    assert legacy["direction"] is None
    assert legacy["records_fetched_this_run"] is None
    assert legacy["records_total_after_merge"] is None


def test_fresh_init_db_has_direction_flow_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(database_module, "DB_PATH", tmp_path / "fresh.db")
    database_module.init_db()
    conn = sqlite3.connect(tmp_path / "fresh.db")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(ingestion_runs)")]
    conn.close()
    assert {"direction", "records_fetched_this_run",
            "records_total_after_merge"} <= set(cols)


# --- save_raw_payload flow vs stock ----------------------------------

def test_rolling_payload_records_flow_not_stock(env):
    db_path, _ = env
    make_adapter().save_raw_payload(
        filename="rolling.json", data=[{"n": i} for i in range(10)],
        airport_id="DAM", direction="arrivals",
        records_fetched_this_run=3)
    row = rows(db_path)[-1]
    assert row["direction"] == "arrivals"
    assert row["status"] == "SUCCESS"
    assert row["records_fetched"] == 3
    assert row["records_fetched_this_run"] == 3
    assert row["records_total_after_merge"] == 10
    assert registry(db_path, "test_source")["freshness_indicator"] == "fresh"


def test_empty_flow_over_nonempty_stock_is_empty_and_stale(env):
    db_path, _ = env
    make_adapter().save_raw_payload(
        filename="rolling.json", data=[{"n": i} for i in range(10)],
        airport_id="DAM", direction="departures",
        records_fetched_this_run=0)
    row = rows(db_path)[-1]
    assert row["status"] == "EMPTY"
    assert row["records_fetched"] == 0
    assert row["records_total_after_merge"] == 10
    reg = registry(db_path, "test_source")
    assert reg["last_successful_retrieval"] == "2000-01-01T00:00:00+00:00"
    assert reg["freshness_indicator"] == "stale"


def test_non_rolling_payload_defaults_flow_to_payload_size(env):
    db_path, _ = env
    make_adapter().save_raw_payload(
        filename="board.json", data={"flights": [{"a": 1}, {"a": 2}]},
        airport_id="DAM", direction="combined")
    row = rows(db_path)[-1]
    assert (row["direction"], row["status"]) == ("combined", "SUCCESS")
    assert row["records_fetched"] == row["records_fetched_this_run"] == 2
    assert row["records_total_after_merge"] == 2


def test_invalid_direction_and_negative_flow_rejected(env):
    adapter = make_adapter()
    with pytest.raises(ValueError):
        adapter.save_raw_payload(filename="x.json", data=[1],
                                 direction="sideways")
    with pytest.raises(ValueError):
        adapter.save_raw_payload(filename="x.json", data=[1],
                                 records_fetched_this_run=-1)
    with pytest.raises(ValueError):
        adapter.record_failure("DAM", "boom", direction="up")


def test_record_failure_carries_direction(env):
    db_path, _ = env
    make_adapter().record_failure("DAM", "HTTP 429", 429, 1.0,
                                  direction="departures")
    row = rows(db_path)[-1]
    assert (row["direction"], row["status"]) == ("departures", "FAILED")
    assert row["records_fetched"] == row["records_fetched_this_run"] == 0
    assert row["records_total_after_merge"] is None


# --- FR24 end to end ---------------------------------------------------

def test_fr24_pair_is_direction_split_flow(env, monkeypatch):
    db_path, raw_dir = env
    seed_rolling(raw_dir, "arrivals", 5, "old_arr")
    seed_rolling(raw_dir, "departures", 4, "old_dep")
    adapter = Flightradar24Adapter()
    pages = {
        -1: fr24_page([fr24_item("a1"), fr24_item("boundary")],
                       [fr24_item("d1")]),
        1: fr24_page([fr24_item("boundary"), fr24_item("a2")], []),
    }
    monkeypatch.setattr(
        adapter, "fetch_with_retry",
        lambda url, headers=None, timeout=15, max_retries=2:
            pages[-1] if "page=-1" in url else pages[1])

    res = adapter.fetch_airport_movements("DAM")

    # Boundary flight on both pages counted once.
    assert res["arrivals_fetched"] == 3
    assert res["departures_fetched"] == 1
    assert res["records_fetched"] == 4
    new = rows(db_path)[1:]
    assert [(r["direction"], r["status"], r["records_fetched"],
             r["records_total_after_merge"]) for r in new] == [
        ("arrivals", "SUCCESS", 3, 8),
        ("departures", "SUCCESS", 1, 5),
    ]
    # SUM over the new rows is the flow, not the 8+5 stock.
    assert sum(r["records_fetched"] for r in new) == 4


def test_fr24_empty_direction_is_empty_despite_stock(env, monkeypatch):
    db_path, raw_dir = env
    seed_rolling(raw_dir, "departures", 7, "old_dep")
    adapter = Flightradar24Adapter()
    monkeypatch.setattr(
        adapter, "fetch_with_retry",
        lambda url, headers=None, timeout=15, max_retries=2:
            fr24_page([fr24_item("a1")], []))

    res = adapter.fetch_airport_movements("DAM")

    assert res["status"] == "SUCCESS"
    assert res["records_fetched"] == 1
    new = rows(db_path)[1:]
    assert [(r["direction"], r["status"], r["records_fetched"],
             r["records_total_after_merge"]) for r in new] == [
        ("arrivals", "SUCCESS", 1, 1),
        ("departures", "EMPTY", 0, 7),
    ]


def test_fr24_both_empty_logs_empty_rows_without_touching_files(env, monkeypatch):
    db_path, raw_dir = env
    seed_rolling(raw_dir, "arrivals", 2, "old_arr")
    seed_rolling(raw_dir, "departures", 3, "old_dep")
    before = {p.name: p.read_bytes() for p in raw_dir.glob("*.json")}
    adapter = Flightradar24Adapter()
    monkeypatch.setattr(
        adapter, "fetch_with_retry",
        lambda url, headers=None, timeout=15, max_retries=2:
            fr24_page([], []))

    res = adapter.fetch_airport_movements("DAM")

    assert res["status"] == "EMPTY"
    new = rows(db_path)[1:]
    assert [(r["direction"], r["status"], r["records_fetched"],
             r["records_total_after_merge"]) for r in new] == [
        ("arrivals", "EMPTY", 0, 2),
        ("departures", "EMPTY", 0, 3),
    ]
    assert {p.name: p.read_bytes() for p in raw_dir.glob("*.json")} == before
    reg = registry(db_path, "flightradar24")
    assert reg["last_successful_retrieval"] == "2000-01-01T00:00:00+00:00"


def test_fr24_failure_and_parse_error_are_failed_combined(env, monkeypatch):
    db_path, _ = env
    adapter = Flightradar24Adapter()
    monkeypatch.setattr(
        adapter, "fetch_with_retry",
        lambda url, headers=None, timeout=15, max_retries=2:
            (500, None, "HTTP 500: Server Error"))
    res = adapter.fetch_airport_movements("DAM")
    assert res["status"] == "FAILED"

    monkeypatch.setattr(
        adapter, "fetch_with_retry",
        lambda url, headers=None, timeout=15, max_retries=2:
            (200, b"not json", None))
    res = adapter.fetch_airport_movements("DAM")
    assert res["status"] == "FAILED"  # never EMPTY on a parse error

    new = rows(db_path)[1:]
    assert [(r["direction"], r["status"], r["records_fetched"])
            for r in new] == [("combined", "FAILED", 0)] * 2
