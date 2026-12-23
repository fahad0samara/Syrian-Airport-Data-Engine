"""Persistent AviationStack quota ledger: a re-run must not burn
another 4 requests, scheduled captures stop at 96/month, forced
captures stop at the 100/month hard cap, and a corrupt ledger
fails closed. No network: fetch_with_retry is stubbed and counts
the requests that would have been issued.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from src.adapters.aviationstack import (
    AviationStackAdapter,
    load_quota_ledger,
    quota_ledger_path,
    quota_requests_used,
    save_quota_ledger,
)
from src.config import PROCESSED_DATA_DIR

ROOT = Path(__file__).resolve().parent.parent
# 2026-12-23 is a quota capture day; 03:17 UTC = 06:17 Damascus.
MORNING = datetime(2026, 12, 23, 3, 17, tzinfo=timezone.utc)


def make_adapter(tmp_path, urls):
    adapter = AviationStackAdapter(ledger_path=tmp_path / "ledger.json")
    adapter.api_key = "test-key"
    adapter.save_raw_payload = lambda **kwargs: None
    adapter.record_failure = lambda *a, **k: None

    def fake_fetch(url, timeout=15, max_retries=1):
        urls.append(url)
        return 200, json.dumps({"data": [{"flight": 1}]}).encode(), None

    adapter.fetch_with_retry = fake_fetch
    return adapter


def prefill_ledger(path, count, month="2026-12"):
    reservations = [
        {
            "month": month,
            "capture_date": f"{month}-{(i % 28) + 1:02d}",
            "airport_id": "DAM" if i % 2 == 0 else "ALP",
            "direction": "departures" if i % 4 < 2 else "arrivals",
            "mode": "scheduled",
            "reserved_at": "2026-12-01T00:00:00+00:00",
        }
        for i in range(count)
    ]
    save_quota_ledger(path, {"schema_version": 1, "reservations": reservations})


def used(path, month="2026-12"):
    return quota_requests_used(load_quota_ledger(path), month)


def test_rerun_same_day_burns_no_additional_requests(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, urls)

    for aid in ("DAM", "ALP"):
        res = adapter.fetch_airport_flights(aid, now=MORNING)
        assert res["status"] == "SUCCESS"
    assert len(urls) == 4
    assert used(tmp_path / "ledger.json") == 4

    # Re-run (same morning): every unit already reserved today.
    for aid in ("DAM", "ALP"):
        res = adapter.fetch_airport_flights(aid, now=MORNING)
        assert res["status"] == "SKIPPED"
        assert [d["status"] for d in res["directions"]] == ["SKIPPED", "SKIPPED"]
        assert "already captured" in res["error"]
    assert len(urls) == 4  # still 4, not 8
    assert used(tmp_path / "ledger.json") == 4

    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=tmp_path / "ledger.json")
    assert decision["capture"] is False
    assert "already captured" in decision["reason"]
    assert decision["quota_requests_used"] == 4


def test_partial_capture_resumes_only_missing_units(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, urls)

    adapter.fetch_airport_flights("DAM", now=MORNING)
    assert len(urls) == 2

    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=tmp_path / "ledger.json")
    assert decision["capture"] is True
    assert "remaining 2" in decision["reason"]

    res = adapter.fetch_airport_flights("ALP", now=MORNING)
    assert res["status"] == "SUCCESS"
    assert len(urls) == 4


def test_reservation_is_persisted_before_request_is_issued(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    seen_at_request_time = []
    adapter = AviationStackAdapter(ledger_path=ledger_path)
    adapter.api_key = "test-key"
    adapter.save_raw_payload = lambda **kwargs: None
    adapter.record_failure = lambda *a, **k: None

    def fake_fetch(url, timeout=15, max_retries=1):
        # The reservation for this very request must already be on
        # disk, so a crash after this point cannot re-burn it.
        seen_at_request_time.append(used(ledger_path))
        return 200, json.dumps({"data": []}).encode(), None

    adapter.fetch_with_retry = fake_fetch
    adapter.fetch_airport_flights("DAM", now=MORNING)
    assert seen_at_request_time == [1, 2]


def test_scheduled_capture_stops_at_96_monthly_budget(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    prefill_ledger(ledger_path, 96)
    urls = []
    adapter = make_adapter(tmp_path, urls)

    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=ledger_path)
    assert decision["capture"] is False
    assert "96/96" in decision["reason"]

    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "SKIPPED"
    assert urls == []
    assert used(ledger_path) == 96


def test_fetch_level_cap_is_per_request(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    prefill_ledger(ledger_path, 95)
    urls = []
    adapter = make_adapter(tmp_path, urls)

    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    # First direction takes the last budgeted request (96), the
    # second is refused before any request is issued.
    assert [d["status"] for d in res["directions"]] == ["SUCCESS", "SKIPPED"]
    assert len(urls) == 1
    assert used(ledger_path) == 96


def test_forced_capture_uses_spare_but_stops_at_100(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    prefill_ledger(ledger_path, 96)
    urls = []
    adapter = make_adapter(tmp_path, urls)
    env = {"AVIATIONSTACK_FORCE_CAPTURE": "1"}

    decision = AviationStackAdapter.capture_decision(
        MORNING, env, ledger_path=ledger_path)
    assert decision["capture"] is True
    assert decision["quota_budget"] == 100

    for aid in ("DAM", "ALP"):
        res = adapter.fetch_airport_flights(aid, capture_mode="forced", now=MORNING)
        assert res["status"] == "SUCCESS"
    assert len(urls) == 4
    assert used(ledger_path) == 100

    # Repeated force cannot exceed the free-tier hard cap.
    decision = AviationStackAdapter.capture_decision(
        MORNING, env, ledger_path=ledger_path)
    assert decision["capture"] is False
    assert "100/100" in decision["reason"]
    res = adapter.fetch_airport_flights("DAM", capture_mode="forced", now=MORNING)
    assert res["status"] == "SKIPPED"
    assert len(urls) == 4
    assert used(ledger_path) == 100


def test_forced_recapture_same_day_counts_against_ledger(tmp_path):
    urls = []
    adapter = make_adapter(tmp_path, urls)
    for aid in ("DAM", "ALP"):
        adapter.fetch_airport_flights(aid, now=MORNING)
    assert len(urls) == 4

    res = adapter.fetch_airport_flights("DAM", capture_mode="forced", now=MORNING)
    assert res["status"] == "SUCCESS"
    assert len(urls) == 6
    assert used(tmp_path / "ledger.json") == 6


def test_corrupt_ledger_fails_closed(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    ledger_path.write_text("not json at all", encoding="utf-8")
    urls = []
    adapter = make_adapter(tmp_path, urls)

    decision = AviationStackAdapter.capture_decision(
        MORNING, {}, ledger_path=ledger_path)
    assert decision["capture"] is False
    assert "quota" in decision["reason"]

    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "SKIPPED"
    assert urls == []

    # Well-formed JSON with the wrong shape is equally untrusted.
    ledger_path.write_text(json.dumps({"reservations": [{"month": 12}]}),
                           encoding="utf-8")
    res = adapter.fetch_airport_flights("DAM", now=MORNING)
    assert res["status"] == "SKIPPED"
    assert urls == []


def test_new_month_starts_a_fresh_budget(tmp_path):
    ledger_path = tmp_path / "ledger.json"
    prefill_ledger(ledger_path, 96, month="2026-11")
    urls = []
    adapter = make_adapter(tmp_path, urls)

    december = datetime(2026, 12, 1, 3, 17, tzinfo=timezone.utc)
    res = adapter.fetch_airport_flights("DAM", now=december)
    assert res["status"] == "SUCCESS"
    assert len(urls) == 2
    assert used(ledger_path, "2026-12") == 2
    assert used(ledger_path, "2026-11") == 96


def test_default_ledger_lives_in_persisted_state():
    # data/processed/* is snapshotted into the data/daily state by
    # scripts/data_state.py, so the counter survives CI runners.
    path = quota_ledger_path({})
    assert path == PROCESSED_DATA_DIR / "aviationstack_quota_ledger.json"


def test_fetch_raw_data_cannot_bypass_the_ledger():
    source = (ROOT / "scripts" / "fetch_raw_data.py").read_text(encoding="utf-8")
    assert "api.aviationstack.com" not in source
    assert "AviationStackAdapter" in source
