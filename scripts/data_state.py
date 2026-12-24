#!/usr/bin/env python3
"""Accumulating operational-state snapshot/restore for the daily refresh.

The daily workflow checks out the ``data/daily`` branch into a separate
directory (the *state dir*) and the code (``master``) into the work dir:

1. ``restore`` copies the accumulated state (operational DB, rolling raw
   files, processed exports) from the state dir into the work tree, after verifying every file against the manifest hashes and
   running SQLite ``integrity_check``.  If the state dir has no manifest
   yet (first run), it seeds from the tracked baseline already in the
   work tree and changes nothing.
2. ``snapshot`` copies the post-refresh files back into the state dir and
   writes a fresh manifest (run date/id, code SHA, record counts,
   SHA-256 per file).  It refuses to overwrite a newer state, a corrupt
   state, or a state whose flight-event count would shrink.

The protected baseline in ``master`` is never written by this script:
``restore`` only overwrites the *work tree copy* in the CI runner, and
``snapshot`` only writes inside the state dir (the ``data/daily``
checkout).  See docs/daily-ingestion-runbook.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_NAME = "manifest.json"
STATE_SUBDIR = "state"
SCHEMA_VERSION = 1

# Files that make up the accumulating operational state, relative to the
# repo/work root.  Globs are expanded at snapshot time; the manifest then
# pins the exact file list.  This is the minimum for continuity: the
# operational DB and processed exports, plus non-licensed rolling raw
# JSON.  Licensed raw payloads (see LICENSED_RAW_PATTERNS) are excluded:
# this state is pushed to the public data/daily branch and packed into
# monthly-archive Releases, so snapshotting them would re-publish exactly
# what PR #45 removed from master, on every capture.  Continuity does
# not need them: captured events already live in the operational DB
# (monotonic reconcile + shrink guard), and each run re-fetches the
# rolling raw files fresh.  Raw snapshots and reports are likewise
# excluded (daily artifact instead) to keep the data branch small.
STATE_GLOBS = (
    "data/damascus_airport.db",
    "data/processed/*",
    "data/raw/*.json",
)

# Raw payloads that must never enter the public state snapshot:
# Flightradar24 / AviationStack / GACA-FR24-republished payloads, and
# the legacy "*_official_flights_raw" boards (GACA/FR24-derived; the
# tracked baseline copies in master are a separate, already-known
# exposure -- the state must not renew it with fresh captures).
# Matched against the file name, case-insensitively.
LICENSED_RAW_PATTERNS = (
    "*flightradar24*_raw.json",
    "*aviationstack*_raw.json",
    "*gaca_fr24*_raw.json",
    "*_official_flights_raw.json",
)


def is_licensed_raw(rel_path: str) -> bool:
    """True if a state-relative path is a licensed raw payload."""
    import fnmatch

    parts = rel_path.split("/")
    if len(parts) != 3 or parts[0] != "data" or parts[1] != "raw":
        return False
    name = parts[2].lower()
    return any(fnmatch.fnmatch(name, pat) for pat in LICENSED_RAW_PATTERNS)
DB_REL = "data/damascus_airport.db"

# Source types polled by the daily refresh (mirrors the SLA-bearing
# types in src/freshness.py). Only their successful retrievals count
# as "last capture" for the public freshness banner: an archival
# source's seed timestamp must never make stale flight data look
# freshly captured.
LIVE_SOURCE_TYPES = frozenset({
    "official_portal",
    "republished_commercial_feed",
    "terrestrial_adsb_radar",
    "commercial_api_feed",
})


def _parse_ts(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def last_successful_capture_at(db_path: Path, *, not_after: datetime) -> str | None:
    """Latest successful live-source retrieval recorded in the DB.

    This -- not the snapshot time -- is the data's freshness: a run
    whose sources all fail still publishes a consistent snapshot
    (preserving backfill/state), and stamping that snapshot time as
    "data as of" would suppress the stale banner indefinitely.
    Blocked and archival sources are excluded, as are unparseable
    and future timestamps. A missing/legacy source_registry yields
    None (unknown), never a fabricated freshness.
    """
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cols = {c[1] for c in conn.execute("PRAGMA table_info(source_registry)")}
            if not {"source_type", "access_status",
                    "last_successful_retrieval"}.issubset(cols):
                return None
            rows = conn.execute(
                "SELECT source_type, access_status, last_successful_retrieval "
                "FROM source_registry"
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    best = None
    for source_type, access_status, last_success in rows:
        if source_type not in LIVE_SOURCE_TYPES:
            continue
        if access_status and str(access_status).startswith("blocked"):
            continue
        parsed = _parse_ts(last_success)
        if parsed is None or parsed > not_after:
            continue
        if best is None or parsed > best:
            best = parsed
    return best.isoformat() if best else None
EXCLUDE_SUFFIXES = ("-journal", "-wal", "-shm", ".tmp")

# Accumulating tables that must never shrink between snapshots:
# canonical events (monotonic reconcile), their evidence ledger, and
# the ingestion audit trail. A missing/unreadable count for any of
# them refuses the snapshot instead of bypassing the shrink guard.
CRITICAL_TABLES = ("flight_events", "event_evidence", "ingestion_runs")


class StateError(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sqlite_integrity_ok(db_path: Path) -> bool:
    if not db_path.is_file():
        return False
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return bool(row) and row[0] == "ok" and not fk


def record_counts(db_path: Path) -> dict:
    counts = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        for table in CRITICAL_TABLES:
            try:
                counts[table] = conn.execute(
                    f"SELECT COUNT(*) FROM {table}"  # noqa: S608 - fixed names
                ).fetchone()[0]
            except sqlite3.Error:
                counts[table] = None
    finally:
        conn.close()
    return counts


def collect_state_files(work_dir: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in STATE_GLOBS:
        for path in sorted(work_dir.glob(pattern)):
            if not path.is_file() or path.name.endswith(EXCLUDE_SUFFIXES):
                continue
            rel = path.relative_to(work_dir)
            if is_licensed_raw(rel.as_posix()):
                continue
            files.append(rel)
    if Path(DB_REL) not in files:
        raise StateError(f"operational DB missing from work tree: {DB_REL}")
    return files


def load_manifest(state_dir: Path) -> dict | None:
    manifest_path = state_dir / STATE_SUBDIR / MANIFEST_NAME
    if not manifest_path.is_file():
        return None
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"unreadable manifest {manifest_path}: {exc}") from exc


def verify_state(state_dir: Path, manifest: dict) -> None:
    """Every manifest file must exist in the state dir with its hash,
    and the DB must pass integrity_check.  Raises StateError otherwise."""
    base = state_dir / STATE_SUBDIR
    for entry in manifest.get("files", []):
        path = base / entry["path"]
        if not path.is_file():
            raise StateError(f"state file missing: {entry['path']}")
        if sha256_of(path) != entry["sha256"]:
            raise StateError(f"state file hash mismatch (corrupt?): {entry['path']}")
    if not sqlite_integrity_ok(base / DB_REL):
        raise StateError("state DB failed SQLite integrity_check")
    # Allowlist: nothing may live in the state dir except the manifest
    # and the files it lists, and listed paths must be state-shaped.
    listed = {entry["path"] for entry in manifest.get("files", [])}
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        if rel == MANIFEST_NAME:
            continue
        if rel not in listed:
            raise StateError(f"file in state dir not in manifest (allowlist): {rel}")
    for rel in listed:
        if not (
            rel == DB_REL
            or rel.startswith("data/processed/")
            or (rel.startswith("data/raw/") and rel.endswith(".json") and "/" not in rel[len("data/raw/"):])
        ):
            raise StateError(f"manifest path outside allowlist: {rel}")


def _valid_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def check_no_shrink(existing: dict, counts: dict, new_file_paths: set,
                    allow_shrink: bool = False) -> None:
    """Refuse a snapshot that would shrink accumulated state.

    Every critical table is compared, not just flight_events: losing
    evidence rows or ingestion audit rows is the same silent data
    loss as losing events. A missing/NULL/invalid count on either
    side (manifest without counts, dropped table) refuses instead
    of bypassing the guard. State files listed in the previous
    manifest must still be present (raw/processed files legitimately
    change size, so presence is guarded, not size)."""
    if allow_shrink:
        return
    prev_counts = existing.get("record_counts")
    if not isinstance(prev_counts, dict):
        raise StateError(
            "existing manifest has no record_counts; refusing snapshot "
            "instead of bypassing the shrink guard "
            "(pass --allow-shrink if intentional)"
        )
    for table in CRITICAL_TABLES:
        prev = prev_counts.get(table)
        new = counts.get(table)
        if not _valid_count(prev):
            raise StateError(
                f"previous {table} count is missing/invalid ({prev!r}); "
                "refusing snapshot instead of bypassing the shrink guard "
                "(pass --allow-shrink if intentional)"
            )
        if not _valid_count(new):
            raise StateError(
                f"new {table} count is unavailable ({new!r}, table missing?); "
                "refusing snapshot instead of bypassing the shrink guard "
                "(pass --allow-shrink if intentional)"
            )
        if new < prev:
            raise StateError(
                f"{table} would shrink {prev} -> {new}; "
                "refusing snapshot (pass --allow-shrink if intentional)"
            )
    prev_paths = {entry["path"] for entry in existing.get("files", [])}
    # Licensed raw files present in a pre-exclusion manifest are
    # expected to disappear from the next snapshot -- that removal is
    # the point of LICENSED_RAW_PATTERNS, not data loss.  Every other
    # disappearance still refuses.
    missing = sorted(
        p for p in prev_paths - new_file_paths if not is_licensed_raw(p)
    )
    if missing:
        raise StateError(
            f"state files would disappear (shrink): {missing}; "
            "refusing snapshot (pass --allow-shrink if intentional)"
        )


def restore(state_dir: Path, work_dir: Path) -> str:
    """Copy accumulated state into the work tree.  Returns 'seeded' on
    first run (no manifest: keep the tracked baseline as-is) or
    'restored'.  Refuses a corrupt state rather than starting from it."""
    manifest = load_manifest(state_dir)
    if manifest is None:
        if not sqlite_integrity_ok(work_dir / DB_REL):
            raise StateError("baseline DB failed SQLite integrity_check; cannot seed")
        return "seeded"
    verify_state(state_dir, manifest)
    base = state_dir / STATE_SUBDIR
    for entry in manifest["files"]:
        dest = work_dir / entry["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(base / entry["path"], dest)
    return "restored"


def snapshot(
    state_dir: Path,
    work_dir: Path,
    *,
    run_id: str,
    code_sha: str,
    generated_at: datetime | None = None,
    allow_shrink: bool = False,
) -> dict:
    """Copy post-refresh files into the state dir and write a manifest.

    Guards: DB integrity, no overwriting a newer state, no overwriting
    a corrupt existing state, no shrink of any critical table count
    or disappearance of a state file (unless explicitly allowed);
    missing/NULL counts refuse rather than bypass the guard.  Files
    are staged then moved into place, and
    the manifest is written last, so an interrupted snapshot leaves the
    previous manifest pointing at the previous files."""
    generated_at = generated_at or datetime.now(timezone.utc)
    if not sqlite_integrity_ok(work_dir / DB_REL):
        raise StateError("work DB failed SQLite integrity_check; refusing snapshot")
    counts = record_counts(work_dir / DB_REL)

    existing = load_manifest(state_dir)
    if existing is not None:
        verify_state(state_dir, existing)
        prev_at = existing.get("generated_at", "")
        if prev_at > generated_at.isoformat():
            raise StateError(
                f"existing state is newer ({prev_at}) than this snapshot "
                f"({generated_at.isoformat()}); refusing to overwrite"
            )
    rel_files = collect_state_files(work_dir)
    if existing is not None:
        check_no_shrink(
            existing, counts,
            {rel.as_posix() for rel in rel_files},
            allow_shrink=allow_shrink,
        )
    if existing is not None and existing.get("run_date") == generated_at.date().isoformat():
        new_hashes = {rel.as_posix(): sha256_of(work_dir / rel) for rel in rel_files}
        old_hashes = {e["path"]: e["sha256"] for e in existing.get("files", [])}
        if new_hashes == old_hashes:
            # Same day, identical state: idempotent no-op, not a failure
            # and not a duplicate commit.
            return {**existing, "noop": True}
    base = state_dir / STATE_SUBDIR
    staging = state_dir / (STATE_SUBDIR + ".staging")
    if staging.exists():
        shutil.rmtree(staging)
    entries = []
    for rel in rel_files:
        src = work_dir / rel
        dest = staging / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        entries.append(
            {"path": rel.as_posix(), "sha256": sha256_of(dest), "size": dest.stat().st_size}
        )

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at.isoformat(),
        # Freshness of the DATA (last successful live capture), kept
        # distinct from generated_at (when this snapshot was packed).
        # The site banner must use this: a publish run whose sources
        # all failed advances generated_at without capturing anything.
        "last_successful_capture_at": last_successful_capture_at(
            work_dir / DB_REL, not_after=generated_at
        ),
        "run_date": generated_at.date().isoformat(),
        "run_id": run_id,
        "code_sha": code_sha,
        "record_counts": counts,
        "files": entries,
    }
    (staging / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    # Swap staged state into place; manifest travels with it, written
    # before the swap so state/ is never visible without its manifest.
    old = state_dir / (STATE_SUBDIR + ".old")
    if old.exists():
        shutil.rmtree(old)
    if base.exists():
        base.rename(old)
    staging.rename(base)
    if old.exists():
        shutil.rmtree(old)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("restore", "snapshot", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--state-dir", required=True, type=Path)
        p.add_argument("--work-dir", type=Path, default=Path("."))
        if name == "snapshot":
            p.add_argument("--run-id", default="manual")
            p.add_argument("--code-sha", default="unknown")
            p.add_argument("--allow-shrink", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "restore":
            print(f"data-state restore: {restore(args.state_dir, args.work_dir)}")
        elif args.command == "verify":
            manifest = load_manifest(args.state_dir)
            if manifest is None:
                raise StateError("no manifest in state dir")
            verify_state(args.state_dir, manifest)
            print(
                "data-state verify: ok "
                f"({manifest.get('run_date')}, {len(manifest.get('files', []))} files)"
            )
        else:
            manifest = snapshot(
                args.state_dir,
                args.work_dir,
                run_id=args.run_id,
                code_sha=args.code_sha,
                allow_shrink=args.allow_shrink,
            )
            print(
                "data-state snapshot: "
                f"{manifest['run_date']} run={manifest['run_id']} "
                f"flight_events={manifest['record_counts'].get('flight_events')} "
                f"files={len(manifest['files'])}"
            )
    except StateError as exc:
        print(f"data-state error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
