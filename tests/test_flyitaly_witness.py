"""FlyItalyADSB Damascus witness: partial sample, honest labels.

Pins the verified 2027-01-02 nightly file (generated 02:37 UTC):
OSDI departures [10,7,8,8,9,7,16]=65, arrivals [10,7,4,4,3,3,12]=43
for 2026-12-26..2027-01-01, OSAP/OSLK absent, controls OJAI 712/709
and LTFM 4303/4098.  No combined total, no coverage percentage,
arrivals flagged under-observed, CC BY-SA file kept separate.
"""
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from flyitaly_witness import (  # noqa: E402
    WitnessError, already_fetched_today, build_witness, refresh,
    write_witness,
)

DAYS = ["2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29",
        "2026-12-30", "2026-12-31", "2027-01-01"]


def payload():
    return {
        "version": 1,
        "generated": 1798857421,  # 2027-01-02T02:37:01Z
        "days": list(DAYS),
        "method": {"ground_km": 6.0, "low_km": 15.0, "low_agl_ft": 2500,
                   "source": "flyitalyadsb globe_history traces; "
                             "airports: OurAirports (public domain)"},
        "airports": {
            "OSDI": {"name": "Damascus International Airport", "iata": "DAM",
                     "country": "SY",
                     "dep": [10, 7, 8, 8, 9, 7, 16],
                     "arr": [10, 7, 4, 4, 3, 3, 12]},
            "OJAI": {"iata": "AMM", "country": "JO",
                     "dep": [107, 103, 96, 102, 96, 110, 98],
                     "arr": [109, 102, 98, 100, 98, 100, 102]},
            "LTFM": {"iata": "IST", "country": "TR",
                     "dep": [635, 584, 603, 597, 625, 628, 631],
                     "arr": [676, 641, 609, 569, 579, 512, 512]},
        },
    }


NOW = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)


def test_verified_sample_numbers_and_labels():
    w = build_witness(payload(), fetched_at=NOW)
    assert w["generated_at"] == "2027-01-02T02:37:01Z"
    assert w["period"] == {"start": "2026-12-26", "end": "2027-01-01",
                           "days": DAYS}
    assert w["departures_observed_sample"] == 65
    assert w["arrivals_observed_sample"] == 43
    assert [d["departures_observed_sample"] for d in w["daily"]] == \
        [10, 7, 8, 8, 9, 7, 16]
    assert [d["arrivals_observed_sample"] for d in w["daily"]] == \
        [10, 7, 4, 4, 3, 3, 12]
    assert w["arrivals_under_observed"] is True
    assert w["kind"] == "partial_observed_sample_not_airport_total"
    # No headline total and no coverage percentage, anywhere.
    text = json.dumps(w)
    for banned in ("total_movements", "coverage_percent", "coverage_rate",
                   "108"):
        assert banned not in text
    assert w["positive_controls_same_file"] == {
        "OJAI": {"departures_observed_sample": 712,
                 "arrivals_observed_sample": 709},
        "LTFM": {"departures_observed_sample": 4303,
                 "arrivals_observed_sample": 4098},
    }


def test_aleppo_latakia_no_witness_not_zero():
    w = build_witness(payload(), fetched_at=NOW)
    by_icao = {a["icao"]: a for a in w["no_witness_airports"]}
    assert by_icao["OSAP"]["status"] == "no_witness_yet"
    assert by_icao["OSLK"]["status"] == "no_witness_yet"
    assert "not zero" in by_icao["OSAP"]["note_en"]
    assert "لا شاهد مستقل" in by_icao["OSLK"]["note_ar"]


def test_missing_osdi_or_dead_control_refuses_to_publish():
    p = payload()
    del p["airports"]["OSDI"]
    with pytest.raises(WitnessError):
        build_witness(p, fetched_at=NOW)
    p = payload()
    p["airports"]["OJAI"]["dep"] = [0] * 7
    with pytest.raises(WitnessError):
        build_witness(p, fetched_at=NOW)
    p = payload()
    p["airports"]["OSDI"]["arr"] = [10, 7, 4]
    with pytest.raises(WitnessError):
        build_witness(p, fetched_at=NOW)


def test_license_separation_in_file_and_docs():
    w = build_witness(payload(), fetched_at=NOW)
    assert w["source"]["license"] == "CC BY-SA 4.0"
    assert w["source"]["attribution"] == \
        "Flight data: FlyItalyADSB (flyitalyadsb.com), CC BY-SA 4.0"
    assert "separate from this project's CC BY 4.0" in w["license_notice"]
    license_doc = (ROOT / "DATA_LICENSE.md").read_text(encoding="utf-8")
    assert "FlyItalyADSB" in license_doc and "CC BY-SA 4.0" in license_doc
    assert "لا تختلط" in license_doc


def test_daily_archive_and_one_call_per_day(tmp_path):
    assert refresh(tmp_path, now=NOW, payload=payload()) == "fetched"
    latest = tmp_path / "flyitaly_damascus_witness.json"
    archive = tmp_path / "flyitaly_archive_2027-01-02.json"
    assert latest.is_file() and archive.is_file()
    assert json.loads(latest.read_text()) == json.loads(archive.read_text())
    assert already_fetched_today(tmp_path, now=NOW)
    # Second run the same day without a payload must not fetch.
    assert refresh(tmp_path, now=NOW) == "skipped"


def test_seeded_witness_file_matches_verified_snapshot():
    seeded = json.loads(
        (ROOT / "data/processed/flyitaly_damascus_witness.json")
        .read_text(encoding="utf-8"))
    assert seeded["generated_at"] == "2027-01-02T02:37:01Z"
    assert seeded["departures_observed_sample"] == 65
    assert seeded["arrivals_observed_sample"] == 43
    assert seeded["period"]["start"] == "2026-12-26"
    assert seeded["period"]["end"] == "2027-01-01"
    archive = ROOT / "data/processed/flyitaly_archive_2027-01-02.json"
    assert json.loads(archive.read_text(encoding="utf-8")) == seeded


def test_panel_both_languages_and_export_wiring():
    ar = (ROOT / "static/index.html").read_text(encoding="utf-8")
    en = (ROOT / "static/en/index.html").read_text(encoding="utf-8")
    for html in (ar, en):
        assert 'id="flyitaly-witness"' in html
        assert "65" in html and "43" in html
        assert "CC BY-SA 4.0" in html
        assert "/api/witness/flyitaly-damascus" in html
    assert "لا شاهد مستقل لهما بعد" in ar
    assert "الوصول ناقص الرصد" in ar
    assert "no independent witness for either yet" in en
    assert "under-observed" in en
    from export_static_site import DOWNLOAD_FILES, export_urls
    assert "/api/witness/flyitaly-damascus" in export_urls()
    assert DOWNLOAD_FILES["/api/witness/flyitaly-damascus"] == \
        "downloads/flyitaly_damascus_witness.json"
    js = (ROOT / "static/redesign.js").read_text(encoding="utf-8")
    assert "loadFlyItalyWitness" in js
    assert "/api/witness/flyitaly-damascus" in js


def test_api_endpoint_serves_witness():
    from fastapi.testclient import TestClient
    from src.api import app
    resp = TestClient(app).get("/api/witness/flyitaly-damascus")
    assert resp.status_code == 200
    body = resp.json()
    assert body["departures_observed_sample"] == 65
    assert body["arrivals_observed_sample"] == 43
    assert body["source"]["license"] == "CC BY-SA 4.0"
