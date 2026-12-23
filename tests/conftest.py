"""Test isolation for protected data assets.

Several tests exercise code paths that write to tracked data files
(e.g. the archived-FIDS analytics database and the Wayback CDX cache).
Without isolation, those writes change the files' SHA-256 hashes and
every later protected-baseline immutability test fails, even though
each test passes on its own against a clean tree.

This fixture snapshots the protected files once per session and
restores any of them that a test modified, so test order cannot
pollute the baseline and the working tree stays clean.
"""
import os
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent

PROTECTED_FILES = [
    "data/damascus_airport.db",
    "data/archived_fids_staging.db",
    "data/archived_fids_analytics.db",
    "data/archived_fids_history_staging.db",
    "data/raw/snapshots/wayback_damairport_fids_20260709234230.raw",
    "data/raw/snapshots/wayback_damairport_fids_20260709234230.json",
    "data/raw/wayback_cdx_cache.json",
]

# rel_path -> (mtime_ns, size, content bytes)
_SNAPSHOTS = {}


def _snapshot_all():
    if _SNAPSHOTS:
        return
    for rel in PROTECTED_FILES:
        path = BASE_DIR / rel
        if path.exists():
            stat = path.stat()
            _SNAPSHOTS[rel] = (stat.st_mtime_ns, stat.st_size, path.read_bytes())


def _restore_changed():
    for rel, (mtime_ns, size, content) in _SNAPSHOTS.items():
        path = BASE_DIR / rel
        # Remove SQLite sidecar files a test may have created
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            if sidecar.exists():
                sidecar.unlink()
        if path.exists():
            stat = path.stat()
            if stat.st_mtime_ns == mtime_ns and stat.st_size == size:
                continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        os.utime(path, ns=(mtime_ns, mtime_ns))


@pytest.fixture(autouse=True)
def protect_data_assets():
    _snapshot_all()
    yield
    _restore_changed()


@pytest.fixture(autouse=True)
def isolate_aviationstack_quota_ledger(tmp_path, monkeypatch):
    """The AviationStack adapter reserves every request in a
    persistent ledger under data/processed/ before querying. Tests
    must never write (or be blocked by) the real ledger, so point
    the adapter at a per-test tmp file."""
    monkeypatch.setenv(
        "AVIATIONSTACK_QUOTA_LEDGER_PATH",
        str(tmp_path / "aviationstack_quota_ledger.json"),
    )
