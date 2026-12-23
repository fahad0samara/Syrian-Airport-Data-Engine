"""Wayback GACA backfill for the 2026-11-01..2026-12-20 gap.

No network: CDX/fetch are faked with the real payload shape. Pinned
semantics: only in-gap local dates are kept, merging is idempotent
and prefers confirmed-actual versions, classification stays
gaca_fr24_* / unverified-or-scheduled (never physical_movement).
"""
import gzip
import importlib.util
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "backfill_nov_dec", ROOT / "scripts" / "backfill_nov_dec.py")
backfill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backfill)


def _flight(number="TK848", sched_arr="2026-12-07T18:30:00Z",
            status="arrived", confirmed=True):
    return {
        "id": f"{number}-IST-DAM-x", "flight_number": number,
        "callsign": None, "codeshares": [],
        "airline": {"iata": "TK", "icao": "THY", "name_en": "Turkish Airlines"},
        "origin": {"iata": "IST", "icao": "LTFM", "name_en": "Istanbul",
                   "country": "Turkey", "timezone": "Europe/Istanbul"},
        "destination": {"iata": "DAM", "icao": "OSDI", "name_en": "Damascus",
                        "country": "Syria", "timezone": "Asia/Damascus"},
        "diverted_to": None,
        "scheduled_departure_at": "2026-12-07T16:20:00Z",
        "estimated_departure_at": None,
        "actual_departure_at": "2026-12-07T16:44:00Z" if confirmed else None,
        "scheduled_arrival_at": sched_arr,
        "estimated_arrival_at": None,
        "actual_arrival_at": "2026-12-07T18:38:00Z" if confirmed else None,
        "status": {"code": status},
        "departure_confirmed": confirmed, "arrival_confirmed": confirmed,
        "delay_minutes": 0, "record_origin": "fr24",
        "source_updated_at": "2026-12-07T22:00:00Z",
    }


def _page(arrivals, local_date="2026-12-07"):
    todays = {"status": "ok", "arrivals": arrivals, "departures": [],
              "meta": {"as_of": f"{local_date}T22:00:00Z", "source": "fr24",
                       "stale": False, "local_date": local_date,
                       "timezone": "Asia/Damascus"}}
    rsc = '10:["$","div",null,{"live":{"todays_flights":' + json.dumps(todays) + "}}]"
    return ("<html><script>self.__next_f.push([1,"
            + json.dumps(rsc) + "])</script></html>")


def test_parse_snapshot_html_gzip_and_plain():
    html = _page([_flight()])
    assert backfill.parse_snapshot_html(html.encode()) == html
    assert backfill.parse_snapshot_html(gzip.compress(html.encode())) == html


def test_snapshot_flights_keeps_only_in_gap_dates():
    html = _page([_flight(), _flight("XX1", "2026-12-25T18:30:00Z")])
    meta, flights = backfill.snapshot_flights("DAM", html, "gaca.gov.sy/ar/airports/dam")
    assert meta["local_date"] == "2026-12-07"
    assert [f["flightNumber"] for f in flights] == ["TK848"]


def test_merge_flights_idempotent_and_richest_wins():
    weak = {"direction": "arrival", "flightNumber": "TK848",
            "date": "2026-12-07", "time": "23:30", "status": "scheduled"}
    rich = {**weak, "status": "arrived", "actualArrivalAt": "2026-12-07T18:38:00Z"}
    merged, added = backfill.merge_flights([weak], [rich])
    assert added == 0 and merged == [rich]
    merged2, added2 = backfill.merge_flights(merged, [rich, weak])
    assert added2 == 0 and merged2 == [rich]


def test_run_end_to_end_with_fake_fetch(tmp_path):
    page = gzip.compress(_page([_flight()]).encode())
    cdx = json.dumps([["timestamp", "original", "statuscode"],
                      ["20261207220000", "https://gaca.gov.sy/ar/airports/dam", "200"],
                      ["20261207220030", "https://www.gaca.gov.sy/ar/airports/dam", "200"]])

    def fake_fetch(url):
        if "cdx" in url:
            return cdx.encode() if "airports%2Fdam" in url else b"[]"
        return page

    db = tmp_path / "state-copy.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE flight_events (
        event_id TEXT PRIMARY KEY, airport_id TEXT, source TEXT,
        flight_number TEXT, flight_date TEXT, record_nature TEXT,
        quality_flags TEXT, actual_arr_time TEXT)""")
    conn.commit(); conn.close()

    summary = backfill.run(tmp_path, db, dry_run=False, fetch=fake_fetch)
    assert summary["total_events"] == 1
    dam = summary["airports"]["DAM"]
    assert dam["by_day"] == {"2026-12-07": 1}
    assert dam["record_nature"] == {"unverified_movement": 1}
    assert summary["db_inserted"] == 1

    row = sqlite3.connect(db).execute(
        "SELECT source, record_nature, quality_flags FROM flight_events").fetchone()
    assert row == ("gaca_fr24_dam", "unverified_movement", "republished_fr24")

    raw = json.loads((tmp_path / "gaca_fr24_dam_flights_raw.json").read_text())
    assert len(raw["flights"]) == 1
    manifest = json.loads(
        (tmp_path / "backfill_wayback_gaca" / "manifest.json").read_text())
    accepted = [m for m in manifest if m.get("accepted")]
    assert accepted and all(len(m["sha256"]) == 64 for m in accepted)

    # Re-run: nothing new is added anywhere.
    summary2 = backfill.run(tmp_path, db, dry_run=False, fetch=fake_fetch)
    assert summary2["db_inserted"] == 0
    assert summary2["airports"]["DAM"]["raw_file_added"] == 0


def test_daily_workflow_runs_backfill_after_restore_before_refresh():
    """The documented daily workflow must apply the backfill to the
    restored operational DB before daily_refresh publishes, and a
    Wayback outage must not block the daily capture. --raw-dir alone
    would be wiped by the live GACA fetch overwriting rolling raw."""
    workflow = (ROOT / "docs/workflows/daily-refresh.yml").read_text(
        encoding="utf-8")
    restore = workflow.index("scripts/data_state.py restore")
    backfill_step = workflow.index("scripts/backfill_nov_dec.py")
    refresh = workflow.index("scripts/daily_refresh.py")
    assert restore < backfill_step < refresh
    assert "--raw-dir data/raw --db data/damascus_airport.db" in workflow
    step_block = workflow[workflow.index(
        "Backfill Nov-Dec 2026 gap"):refresh]
    assert "continue-on-error: true" in step_block


def _cdx(rows):
    return json.dumps([["timestamp", "original", "statuscode"], *rows]).encode()


def test_partial_success_skips_failed_snapshot(tmp_path):
    """One dead capture must not kill the snapshots that succeed."""
    page = gzip.compress(_page([_flight()]).encode())
    cdx = _cdx([
        ["20261206220000", "https://gaca.gov.sy/ar/airports/dam", "200"],
        ["20261207220000", "https://gaca.gov.sy/ar/airports/dam", "200"],
    ])

    def fake_fetch(url):
        if "cdx" in url:
            return cdx if "airports%2Fdam" in url else b"[]"
        if "20261206220000" in url:
            raise RuntimeError("fetch failed: Connection refused")
        return page

    summary = backfill.run(tmp_path, None, dry_run=False, fetch=fake_fetch)
    assert summary["ok"] is True and summary["partial"] is True
    assert summary["snapshots_discovered"] == 2
    assert summary["snapshots_accepted"] == 1
    assert summary["snapshots_failed"] == 1
    assert summary["snapshot_failures"][0]["timestamp"] == "20261206220000"
    assert "Connection refused" in summary["snapshot_failures"][0]["error"]
    assert summary["total_events"] == 1
    raw = json.loads((tmp_path / "gaca_fr24_dam_flights_raw.json").read_text())
    assert len(raw["flights"]) == 1
    manifest = json.loads(
        (tmp_path / "backfill_wayback_gaca" / "manifest.json").read_text())
    errors = [m for m in manifest if m.get("error")]
    assert len(errors) == 1 and errors[0]["accepted"] is False


def test_all_snapshots_failed_raises_with_summary(tmp_path):
    """Total Wayback outage stays a visible failure, not a silent zero."""
    import pytest
    cdx = _cdx([["20261207220000",
                 "https://gaca.gov.sy/ar/airports/dam", "200"]])

    def fake_fetch(url):
        if "cdx" in url:
            return cdx if "airports%2Fdam" in url else b"[]"
        raise RuntimeError("fetch failed: SSL timeout")

    with pytest.raises(backfill.BackfillError) as exc:
        backfill.run(tmp_path, None, dry_run=False, fetch=fake_fetch)
    summary = exc.value.summary
    assert summary["ok"] is False
    assert summary["snapshots_accepted"] == 0
    assert summary["snapshots_failed"] == 1
    assert summary["total_events"] == 0
    assert not (tmp_path / "gaca_fr24_dam_flights_raw.json").exists()
    manifest = json.loads(
        (tmp_path / "backfill_wayback_gaca" / "manifest.json").read_text())
    assert manifest[0]["error"].endswith("SSL timeout")


def test_cdx_discovery_failure_is_partial_not_fatal(tmp_path):
    """A dead CDX query for one airport/language is skipped+recorded."""
    page = gzip.compress(_page([_flight()]).encode())
    cdx = _cdx([["20261207220000",
                 "https://gaca.gov.sy/ar/airports/dam", "200"]])

    def fake_fetch(url):
        if "cdx" in url:
            if "airports%2Falp" in url:
                raise RuntimeError("CDX connection refused")
            return cdx if "airports%2Fdam" in url else b"[]"
        return page

    summary = backfill.run(tmp_path, None, dry_run=False, fetch=fake_fetch)
    assert summary["ok"] is True and summary["partial"] is True
    assert summary["snapshots_accepted"] == 1
    assert summary["total_events"] == 1
    assert {f["airport"] for f in summary["discovery_failures"]} == {"ALP"}
    assert len(summary["discovery_failures"]) == 2  # ar + en


def test_fetch_retries_with_exponential_backoff(monkeypatch):
    """Longer timeout, more retries, exponential backoff, no last sleep."""
    calls, sleeps = [], []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"ok"

    def flaky(req, timeout=None):
        calls.append(timeout)
        if len(calls) < 4:
            raise ConnectionResetError("dropped")
        return _Resp()

    monkeypatch.setattr(backfill.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(backfill.time, "sleep", sleeps.append)
    assert backfill._fetch("https://web.archive.org/x") == b"ok"
    assert calls == [backfill.FETCH_TIMEOUT] * 4
    assert backfill.FETCH_TIMEOUT >= 120
    assert backfill.FETCH_RETRIES >= 5
    assert sleeps == [5, 10, 20]


def test_fetch_exhausts_retries_without_trailing_sleep(monkeypatch):
    import pytest
    sleeps = []

    def dead(req, timeout=None):
        raise TimeoutError("SSL timeout")

    monkeypatch.setattr(backfill.urllib.request, "urlopen", dead)
    monkeypatch.setattr(backfill.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="SSL timeout"):
        backfill._fetch("https://web.archive.org/x", retries=3)
    assert sleeps == [5, 10]
