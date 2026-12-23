"""Backfill the 2026-11-01..2026-12-20 gap from Wayback GACA snapshots.

Free sources were probed live on 2026-12-23 (see
docs/backfill-nov-dec-2026.md): Flightradar24 free history is 7 days
(airport history is paid), AviationStack historical is paid-only,
OpenSky historical flights need an authenticated account (anonymous
request returned 403), and adsb.lol's daily globe archive is ~3.4 GB
per day with no airport query. The one free source that actually
returns real records inside the gap is the Internet Archive Wayback
Machine, which captured the GACA airport pages (themselves
Flightradar24-republished boards) on a handful of December days.

This script is re-runnable and idempotent:
  1. Discovers Wayback snapshots of gaca.gov.sy airport pages (ar+en)
     inside the gap window via the CDX API.
  2. Downloads each snapshot's raw bytes, stores them under
     <raw-dir>/backfill_wayback_gaca/ with a manifest recording URL,
     snapshot timestamp, fetch time and SHA-256.
  3. Parses ``todays_flights`` with the existing GACA adapter and
     transforms records exactly like the daily ingestion does, so
     classification stays honest: source ``gaca_fr24_<apt>``,
     ``republished_fr24`` flag, max ``unverified_movement``, actual
     times only when confirmed. Nothing is promoted to
     ``physical_movement``.
  4. Merges the transformed flights into the rolling
     ``gaca_fr24_<apt>_flights_raw.json`` files in <raw-dir> so the
     normal publish path (load_and_normalize_all_events ->
     persist_all_to_database_and_exports) ingests them unchanged.
  5. Optionally (--db PATH) also upserts the normalized events into
     a copy of the state database for immediate verification. Never
     point --db at the tracked baseline DB.

Usage:
  python scripts/backfill_nov_dec.py --raw-dir data/raw --dry-run
  python scripts/backfill_nov_dec.py --raw-dir /path/to/state/data/raw \
      --db /path/to/state-copy.db
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.adapters.gaca_portal import (  # noqa: E402
    GACA_AIRPORT_SLUGS,
    build_gaca_payload,
    extract_todays_flights,
)
from src.database import ensure_column_migrations  # noqa: E402
from src.normalizer import normalize_official_portal_flights  # noqa: E402

GAP_START = "2026-11-01"
GAP_END = "2026-12-20"
USER_AGENT = "Mozilla/5.0 (Syrian-Airport-Data-Engine backfill research)"
CDX_URL = "https://web.archive.org/cdx/search/cdx"
# Wayback from GitHub Actions has failed with SSL timeouts and
# connection refusals; be patient per request, but isolate failures
# per snapshot so one dead capture cannot kill the whole backfill.
FETCH_TIMEOUT = 120
FETCH_RETRIES = 5
FETCH_BACKOFF_BASE = 5
FETCH_BACKOFF_CAP = 60


class BackfillError(RuntimeError):
    """All snapshots failed; carries the summary for honest reporting."""

    def __init__(self, message: str, summary: Dict[str, Any]):
        super().__init__(message)
        self.summary = summary


def _fetch(url: str, timeout: int = FETCH_TIMEOUT,
           retries: int = FETCH_RETRIES) -> bytes:
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as ex:  # Wayback drops connections intermittently
            last = ex
            if attempt < retries - 1:
                delay = min(FETCH_BACKOFF_CAP,
                            FETCH_BACKOFF_BASE * (2 ** attempt))
                print(f"fetch attempt {attempt + 1}/{retries} failed "
                      f"({ex}); retrying in {delay}s: {url}",
                      file=sys.stderr)
                time.sleep(delay)
    raise RuntimeError(f"fetch failed after {retries} tries: {url}: {last}")


def discover_snapshots(
    gap_start: str = GAP_START, gap_end: str = GAP_END, fetch=_fetch,
    failures: Optional[List[Dict[str, str]]] = None,
) -> List[Dict[str, str]]:
    """CDX-discover GACA airport-page snapshots inside the gap.

    A failed CDX query (one airport/language) is recorded in
    ``failures`` and skipped, never fatal by itself; the caller
    decides whether what remains is enough.
    """
    found: Dict[Tuple[str, str], Dict[str, str]] = {}
    for airport, slug in sorted(GACA_AIRPORT_SLUGS.items()):
        for lang in ("ar", "en"):
            original = f"gaca.gov.sy/{lang}/airports/{slug}"
            query = urllib.parse.urlencode({
                "url": original,
                "from": gap_start.replace("-", ""),
                "to": gap_end.replace("-", ""),
                "output": "json",
                "fl": "timestamp,original,statuscode",
                "filter": "statuscode:200",
            })
            try:
                rows = json.loads(fetch(f"{CDX_URL}?{query}").decode("utf-8"))
            except Exception as ex:
                if failures is not None:
                    failures.append({"airport": airport, "lang": lang,
                                     "stage": "cdx_discovery",
                                     "error": str(ex)})
                print(f"CDX discovery failed for {airport}/{lang}, "
                      f"skipping: {ex}", file=sys.stderr)
                continue
            for ts, orig, _status in rows[1:]:
                # www/non-www captures seconds apart are the same board.
                key = (airport, ts[:12])  # minute precision
                found.setdefault(key, {
                    "airport": airport, "timestamp": ts, "original": orig,
                })
            time.sleep(1)
    return sorted(found.values(), key=lambda s: (s["timestamp"], s["airport"]))


def parse_snapshot_html(raw: bytes) -> str:
    if raw[:2] == b"\x1f\x8b":  # id_ replay serves the stored gzip body
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors="replace")


def snapshot_flights(
    airport: str, html: str, source_url: str,
    gap_start: str = GAP_START, gap_end: str = GAP_END,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Transformed GACA flights whose local operational date is in-gap."""
    todays = extract_todays_flights(html)
    payload = build_gaca_payload(airport, html, source_url)
    flights = [
        f for f in payload["flights"]
        if gap_start <= str(f.get("date") or "") <= gap_end
    ]
    return todays.get("meta") or {}, flights


def flight_key(flight: Dict[str, Any]) -> Tuple[str, str, str, str]:
    return (
        str(flight.get("direction") or ""),
        str(flight.get("flightNumber") or ""),
        str(flight.get("date") or ""),
        str(flight.get("time") or ""),
    )


def _richness(flight: Dict[str, Any]) -> int:
    """Prefer the snapshot version with confirmed actuals / final status."""
    score = 0
    if flight.get("actualDepartureAt"):
        score += 2
    if flight.get("actualArrivalAt"):
        score += 2
    if str(flight.get("status") or "") in ("arrived", "departed", "landed"):
        score += 1
    return score


def merge_flights(
    existing: List[Dict[str, Any]], incoming: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], int]:
    """Idempotent merge by (direction, flight, date, time); richest wins."""
    by_key = {flight_key(f): f for f in existing}
    added = 0
    for flight in incoming:
        key = flight_key(flight)
        current = by_key.get(key)
        if current is None:
            by_key[key] = flight
            added += 1
        elif _richness(flight) > _richness(current):
            by_key[key] = flight
    merged = sorted(by_key.values(), key=lambda f: (
        str(f.get("date") or ""), str(f.get("time") or ""),
        str(f.get("flightNumber") or "")))
    return merged, added


def upsert_events(db_path: Path, events: List[Dict[str, Any]]) -> int:
    """Upsert normalized events into a state-DB copy (never baseline)."""
    conn = sqlite3.connect(db_path)
    try:
        ensure_column_migrations(conn)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(flight_events)")]
        inserted = 0
        for event in events:
            use = [c for c in cols if c in event]
            sql = (
                f"INSERT OR IGNORE INTO flight_events ({','.join(use)}) "
                f"VALUES ({','.join(':' + c for c in use)})"
            )
            cur = conn.execute(sql, {c: event[c] for c in use})
            inserted += cur.rowcount
        conn.commit()
        return inserted
    finally:
        conn.close()


def run(raw_dir: Path, db_path: Optional[Path], dry_run: bool,
        fetch=_fetch) -> Dict[str, Any]:
    """Backfill with per-snapshot partial success.

    Each snapshot is fetched/parsed in isolation: a failure is
    recorded in the manifest and summary and skipped, while every
    snapshot that did succeed is merged and inserted. Only when
    *no* snapshot was accepted does this raise BackfillError, so a
    total Wayback outage stays a visible failure, not a silent
    zero.
    """
    discovery_failures: List[Dict[str, str]] = []
    snapshots = discover_snapshots(fetch=fetch, failures=discovery_failures)
    archive_dir = raw_dir / "backfill_wayback_gaca"
    manifest: List[Dict[str, Any]] = []
    per_airport: Dict[str, List[Dict[str, Any]]] = {}
    fetched_at = datetime.now(timezone.utc).isoformat()
    fetched = accepted = failed = rejected_out_of_gap = 0

    for snap in snapshots:
        airport, ts = snap["airport"], snap["timestamp"]
        url = f"https://web.archive.org/web/{ts}id_/{snap['original']}"
        try:
            raw = fetch(url)
            html = parse_snapshot_html(raw)
            meta, flights = snapshot_flights(airport, html, snap["original"])
        except Exception as ex:
            failed += 1
            manifest.append({**snap, "url": url, "accepted": False,
                             "error": str(ex)})
            print(f"snapshot {airport} {ts} failed, skipping: {ex}",
                  file=sys.stderr)
            continue
        fetched += 1
        # A replay can redirect to a capture outside the gap; the meta
        # local_date is the board's own date and must be in-gap.
        local_date = str(meta.get("local_date") or "")
        in_gap = GAP_START <= local_date <= GAP_END
        entry = {
            **snap, "url": url, "fetched_at": fetched_at,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "meta": meta,
            "flights_in_gap": len(flights) if in_gap else 0,
            "accepted": in_gap,
        }
        manifest.append(entry)
        if not in_gap:
            rejected_out_of_gap += 1
            continue
        accepted += 1
        if not dry_run:
            archive_dir.mkdir(parents=True, exist_ok=True)
            (archive_dir / f"gaca_{airport}_{ts}.html.raw").write_bytes(raw)
        per_airport.setdefault(airport, []).extend(flights)
        time.sleep(1)

    summary: Dict[str, Any] = {
        "ok": accepted > 0,
        "partial": bool(failed or discovery_failures),
        "snapshots_discovered": len(snapshots),
        "snapshots_fetched": fetched,
        "snapshots_accepted": accepted,
        "snapshots_failed": failed,
        "snapshots_rejected_out_of_gap": rejected_out_of_gap,
        "discovery_failures": discovery_failures,
        "snapshot_failures": [
            {"airport": m["airport"], "timestamp": m["timestamp"],
             "error": m["error"]}
            for m in manifest if m.get("error")],
        "snapshots": manifest, "airports": {},
    }
    all_events: List[Dict[str, Any]] = []
    for airport, incoming in sorted(per_airport.items()):
        deduped, _ = merge_flights([], incoming)
        events = normalize_official_portal_flights(deduped, airport)
        # Normalizer derives flight_date from the local scheduled date;
        # keep only in-gap events as a belt-and-braces check.
        events = [e for e in events if GAP_START <= e["flight_date"] <= GAP_END]
        all_events.extend(events)
        by_day: Dict[str, int] = {}
        for e in events:
            by_day[e["flight_date"]] = by_day.get(e["flight_date"], 0) + 1
        summary["airports"][airport] = {
            "flights": len(deduped), "events": len(events), "by_day": by_day,
            "record_nature": _count(events, "record_nature"),
        }
        if not dry_run:
            raw_file = raw_dir / f"gaca_fr24_{airport.lower()}_flights_raw.json"
            existing: List[Dict[str, Any]] = []
            if raw_file.exists():
                data = json.loads(raw_file.read_text(encoding="utf-8"))
                existing = data.get("flights", []) if isinstance(data, dict) else data
            merged, added = merge_flights(existing, deduped)
            raw_file.write_text(json.dumps(
                {"ok": True, "flights": merged,
                 "source": {"provider": "gaca.gov.sy via web.archive.org",
                            "backfill": "nov-dec-2026-gap"}},
                ensure_ascii=False, indent=1), encoding="utf-8")
            summary["airports"][airport]["raw_file_added"] = added

    if db_path and not dry_run:
        summary["db_inserted"] = upsert_events(db_path, all_events)
    if not dry_run:
        archive_dir.mkdir(parents=True, exist_ok=True)
        (archive_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1),
            encoding="utf-8")
    summary["total_events"] = len(all_events)
    print(f"backfill summary: discovered={len(snapshots)} "
          f"fetched={fetched} accepted={accepted} failed={failed} "
          f"rejected_out_of_gap={rejected_out_of_gap} "
          f"discovery_failures={len(discovery_failures)} "
          f"events={len(all_events)}", file=sys.stderr)
    if accepted == 0:
        # Nothing was inserted; do not let a total Wayback outage
        # (or an empty discovery) masquerade as a successful zero.
        raise BackfillError(
            f"backfill accepted no snapshots "
            f"(discovered={len(snapshots)}, fetched={fetched}, "
            f"failed={failed}, rejected_out_of_gap="
            f"{rejected_out_of_gap}, discovery_failures="
            f"{len(discovery_failures)})", summary)
    return summary


def _count(events: List[Dict[str, Any]], field: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for e in events:
        out[str(e.get(field))] = out.get(str(e.get(field)), 0) + 1
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw",
                        help="state raw dir holding gaca_fr24_*_raw.json")
    parser.add_argument("--db", type=Path, default=None,
                        help="optional state-DB COPY to upsert events into")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        summary = run(args.raw_dir, args.db, args.dry_run)
    except BackfillError as ex:
        print(json.dumps(ex.summary, ensure_ascii=False, indent=1))
        print(f"ERROR: {ex}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if summary["partial"]:
        print("WARNING: partial backfill; failed snapshots were "
              "skipped and recorded above", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
