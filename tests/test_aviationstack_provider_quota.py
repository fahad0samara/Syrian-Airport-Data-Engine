"""Provider-side AviationStack quota handling: HTTP 429 / quota
error objects are a reported SKIPPED (never FAILED, never a red
run) and stop the remaining units that day; pagination truncation
at limit=100 is an explicit warning, never a silent SUCCESS; an
EMPTY page never overwrites the previous raw payload.

No network: fetch_with_retry is stubbed and counts the requests
that would have been issued. Calendar (24 capture days) and the
96/100 quota are untouched by these tests.
"""
import json
from datetime import datetime, timezone

import src.adapters.aviationstack as avs_module
from src.adapters.aviationstack import (
    AviationStackAdapter,
    is_provider_quota_error,
    load_quota_ledger,
    quota_requests_used,
)

# 2026-12-23 and 2026-12-25 are quota capture days; 03:17 UTC is
# 06:17 Asia/Damascus.
MORNING = datetime(2026, 12, 23, 3, 17, tzinfo=timezone.utc)
NEXT_CAPTURE = datetime(2026, 12, 25, 3, 17, tzinfo=timezone.utc)


def make_adapter(tmp_path, responses, urls=None):
    """Adapter with stubbed transport/save/audit. `responses` is a
    list of (status, payload_dict_or_None, error) consumed in order;
    running out raises, so an unexpected extra request fails loudly."""
    adapter = AviationStackAdapter(ledger_path=tmp_path / "ledger.json")
    adapter.api_key = "test-key"
    adapter.saved = []
    adapter.failures = []
    adapter.empties = []
    adapter.save_raw_payload = lambda **kwargs: adapter.saved.append(kwargs)
    adapter.record_failure = lambda *a, **k: adapter.failures.append((a, k))
    adapter.record_empty = lambda *a, **k: adapter.empties.append((a, k))
    queue = list(responses)

    def fake_fetch(url, timeout=15, max_retries=1):
        if urls is not None:
            urls.append(url)
        status, payload, error = queue.pop(0)
        body = json.dumps(payload).encode() if payload is not None else None
        return status, body, error

    adapter.fetch_with_retry = fake_fetch
    return adapter


def ok(n=1, total=None):
    payload = {"data": [{"flight": i} for i in range(n)]}
    if total is not None:
        payload["pagination"] = {
            "limit": 100, "offset": 0, "count": n, "total": total}
    return 200, payload, None


def test_429_first_unit_skips_all_remaining_units_today(tmp_path):
    urls = []
    adapter = make_adapter(
        tmp_path, [(429, None, "HTTP 429: Too Many Requests")], urls)

    results = [adapter.fetch_airport_flights(aid, now=MORNING)
               for aid in ("DAM", "ALP")]

    # Exactly one request issued for the whole day: DAM departures
    # hit the provider quota, the other three units never queried.
    assert len(urls) == 1
    assert [r["status"] for r in results] == ["SKIPPED", "SKIPPED"]
    directions = [d for r in results for d in r["directions"]]
    assert [d["status"] for d in directions] == ["SKIPPED"] * 4
    assert "FAILED" not in [d["status"] for d in directions]
    assert all("quota" in d["error"] for d in directions)
    assert "provider quota/rate limit" in directions[0]["error"]
    assert directions[0]["http_status"] == 429
    assert adapter.failures == []  # no FAILED audit rows either
    assert adapter.saved == []

    # Only the refused request was reserved; the stop is persisted.
    ledger = load_quota_ledger(tmp_path / "ledger.json")
    assert quota_requests_used(ledger, "2026-12") == 1
    assert len(ledger["provider_quota_stops"]) == 1
    assert ledger["provider_quota_stops"][0]["capture_date"] == "2026-12-23"

    # capture_decision and a fresh adapter (re-run) agree: no query.
    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=tmp_path / "ledger.json")
    assert decision["capture"] is False
    assert "provider quota" in decision["reason"]
    rerun_urls = []
    rerun = make_adapter(tmp_path, [], rerun_urls)
    res = rerun.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "SKIPPED" and rerun_urls == []

    # Forced capture does not override a provider quota refusal.
    forced = AviationStackAdapter.capture_decision(
        MORNING, {"AVIATIONSTACK_FORCE_CAPTURE": "1"},
        ledger_path=tmp_path / "ledger.json")
    assert forced["capture"] is False
    assert "provider quota" in forced["reason"]


def test_429_stop_is_day_scoped_next_capture_day_probes_again(tmp_path):
    urls = []
    adapter = make_adapter(
        tmp_path,
        [(429, None, "HTTP 429: Too Many Requests"), ok(2), ok(3)],
        urls)
    adapter.fetch_airport_flights("DAM", now=MORNING)
    assert len(urls) == 1

    # Next capture day: the stop no longer applies (a transient rate
    # limit must not block the month); both directions query.
    res = adapter.fetch_airport_flights("DAM", now=NEXT_CAPTURE)
    assert res["status"] == "SUCCESS"
    assert res["records_fetched"] == 5
    assert len(urls) == 3


def test_quota_error_object_is_skipped_and_stops_day(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, [
        (200, {"error": {"code": 104,
                         "message": "Your monthly usage limit has been reached."}},
         None),
    ], urls)

    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    res_alp = adapter.fetch_airport_flights("ALP", now=MORNING)

    assert len(urls) == 1
    assert res["status"] == "SKIPPED" and res_alp["status"] == "SKIPPED"
    assert "usage limit" in res["directions"][0]["error"]
    assert adapter.failures == []


def test_non_quota_api_error_stays_failed_and_continues(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, [
        (200, {"error": {"code": 101, "message": "invalid access key"}}, None),
        ok(1),
    ], urls)

    res = adapter.fetch_airport_flights("DAM", now=MORNING)

    # A defect (bad key) is FAILED, and arrivals were still attempted.
    assert len(urls) == 2
    assert [d["status"] for d in res["directions"]] == ["FAILED", "SUCCESS"]
    assert len(adapter.failures) == 1
    ledger = load_quota_ledger(tmp_path / "ledger.json")
    assert not ledger.get("provider_quota_stops")


def test_429_after_success_is_skipped_beside_success(tmp_path):
    adapter = make_adapter(tmp_path, [
        ok(2), (429, None, "HTTP 429: Too Many Requests")])

    res = adapter.fetch_airport_flights("DAM", now=MORNING)

    assert res["status"] == "SUCCESS"
    assert [d["status"] for d in res["directions"]] == ["SUCCESS", "SKIPPED"]
    assert any("provider quota" in w for w in res["warnings"])
    assert "provider quota" in res["error"]
    assert adapter.failures == []


def test_quota_error_classifier_is_narrow():
    assert is_provider_quota_error({"code": 104, "message": "x"})
    assert is_provider_quota_error(
        {"code": "usage_limit_reached", "message": "x"})
    assert is_provider_quota_error(
        {"code": 0, "message": "Too many requests, slow down"})
    assert not is_provider_quota_error(
        {"code": 101, "message": "invalid access key"})
    assert not is_provider_quota_error(
        {"code": 105, "message": "function_access_restricted"})
    # Bare "limit" (bad parameter) is a defect, not quota exhaustion.
    assert not is_provider_quota_error(
        {"code": 106, "message": "invalid limit parameter"})


def test_pagination_truncation_is_explicit_warning_not_silent_success(tmp_path):
    adapter = make_adapter(tmp_path, [ok(100, total=137), ok(90, total=90)])

    res = adapter.fetch_airport_flights("DAM", now=MORNING)

    dep, arr = res["directions"]
    assert dep["status"] == "SUCCESS"  # partial page is real data, saved
    assert dep["records_fetched"] == 100
    assert dep["truncated"] is True
    assert "truncated" in dep["warning"]
    assert "pagination.total=137" in dep["warning"]
    assert "37 record(s) missing" in dep["warning"]
    assert dep["error"] == dep["warning"]
    # The warning is persisted with the run and rides the aggregate.
    assert adapter.saved[0]["error_message"] == dep["warning"]
    assert res["truncated"] is True
    assert dep["warning"] in res["warnings"]
    assert dep["warning"] in res["error"]
    # Complete page: no warning noise.
    assert arr["truncated"] is False and arr["warning"] is None
    assert adapter.saved[1]["error_message"] is None


def test_empty_page_preserves_previous_raw_payload(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    previous = raw_dir / "aviationstack_dam_departures_raw.json"
    sentinel = '{"pagination": {"total": 90}, "data": [{"flight": "old"}]}'
    previous.write_text(sentinel, encoding="utf-8")
    monkeypatch.setattr(avs_module, "RAW_DATA_DIR", raw_dir)

    adapter = make_adapter(tmp_path, [ok(0, total=0), ok(0, total=0)])
    res = adapter.fetch_airport_flights("DAM", now=MORNING)

    assert res["status"] == "EMPTY"
    assert [d["status"] for d in res["directions"]] == ["EMPTY", "EMPTY"]
    # Nothing saved over the previous payload, no new raw file for
    # arrivals either; the EMPTY runs are audit-logged instead.
    assert adapter.saved == []
    assert previous.read_text(encoding="utf-8") == sentinel
    assert not (raw_dir / "aviationstack_dam_arrivals_raw.json").exists()
    assert len(adapter.empties) == 2
    assert "preserved" in res["directions"][0]["warning"]
    assert "not overwritten" in res["directions"][0]["warning"]


def test_429_quota_skip_does_not_fail_ingestion_run(tmp_path, monkeypatch):
    """End to end through the ingestion tally: a provider 429 on the
    first unit counts 4 SKIPPED and 0 FAILED, so daily_refresh's
    sources_failed (and thus the run exit code) stays green."""
    import src.ingestion as ingestion_module

    class FakeFR24:
        def fetch_airport_movements(self, aid):
            return {"status": "EMPTY", "records_fetched": 0}

    urls = []
    adapter = make_adapter(
        tmp_path, [(429, None, "HTTP 429: Too Many Requests")], urls)
    adapter.capture_decision = lambda *a, **k: {
        "capture": True, "slot": "morning", "reason": "test"}
    monkeypatch.setattr(ingestion_module, "Flightradar24Adapter", FakeFR24)
    monkeypatch.setattr(
        ingestion_module, "AviationStackAdapter", lambda: adapter)
    monkeypatch.setattr(ingestion_module, "get_restricted_sources", lambda: [])

    summary = ingestion_module.run_ingestion_pipeline(airports=[])

    assert len(urls) == 1  # only the refused request was issued
    assert summary["sources_skipped"] == 4
    assert summary["sources_failed"] == 0
    avs_runs = [r for r in summary["runs"]
                if r["adapter"] == "aviationstack_live"]
    assert [r["status"] for r in avs_runs] == ["SKIPPED"] * 4
    assert all("quota" in r["error"] for r in avs_runs)


def test_malformed_provider_quota_stops_fail_closed(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    ledger_path.write_text(json.dumps({
        "schema_version": 1,
        "reservations": [],
        "provider_quota_stops": [{"capture_date": 20261223}],
    }), encoding="utf-8")
    urls = []
    adapter = make_adapter(tmp_path, [], urls)

    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=ledger_path)
    assert decision["capture"] is False
    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "SKIPPED"
    assert urls == []


def test_quota_classifier_bare_quota_plan_rejection_is_not_quota():
    # A plan/function rejection that merely mentions quota (or a
    # limit) is a defect to surface as FAILED, not exhaustion.
    for message in (
        "quota analytics is not available on your current plan",
        "function_access_restricted: quota feature requires upgrade",
        "your plan does not include monthly limit configuration",
        "invalid request limit parameter",
        "quota",
    ):
        assert not is_provider_quota_error(
            {"code": 105, "message": message}), message
    # Exhaustion language still matches.
    for message in (
        "Your monthly usage limit has been reached.",
        "quota exceeded",
        "You have exceeded your quota for this month",
        "monthly limit reached",
        "rate limit exceeded",
        "Too many requests",
    ):
        assert is_provider_quota_error(
            {"code": 0, "message": message}), message


def test_quota_classifier_status_429_as_string():
    assert is_provider_quota_error({"status": "429"})
    assert is_provider_quota_error({"status": 429})
    assert is_provider_quota_error({"status_code": "429"})
    assert is_provider_quota_error({"code": "429", "message": "x"})
    assert not is_provider_quota_error(
        {"status": "403", "message": "quota feature not in your plan"})


def test_plan_rejection_mentioning_quota_stays_failed(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, [
        (200, {"error": {"code": 105,
                         "message": "quota analytics is not available "
                                    "on your current plan"}}, None),
        ok(1),
    ], urls)
    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert len(urls) == 2  # arrivals still attempted
    assert [d["status"] for d in res["directions"]] == ["FAILED", "SUCCESS"]
    ledger = load_quota_ledger(tmp_path / "ledger.json")
    assert not ledger.get("provider_quota_stops")


def test_status_string_429_error_object_is_skipped_and_stops_day(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, [
        (200, {"error": {"status": "429", "message": "slow down"}}, None),
    ], urls)
    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert len(urls) == 1
    assert [d["status"] for d in res["directions"]] == ["SKIPPED", "SKIPPED"]
    assert adapter.failures == []


def test_empty_warning_is_persisted_via_record_empty(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "aviationstack_dam_departures_raw.json").write_text(
        '{"data": [{"flight": "old"}]}', encoding="utf-8")
    monkeypatch.setattr(avs_module, "RAW_DATA_DIR", raw_dir)
    adapter = make_adapter(tmp_path, [ok(0, total=0), ok(0, total=0)])
    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "EMPTY"
    # The reason reaches record_empty (-> ingestion_runs
    # error_message), identical to the returned warning.
    assert len(adapter.empties) == 2
    for (args, kwargs), direction in zip(adapter.empties, res["directions"]):
        assert kwargs["error_message"] == direction["warning"]
        assert "EMPTY response" in kwargs["error_message"]


def test_base_record_empty_forwards_error_message(tmp_path):
    adapter = AviationStackAdapter(ledger_path=tmp_path / "ledger.json")
    recorded = []
    adapter._record_run = lambda **kwargs: recorded.append(kwargs)
    adapter.record_empty("DAM", direction="departures",
                         error_message="EMPTY: previous payload preserved")
    assert recorded[0]["status"] == "EMPTY"
    assert recorded[0]["error_message"] == \
        "EMPTY: previous payload preserved"
    adapter.record_empty("DAM", direction="arrivals")
    assert recorded[1]["error_message"] is None  # old callers unchanged


def _seed_stop(tmp_path, capture_date):
    from src.adapters.aviationstack import save_quota_ledger
    save_quota_ledger(tmp_path / "ledger.json", {
        "schema_version": 1,
        "reservations": [],
        "provider_quota_stops": [{
            "capture_date": capture_date,
            "reason": "quota: provider quota/rate limit (seeded)",
        }],
    })


def test_second_consecutive_capture_day_stop_escalates(tmp_path):
    # 2026-12-23 and 2026-12-25 are consecutive capture days
    # (24th is a non-capture day): streak 2, explicit escalation.
    _seed_stop(tmp_path, "2026-12-23")
    urls = []
    adapter = make_adapter(
        tmp_path, [(429, None, "HTTP 429: Too Many Requests")], urls)
    res = adapter.fetch_airport_flights("DAM", now=NEXT_CAPTURE)

    assert res["status"] == "SKIPPED"
    assert res["provider_quota_stop_streak"] == 2
    assert any("ESCALATION:" in w and "2 consecutive capture days" in w
               for w in res["warnings"])
    assert "ESCALATION:" in res["error"]
    assert adapter.failures == []  # still SKIPPED, never FAILED

    ledger = load_quota_ledger(tmp_path / "ledger.json")
    assert ledger["provider_quota_stop_streak"]["count"] == 2
    assert ledger["provider_quota_stop_streak"]["dates"] == [
        "2026-12-23", "2026-12-25"]
    assert ledger["provider_quota_stops"][-1]["consecutive_stop_days"] == 2

    # Re-run decision the same day carries the escalation too.
    decision = AviationStackAdapter.capture_decision(
        NEXT_CAPTURE, {}, ledger_path=tmp_path / "ledger.json")
    assert decision["capture"] is False
    assert decision["provider_quota_stop_streak"] == 2
    assert "ESCALATION:" in decision["reason"]


def test_stop_after_gap_resets_streak_without_escalation(tmp_path):
    # A stop 5 days earlier means capture days passed without a
    # stop in between: streak resets to 1, no escalation.
    _seed_stop(tmp_path, "2026-12-20")
    adapter = make_adapter(
        tmp_path, [(429, None, "HTTP 429: Too Many Requests")])
    res = adapter.fetch_airport_flights("DAM", now=NEXT_CAPTURE)
    assert res["provider_quota_stop_streak"] == 1
    assert "ESCALATION:" not in (res["error"] or "")
    ledger = load_quota_ledger(tmp_path / "ledger.json")
    assert ledger["provider_quota_stop_streak"]["count"] == 1
