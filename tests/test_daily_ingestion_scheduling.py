"""Wave-2 scheduling: failure counting must reach the exit code.

fetch_all() used to print source errors and return None, so a day where
every source failed looked exactly like a successful day to any
scheduler. These tests pin the summary contract, daily_refresh's
continue-past-failure behaviour, ingestion SKIPPED counting, and the
GitHub Actions workflow shape. No network: urlopen is stubbed.
"""
import json
import logging
import urllib.error
from pathlib import Path

import pytest

import scripts.fetch_all_syrian_airports as fetch_module
import src.ingestion as ingestion_module

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeResponse:
    def __init__(self, payload):
        if isinstance(payload, (str, bytes)):
            self._body = payload.encode("utf-8") if isinstance(payload, str) else payload
        else:
            self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _gaca_page(flights=1):
    todays = {"status": "ok",
              "arrivals": [{"id": "RB101", "flight_number": "RB101"}] * flights,
              "departures": [],
              "meta": {"source": "fr24", "stale": False}}
    rsc = '10:{"todays_flights":' + json.dumps(todays) + "}"
    return ("<html><script>self.__next_f.push([1,"
            + json.dumps(rsc) + "])</script></html>")


@pytest.fixture
def no_save(monkeypatch):
    saved = []
    monkeypatch.setattr(
        fetch_module, "save_payload",
        lambda filename, data: saved.append(filename),
    )
    monkeypatch.setattr(fetch_module, "AVIATIONSTACK_KEY", "")
    monkeypatch.setattr(
        fetch_module, "save_html_snapshot", lambda html, airport: None)
    return saved


def _stub_urlopen(monkeypatch, handler):
    def fake_urlopen(req, timeout=None):
        return handler(req.full_url)
    monkeypatch.setattr(fetch_module.urllib.request, "urlopen", fake_urlopen)


# --- fetch_all summary contract -------------------------------------------

def test_fetch_all_counts_every_failure(monkeypatch, no_save):
    def always_fail(url):
        raise urllib.error.URLError("connection refused")
    _stub_urlopen(monkeypatch, always_fail)

    summary = fetch_module.fetch_all()

    # 4 official portals + 5 Flightradar24 airports; AviationStack skipped.
    assert summary["sources_failed"] == 9
    assert summary["sources_succeeded"] == 0
    assert summary["sources_skipped"] == 1
    assert len(summary["failures"]) == 9
    assert {f["source"] for f in summary["failures"]} >= {
        "gaca_fr24_dam", "flightradar24_dam", "flightradar24_dez",
    }
    assert no_save == []


def test_fetch_all_partial_success_still_counts_failures(monkeypatch, no_save):
    def only_damascus(url):
        if "gaca.gov.sy/ar/airports/dam" in url:
            return _FakeResponse(_gaca_page(1))
        raise urllib.error.URLError("down")
    _stub_urlopen(monkeypatch, only_damascus)

    summary = fetch_module.fetch_all()

    assert summary["sources_succeeded"] == 1
    assert summary["sources_failed"] == 8
    assert no_save == ["gaca_fr24_dam_flights_raw.json"]


def test_fetch_all_fr24_empty_is_not_failure_but_page_error_is(monkeypatch, no_save):
    def handler(url):
        if "flightradar24" in url and "code=dam" in url:
            raise urllib.error.URLError("blocked")
        if "flightradar24" in url:
            return _FakeResponse({"result": {"response": {"airport": {
                "pluginData": {"schedule": {
                    "arrivals": {"data": []}, "departures": {"data": []},
                }}}}}})
        if "gaca.gov.sy" in url:
            return _FakeResponse(_gaca_page(0))
        return _FakeResponse({"flights": []})
    _stub_urlopen(monkeypatch, handler)

    summary = fetch_module.fetch_all()

    # DAM FR24 failed on both pages; other FR24 airports and all
    # portals were reachable-but-empty: EMPTY, not success or failure
    # (trial run 51254309921: KAC 200/0 flights must not look alive).
    assert summary["sources_failed"] == 1
    assert summary["failures"][0]["source"] == "flightradar24_dam"
    assert summary["sources_succeeded"] == 0
    assert summary["sources_empty"] == 8


def test_fetch_all_aviationstack_failures_counted(monkeypatch, no_save):
    monkeypatch.setattr(fetch_module, "AVIATIONSTACK_KEY", "test-key")
    def handler(url):
        if "aviationstack" in url:
            raise urllib.error.URLError("quota")
        if "flightradar24" in url:
            return _FakeResponse({"result": {"response": {"airport": {
                "pluginData": {"schedule": {
                    "arrivals": {"data": [{}]}, "departures": {"data": []},
                }}}}}})
        if "gaca.gov.sy" in url:
            return _FakeResponse(_gaca_page(0))
        return _FakeResponse({"flights": []})
    _stub_urlopen(monkeypatch, handler)
    monkeypatch.setattr(
        fetch_module.Flightradar24Adapter, "merge_rolling_records",
        lambda self, filename, items: items,
    )

    summary = fetch_module.fetch_all()

    # 5 airports x 2 directions, all failing, none skipped.
    assert summary["sources_failed"] == 10
    assert summary["sources_skipped"] == 0
    # 5 FR24 airports with data; 4 portals empty (200, 0 flights).
    assert summary["sources_succeeded"] == 5
    assert summary["sources_empty"] == 4


# --- daily_refresh continues past failures, then reports them -------------

def _stub_daily_refresh(monkeypatch, *, ingestion=None, fetch=None):
    import scripts.daily_refresh as daily_refresh

    calls = {"publish_steps": 0}
    monkeypatch.setattr(
        daily_refresh, "run_ingestion_pipeline",
        ingestion or (lambda: {
            "sources_succeeded": 3, "sources_failed": 0,
            "sources_skipped": 1, "total_records_fetched": 10,
        }),
    )
    monkeypatch.setattr(
        daily_refresh, "fetch_all",
        fetch or (lambda: {
            "sources_succeeded": 9, "sources_failed": 0,
            "sources_skipped": 1, "failures": [], "warnings": [],
        }),
    )
    monkeypatch.setattr(daily_refresh, "load_and_normalize_all_events", lambda: (
        [], [], {"merged_verified_count": 0, "flagged_ambiguous_count": 0,
                 "split_distinct_leg_count": 0},
    ))
    monkeypatch.setattr(daily_refresh, "aggregate_daily_airport_movements", lambda events: [])
    monkeypatch.setattr(daily_refresh, "aggregate_damascus_daily_movements", lambda events: [])
    monkeypatch.setattr(daily_refresh, "load_historical_sem_series", lambda: [])

    def _persist(**kwargs):
        calls["publish_steps"] += 1
        return {"total_canonical_events": 0}
    monkeypatch.setattr(daily_refresh, "persist_all_to_database_and_exports", _persist)
    monkeypatch.setattr(daily_refresh, "run_quality_audit", lambda **kwargs: {
        "overall_status": "PASSED", "passed_checks": 1, "total_checks": 1,
    })
    monkeypatch.setattr(
        daily_refresh, "build_historical_coverage_matrix",
        lambda: {"total_matrix_cells": 0},
    )
    monkeypatch.setattr(daily_refresh, "build_coverage_reports", lambda: None)
    return daily_refresh, calls


def test_daily_refresh_fetch_all_failures_reach_result(monkeypatch):
    daily_refresh, calls = _stub_daily_refresh(monkeypatch, fetch=lambda: {
        "sources_succeeded": 7, "sources_failed": 2, "sources_skipped": 1,
        "failures": [{"source": "damairport_official", "error": "down"}],
        "warnings": [],
    })
    assert daily_refresh.run_daily_refresh() is False
    assert calls["publish_steps"] == 1  # successful sources still publish


def test_daily_refresh_ingestion_exception_does_not_stop_fetch_or_publish(monkeypatch):
    def boom():
        raise RuntimeError("pipeline exploded")
    daily_refresh, calls = _stub_daily_refresh(monkeypatch, ingestion=boom)
    assert daily_refresh.run_daily_refresh() is False
    assert calls["publish_steps"] == 1


def test_daily_refresh_fetch_exception_does_not_stop_publish(monkeypatch):
    def boom():
        raise RuntimeError("fetch exploded")
    daily_refresh, calls = _stub_daily_refresh(monkeypatch, fetch=boom)
    assert daily_refresh.run_daily_refresh() is False
    assert calls["publish_steps"] == 1


def test_daily_refresh_all_green(monkeypatch):
    daily_refresh, calls = _stub_daily_refresh(monkeypatch)
    assert daily_refresh.run_daily_refresh() is True
    assert calls["publish_steps"] == 1


# --- ingestion pipeline counts SKIPPED and unexpected statuses ------------

def test_ingestion_counts_skipped_separately(monkeypatch):
    class FakeFR24:
        def fetch_airport_movements(self, aid):
            return {"status": "EMPTY", "records_fetched": 0}

    class FakeAviationStack:
        def fetch_airport_flights(self, aid):
            return {"status": "SKIPPED", "records_fetched": 0,
                    "error": "AVIATIONSTACK_KEY not configured"}

    monkeypatch.setattr(ingestion_module, "Flightradar24Adapter", FakeFR24)
    monkeypatch.setattr(ingestion_module, "AviationStackAdapter", FakeAviationStack)
    monkeypatch.setattr(ingestion_module, "get_restricted_sources", lambda: [])

    summary = ingestion_module.run_ingestion_pipeline(airports=[])

    assert summary["sources_skipped"] == 1
    assert summary["sources_failed"] == 0
    assert summary["sources_empty"] == 5


# --- adapter audit-log failures are logged, not swallowed -----------------

def test_record_failure_logs_when_audit_write_fails(monkeypatch, caplog):
    import src.adapters.base as base_module

    def broken_connection():
        raise RuntimeError("db locked")
    monkeypatch.setattr(base_module, "get_connection", broken_connection)

    adapter = base_module.BaseSourceAdapter(
        source_id="test_source", provider_name="Test", source_type="test",
        licensing="test", supported_airports=["DAM"],
    )
    with caplog.at_level(logging.ERROR, logger="src.adapters.base"):
        adapter.record_failure("DAM", "upstream down")
    assert "Failed to record ingestion failure" in caplog.text


# --- workflow files --------------------------------------------------------

def test_daily_refresh_workflow_shape():
    workflow = (REPO_ROOT / ".github/workflows/daily-refresh.yml").read_text(encoding="utf-8")
    assert "schedule:" in workflow and "cron:" in workflow
    assert "workflow_dispatch:" in workflow
    assert "concurrency:" in workflow
    assert "timeout-minutes:" in workflow
    assert "secrets.AVIATIONSTACK_KEY" in workflow
    assert "scripts/daily_refresh.py" in workflow
    assert "upload-artifact" in workflow
    # Accumulated state is pushed only to the orphan data/daily branch
    # (PR #10 design); data outputs are never committed back to master.
    assert "git push origin HEAD:data/daily" in workflow
    assert "git push origin HEAD:master" not in workflow
    assert "git push --force" not in workflow
    assert "push -f" not in workflow
    assert "contents: read" in workflow
    assert "contents: write" in workflow  # push-state job only


def test_ci_workflow_present():
    workflow = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "pytest" in workflow


def test_runbook_documents_persistence_decision():
    runbook = (REPO_ROOT / "docs/daily-ingestion-runbook.md").read_text(encoding="utf-8")
    assert "AVIATIONSTACK_KEY" in runbook
    assert "artifacts" in runbook
    assert "baseline" in runbook
