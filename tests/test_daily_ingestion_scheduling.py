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

    # 4 official portals + 5 Flightradar24 airports. AviationStack is
    # not queried by fetch_all at all (ingestion pipeline only), so
    # nothing is skipped here.
    assert summary["sources_failed"] == 9
    assert summary["sources_succeeded"] == 0
    assert summary["sources_skipped"] == 0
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


def test_fetch_all_never_queries_aviationstack(monkeypatch, no_save):
    """Quota guard: fetch_all must not re-ask AviationStack questions.

    The ingestion pipeline is the sole AviationStack querier (one
    request per airport/direction); a second fetch here previously
    burned 12 requests per run for 10 answers.
    """
    seen_urls = []
    def handler(url):
        seen_urls.append(url)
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

    assert not any("aviationstack" in url for url in seen_urls)
    assert summary["sources_skipped"] == 0
    assert summary["sources_failed"] == 0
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
        api_key = ""
        supported_airports = ["DAM", "ALP"]

        def capture_decision(self):
            return {"capture": True, "slot": "morning", "reason": "test"}

        def fetch_airport_flights(self, aid, capture_mode="scheduled"):
            raise AssertionError("must not query AviationStack without a key")

    monkeypatch.setattr(ingestion_module, "Flightradar24Adapter", FakeFR24)
    monkeypatch.setattr(ingestion_module, "AviationStackAdapter", FakeAviationStack)
    monkeypatch.setattr(ingestion_module, "get_restricted_sources", lambda: [])

    summary = ingestion_module.run_ingestion_pipeline(airports=[])

    # Skipped exactly once for the whole source, not once per airport.
    assert summary["sources_skipped"] == 1
    assert summary["sources_failed"] == 0
    assert summary["sources_empty"] == 5


def test_ingestion_queries_aviationstack_once_per_airport_direction(monkeypatch):
    """Morning capture day with a key: DAM+ALP only (4 requests),
    each direction counted as a source unit."""
    class FakeFR24:
        def fetch_airport_movements(self, aid):
            return {"status": "EMPTY", "records_fetched": 0}

    queried = []

    class FakeAviationStack:
        api_key = "test-key"
        supported_airports = ["DAM", "ALP"]

        def capture_decision(self):
            return {"capture": True, "slot": "morning", "reason": "test"}

        def fetch_airport_flights(self, aid, capture_mode="scheduled"):
            queried.append(aid)
            return {
                "status": "SUCCESS",
                "airport_id": aid,
                "records_fetched": 3,
                "directions": [
                    {"direction": "departures", "airport_id": aid,
                     "status": "SUCCESS", "records_fetched": 3, "error": None},
                    {"direction": "arrivals", "airport_id": aid,
                     "status": "EMPTY", "records_fetched": 0, "error": None},
                ],
                "error": None,
            }

    monkeypatch.setattr(ingestion_module, "Flightradar24Adapter", FakeFR24)
    monkeypatch.setattr(ingestion_module, "AviationStackAdapter", FakeAviationStack)
    monkeypatch.setattr(ingestion_module, "get_restricted_sources", lambda: [])

    summary = ingestion_module.run_ingestion_pipeline(airports=[])

    assert queried == ["DAM", "ALP"]
    # 2 departure units succeeded; 5 FR24 + 2 arrival units empty.
    assert summary["sources_succeeded"] == 2
    assert summary["sources_empty"] == 7
    assert summary["sources_skipped"] == 0
    assert summary["sources_failed"] == 0
    assert summary["total_records_fetched"] == 6
    avs_runs = [r for r in summary["runs"] if r["adapter"] == "aviationstack_live"]
    assert len(avs_runs) == 4


def test_aviationstack_adapter_counts_each_direction(monkeypatch, tmp_path):
    """Adapter: 2 requests per airport; a provider 429 is a reported
    SKIPPED (quota), a 200-with-error-object is FAILED, never EMPTY,
    and an EMPTY page never overwrites the previous raw payload."""
    from src.adapters.aviationstack import AviationStackAdapter

    adapter = AviationStackAdapter(ledger_path=tmp_path / "ledger1.json")
    adapter.api_key = "test-key"
    saved = []
    monkeypatch.setattr(
        adapter, "save_raw_payload",
        lambda **kwargs: saved.append(kwargs["filename"]))
    monkeypatch.setattr(adapter, "record_failure", lambda *a, **k: None)

    responses = iter([
        (200, json.dumps({"data": [{"flight": 1}, {"flight": 2}]}).encode(), None),
        (429, None, "HTTP 429: Too Many Requests"),
    ])
    urls = []
    def fake_fetch(url, timeout=15, max_retries=2):
        urls.append(url)
        return next(responses)
    monkeypatch.setattr(adapter, "fetch_with_retry", fake_fetch)

    res = adapter.fetch_airport_flights("DAM")

    assert len(urls) == 2
    assert "dep_iata=DAM" in urls[0] and "arr_iata=DAM" in urls[1]
    assert res["status"] == "SUCCESS"  # aggregate: one direction delivered
    assert res["records_fetched"] == 2
    # Provider quota refusal is SKIPPED with an explicit quota
    # reason, not FAILED (no red run for free-tier exhaustion).
    assert [d["status"] for d in res["directions"]] == ["SUCCESS", "SKIPPED"]
    assert "quota" in res["directions"][1]["error"]
    assert saved == ["aviationstack_dam_departures_raw.json"]

    # 200 with a non-quota API error object: FAILED, raw file
    # untouched. Fresh adapter/ledger: the 429 above stopped the
    # remaining units today on the first adapter.
    adapter = AviationStackAdapter(ledger_path=tmp_path / "ledger2.json")
    adapter.api_key = "test-key"
    saved.clear()
    monkeypatch.setattr(
        adapter, "save_raw_payload",
        lambda **kwargs: saved.append(kwargs["filename"]))
    monkeypatch.setattr(adapter, "record_failure", lambda *a, **k: None)
    monkeypatch.setattr(adapter, "record_empty", lambda *a, **k: None)
    responses = iter([
        (200, json.dumps({"error": {"code": 101,
                                     "message": "invalid access key"}}).encode(), None),
        (200, json.dumps({"data": []}).encode(), None),
    ])
    monkeypatch.setattr(adapter, "fetch_with_retry",
                        lambda url, timeout=15, max_retries=2: next(responses))
    res = adapter.fetch_airport_flights("ALP")
    assert [d["status"] for d in res["directions"]] == ["FAILED", "EMPTY"]
    assert res["status"] == "FAILED"
    assert "invalid access key" in res["error"]
    # EMPTY preserves the previous raw payload: nothing was saved.
    assert saved == []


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


def test_ingestion_evening_skips_aviationstack_for_quota(monkeypatch):
    """Evening run: SKIPPED once with quota reason, no query, no failure."""
    class FakeFR24:
        def fetch_airport_movements(self, aid):
            return {"status": "EMPTY", "records_fetched": 0}

    class FakeAviationStack:
        api_key = "test-key"
        supported_airports = ["DAM", "ALP"]

        def capture_decision(self):
            return {"capture": False, "slot": "evening",
                    "reason": "quota: evening capture does not query AviationStack"}

        def fetch_airport_flights(self, aid, capture_mode="scheduled"):
            raise AssertionError("evening run must not query AviationStack")

    monkeypatch.setattr(ingestion_module, "Flightradar24Adapter", FakeFR24)
    monkeypatch.setattr(ingestion_module, "AviationStackAdapter", FakeAviationStack)
    monkeypatch.setattr(ingestion_module, "get_restricted_sources", lambda: [])

    summary = ingestion_module.run_ingestion_pipeline(airports=[])

    assert summary["sources_skipped"] == 1
    assert summary["sources_failed"] == 0
    avs = [r for r in summary["runs"] if r["adapter"] == "aviationstack_live"]
    assert len(avs) == 1 and avs[0]["status"] == "SKIPPED"
    assert "quota" in avs[0]["error"] and avs[0]["capture_slot"] == "evening"


def test_aviationstack_quota_calendar_fits_free_tier():
    """4 requests/capture x 24 capture days = 96 <= 100/month, every
    month length; capture days include the 1st and the last day."""
    from src.adapters.aviationstack import AviationStackAdapter

    assert AviationStackAdapter.CAPTURE_AIRPORTS == ["DAM", "ALP"]
    assert AviationStackAdapter.MONTHLY_REQUEST_BUDGET == 96
    for days_in_month in (28, 29, 30, 31):
        capture = [d for d in range(1, days_in_month + 1)
                   if AviationStackAdapter.is_quota_capture_day(d, days_in_month)]
        assert len(capture) == 24
        assert capture[0] == 1 and capture[-1] == days_in_month


def test_aviationstack_capture_decision_slots(tmp_path):
    from datetime import datetime, timezone
    from src.adapters.aviationstack import AviationStackAdapter

    # Empty quota ledger: decision is driven by slot/calendar only.
    env = {"AVIATIONSTACK_QUOTA_LEDGER_PATH": str(tmp_path / "ledger.json")}
    morning = datetime(2026, 12, 23, 3, 17, tzinfo=timezone.utc)
    evening = datetime(2026, 12, 23, 15, 17, tzinfo=timezone.utc)
    # 2026-12-23 is a capture day (24 of 31 spread evenly).
    assert AviationStackAdapter.capture_decision(morning, env)["capture"] is True
    dec = AviationStackAdapter.capture_decision(evening, env)
    assert dec["capture"] is False and "quota" in dec["reason"]
    # Explicit slot env overrides the clock.
    assert AviationStackAdapter.capture_decision(
        morning, {**env, "AVIATIONSTACK_CAPTURE_SLOT": "evening"})["capture"] is False
    # Non-capture morning (2026-12-24) skips for quota.
    dec = AviationStackAdapter.capture_decision(
        datetime(2026, 12, 24, 3, 17, tzinfo=timezone.utc), env)
    assert dec["capture"] is False and "quota" in dec["reason"]
    # Forced manual capture overrides slot and calendar.
    assert AviationStackAdapter.capture_decision(
        evening, {**env, "AVIATIONSTACK_FORCE_CAPTURE": "1"})["capture"] is True


def test_aviationstack_adapter_refuses_out_of_scope_airport():
    from src.adapters.aviationstack import AviationStackAdapter

    adapter = AviationStackAdapter()
    adapter.api_key = "test-key"
    res = adapter.fetch_airport_flights("LTK")
    assert res["status"] == "SKIPPED" and "quota" in res["message"]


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
