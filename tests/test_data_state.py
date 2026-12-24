"""Tests for scripts/data_state.py (data-branch accumulation).

No network, no real data/: everything runs in tmp dirs with a tiny
synthetic SQLite DB shaped like the operational one.
"""

import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "data_state", ROOT / "scripts" / "data_state.py"
)
data_state = importlib.util.module_from_spec(_spec)
sys.modules["data_state"] = data_state
_spec.loader.exec_module(data_state)

T0 = datetime(2026, 12, 23, 3, 17, tzinfo=timezone.utc)


def make_work_tree(base: Path, events: int = 3, evidence: int = 0,
                   runs: int = 0) -> Path:
    (base / "data" / "processed").mkdir(parents=True)
    (base / "data" / "raw" / "snapshots").mkdir(parents=True)
    conn = sqlite3.connect(base / "data" / "damascus_airport.db")
    conn.execute("CREATE TABLE flight_events (id INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE event_evidence (id INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE ingestion_runs (id INTEGER PRIMARY KEY)")
    conn.executemany("INSERT INTO flight_events VALUES (?)", [(i,) for i in range(events)])
    conn.executemany("INSERT INTO event_evidence VALUES (?)", [(i,) for i in range(evidence)])
    conn.executemany("INSERT INTO ingestion_runs VALUES (?)", [(i,) for i in range(runs)])
    conn.commit()
    conn.close()
    (base / "data" / "processed" / "events.csv").write_text("id\n1\n", encoding="utf-8")
    (base / "data" / "raw" / "flightradar24_dam_arrivals_raw.json").write_text(
        "[]", encoding="utf-8"
    )
    (base / "data" / "raw" / "snapshots" / "snap1.json").write_text(
        "{}", encoding="utf-8"
    )
    return base


def test_first_run_seeds_from_baseline(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    assert data_state.restore(state, work) == "seeded"
    # Seeding changes nothing in the work tree.
    assert (work / "data" / "processed" / "events.csv").read_text() == "id\n1\n"


def test_snapshot_then_restore_roundtrip(tmp_path):
    work = make_work_tree(tmp_path / "work", events=5)
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(
        state, work, run_id="42", code_sha="abc123", generated_at=T0
    )
    assert manifest["run_date"] == "2026-12-23"
    assert manifest["record_counts"]["flight_events"] == 5
    paths = {f["path"] for f in manifest["files"]}
    assert "data/damascus_airport.db" in paths
    assert "data/raw/snapshots/snap1.json" not in paths  # snapshots stay in artifacts
    on_disk = json.loads((state / "state" / "manifest.json").read_text())
    assert on_disk["run_id"] == "42"

    # Fresh work tree (next day's runner, baseline only) gets the state.
    work2 = make_work_tree(tmp_path / "work2", events=1)
    assert data_state.restore(state, work2) == "restored"
    conn = sqlite3.connect(work2 / "data" / "damascus_airport.db")
    assert conn.execute("SELECT COUNT(*) FROM flight_events").fetchone()[0] == 5
    conn.close()


def test_restore_refuses_corrupt_state_file(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(state, work, run_id="1", code_sha="x", generated_at=T0)
    victim = state / "state" / "data" / "processed" / "events.csv"
    victim.write_text("tampered", encoding="utf-8")
    with pytest.raises(data_state.StateError, match="hash mismatch"):
        data_state.restore(state, make_work_tree(tmp_path / "work2"))


def test_snapshot_refuses_corrupt_work_db(tmp_path):
    work = make_work_tree(tmp_path / "work")
    (work / "data" / "damascus_airport.db").write_bytes(b"not sqlite at all")
    state = tmp_path / "state"
    state.mkdir()
    with pytest.raises(data_state.StateError, match="integrity_check"):
        data_state.snapshot(state, work, run_id="1", code_sha="x", generated_at=T0)


def test_snapshot_refuses_to_overwrite_newer_state(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(state, work, run_id="2", code_sha="x", generated_at=T0)
    with pytest.raises(data_state.StateError, match="newer"):
        data_state.snapshot(
            state,
            work,
            run_id="1",
            code_sha="x",
            generated_at=T0 - timedelta(days=1),
        )


def test_snapshot_refuses_event_count_shrink(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(
        state, make_work_tree(tmp_path / "work", events=10),
        run_id="1", code_sha="x", generated_at=T0,
    )
    smaller = make_work_tree(tmp_path / "work2", events=4)
    with pytest.raises(data_state.StateError, match="shrink"):
        data_state.snapshot(
            state, smaller, run_id="2", code_sha="x",
            generated_at=T0 + timedelta(days=1),
        )
    # Explicit override works.
    manifest = data_state.snapshot(
        state, smaller, run_id="2", code_sha="x",
        generated_at=T0 + timedelta(days=1), allow_shrink=True,
    )
    assert manifest["record_counts"]["flight_events"] == 4


def test_snapshot_refuses_corrupt_existing_state(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(state, work, run_id="1", code_sha="x", generated_at=T0)
    (state / "state" / "data" / "damascus_airport.db").write_bytes(b"junk")
    with pytest.raises(data_state.StateError):
        data_state.snapshot(
            state, work, run_id="2", code_sha="x",
            generated_at=T0 + timedelta(days=1),
        )


def test_cli_restore_snapshot_verify(tmp_path, capsys):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    assert data_state.main(
        ["restore", "--state-dir", str(state), "--work-dir", str(work)]
    ) == 0
    assert data_state.main(
        [
            "snapshot", "--state-dir", str(state), "--work-dir", str(work),
            "--run-id", "7", "--code-sha", "deadbeef",
        ]
    ) == 0
    assert data_state.main(
        ["verify", "--state-dir", str(state), "--work-dir", str(work)]
    ) == 0
    assert "verify: ok" in capsys.readouterr().out


def test_verify_refuses_unlisted_file_in_state(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    manifest = data_state.snapshot(state, work, run_id="1", code_sha="x", generated_at=T0)
    (state / "state" / "secret.env").write_text("oops", encoding="utf-8")
    with pytest.raises(data_state.StateError, match="allowlist"):
        data_state.verify_state(state, manifest)


def test_same_day_identical_snapshot_is_noop(tmp_path):
    work = make_work_tree(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    first = data_state.snapshot(state, work, run_id="1", code_sha="x", generated_at=T0)
    again = data_state.snapshot(
        state, work, run_id="2", code_sha="x",
        generated_at=T0 + timedelta(hours=2),
    )
    assert again.get("noop") is True
    assert again["run_id"] == first["run_id"]


# --- shrink guard: every critical table, NULL refuses -----------------

def test_snapshot_refuses_evidence_and_runs_shrink(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(
        state, make_work_tree(tmp_path / "work", events=5, evidence=10, runs=7),
        run_id="1", code_sha="x", generated_at=T0,
    )
    # flight_events grows but evidence shrinks: still refused.
    with pytest.raises(data_state.StateError, match="event_evidence would shrink"):
        data_state.snapshot(
            state, make_work_tree(tmp_path / "work2", events=6, evidence=4, runs=8),
            run_id="2", code_sha="x", generated_at=T0 + timedelta(days=1),
        )
    with pytest.raises(data_state.StateError, match="ingestion_runs would shrink"):
        data_state.snapshot(
            state, make_work_tree(tmp_path / "work3", events=6, evidence=11, runs=2),
            run_id="2", code_sha="x", generated_at=T0 + timedelta(days=1),
        )
    # Explicit override still works.
    manifest = data_state.snapshot(
        state, make_work_tree(tmp_path / "work4", events=6, evidence=4, runs=2),
        run_id="2", code_sha="x", generated_at=T0 + timedelta(days=1),
        allow_shrink=True,
    )
    assert manifest["record_counts"]["event_evidence"] == 4


def test_snapshot_refuses_null_or_missing_previous_counts(tmp_path):
    mutations = [
        lambda m: m["record_counts"].update(event_evidence=None),
        lambda m: m["record_counts"].pop("ingestion_runs"),
        lambda m: m.pop("record_counts"),
    ]
    for idx, mutate in enumerate(mutations):
        state = tmp_path / f"state-{idx}"
        state.mkdir()
        data_state.snapshot(
            state, make_work_tree(tmp_path / f"work-{idx}", evidence=3, runs=2),
            run_id="1", code_sha="x", generated_at=T0,
        )
        manifest_path = state / "state" / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        mutate(manifest)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(data_state.StateError, match="shrink guard"):
            data_state.snapshot(
                state,
                make_work_tree(tmp_path / f"work2-{idx}", evidence=3, runs=2),
                run_id="2", code_sha="x", generated_at=T0 + timedelta(days=1),
            )


def test_snapshot_refuses_missing_critical_table(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(
        state, make_work_tree(tmp_path / "work", evidence=3, runs=2),
        run_id="1", code_sha="x", generated_at=T0,
    )
    broken = make_work_tree(tmp_path / "work2", evidence=3, runs=2)
    conn = sqlite3.connect(broken / "data" / "damascus_airport.db")
    conn.execute("DROP TABLE event_evidence")
    conn.commit()
    conn.close()
    # New count is None (table gone): refuse, never bypass the guard.
    with pytest.raises(
            data_state.StateError, match="event_evidence count is unavailable"):
        data_state.snapshot(
            state, broken, run_id="2", code_sha="x",
            generated_at=T0 + timedelta(days=1),
        )


def test_snapshot_refuses_disappearing_state_file(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    data_state.snapshot(
        state, make_work_tree(tmp_path / "work"),
        run_id="1", code_sha="x", generated_at=T0,
    )
    smaller = make_work_tree(tmp_path / "work2")
    # A non-licensed state file: licensed raw payloads are excluded
    # from snapshots entirely (see test_hourly_1227_combined.py), so
    # their disappearance is the intended transition, not shrink.
    (smaller / "data" / "processed" / "events.csv").unlink()
    with pytest.raises(data_state.StateError, match="would disappear"):
        data_state.snapshot(
            state, smaller, run_id="2", code_sha="x",
            generated_at=T0 + timedelta(days=1),
        )
    manifest = data_state.snapshot(
        state, smaller, run_id="2", code_sha="x",
        generated_at=T0 + timedelta(days=1), allow_shrink=True,
    )
    paths = {f["path"] for f in manifest["files"]}
    assert "data/processed/events.csv" not in paths
