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


def _fetch(url: str, timeout: int = 60, retries: int = 3) -> bytes:
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as ex:  # Wayback drops connections intermittently
            last = ex
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(f"fetch failed after {retries} tries: {url}: {last}")


def discover_snapshots(
    gap_start: str = GAP_START, gap_end: str = GAP_END, fetch=_fetch
) -> List[Dict[str, str]]:
    """CDX-discover GACA airport-page snapshots inside the gap."""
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
            rows = json.loads(fetch(f"{CDX_URL}?{query}").decode("utf-8"))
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
    snapshots = discover_snapshots(fetch=fetch)
    archive_dir = raw_dir / "backfill_wayback_gaca"
    manifest: List[Dict[str, Any]] = []
    per_airport: Dict[str, List[Dict[str, Any]]] = {}
    fetched_at = datetime.now(timezone.utc).isoformat()

    for snap in snapshots:
        airport, ts = snap["airport"], snap["timestamp"]
        url = f"https://web.archive.org/web/{ts}id_/{snap['original']}"
        raw = fetch(url)
        html = parse_snapshot_html(raw)
        try:
            meta, flights = snapshot_flights(airport, html, snap["original"])
        except Exception as ex:
            manifest.append({**snap, "url": url, "error": str(ex)})
            continue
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
            continue
        if not dry_run:
            archive_dir.mkdir(parents=True, exist_ok=True)
            (archive_dir / f"gaca_{airport}_{ts}.html.raw").write_bytes(raw)
        per_airport.setdefault(airport, []).extend(flights)
        time.sleep(1)

    summary: Dict[str, Any] = {"snapshots": manifest, "airports": {}}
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
    summary = run(args.raw_dir, args.db, args.dry_run)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
