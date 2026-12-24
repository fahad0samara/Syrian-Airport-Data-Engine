"""Capture-window rule of the ingestion watchdog (2026-12-24 incident).

The watchdog used to check only the AGE of the `data/daily` head
(14h threshold). On 2026-12-24 the 03:17 UTC capture was dropped,
rescued manually at 10:32 UTC, and the 15:17 UTC evening capture
was dropped too -- but the young head (age ~4h45 at the evening
deadline) meant the age rule would not alert before ~00:32 UTC,
despite a whole capture being lost. The window rule fixes that:
once a capture window (03:17 / 15:17 UTC) plus 1h grace has
passed, the head must carry a push at/after that window's start.

The decision lives in a bash function inside the workflow YAML
(the watchdog deliberately runs no checkout / no project code), so
these tests extract that exact function between its BEGIN/END
markers and execute it -- what is tested is what runs.
"""

import subprocess
import textwrap
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / "docs" / "workflows" / "ingestion-watchdog.yml"
GRACE_SEC = 3600


def _epoch(iso: str) -> int:
    return int(
        datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


def _extract_function() -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    begin = "# BEGIN capture-window-check"
    end = "# END capture-window-check"
    assert begin in text and end in text, (
        "capture-window-check markers missing from the watchdog "
        "workflow; the window rule must stay extractable/testable"
    )
    block = text.split(begin, 1)[1].split(end, 1)[0]
    return textwrap.dedent(block)


@pytest.fixture(scope="module")
def window_status():
    function_src = _extract_function()

    def run(now_iso: str, head_iso: str) -> tuple[int, int]:
        script = (
            function_src
            + f"\ncapture_window_status {_epoch(now_iso)} "
            f"{_epoch(head_iso)} {GRACE_SEC}\n"
        )
        out = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout.split()
        return int(out[0]), int(out[1])

    return run


def test_missed_evening_capture_alerts_despite_young_head(window_status):
    """The 2026-12-24 incident: manual rescue 10:32Z, evening
    capture 15:17Z dropped; first watchdog check after the grace
    deadline (16:47Z) must alert although head age is only ~6h."""
    missed, window = window_status("2026-12-24T16:47:00Z",
                                   "2026-12-24T10:32:21Z")
    assert missed == 1
    assert window == _epoch("2026-12-24T15:17:00Z")


def test_fresh_capture_inside_grace_does_not_alert(window_status):
    """Evening capture landed 15:40Z (inside the 1h grace); the
    16:47Z check must stay silent."""
    missed, _ = window_status("2026-12-24T16:47:00Z",
                              "2026-12-24T15:40:00Z")
    assert missed == 0


def test_check_before_grace_deadline_does_not_alert(window_status):
    """At 15:47Z the evening window's grace (until 16:17Z) has not
    expired, so the previous (morning) window still governs and a
    morning head is fine -- no premature alert."""
    missed, window = window_status("2026-12-24T15:47:00Z",
                                   "2026-12-24T03:40:00Z")
    assert missed == 0
    assert window == _epoch("2026-12-24T03:17:00Z")


def test_manual_rescue_before_window_does_not_mask_next_drop(window_status):
    """A rescue at 14:00Z (before the evening window) must not hide
    a dropped 15:17Z capture."""
    missed, _ = window_status("2026-12-24T16:47:00Z",
                              "2026-12-24T14:00:00Z")
    assert missed == 1


def test_missed_morning_capture_alerts_next_morning(window_status):
    """Morning window missed with only yesterday-evening head:
    04:47Z check alerts."""
    missed, window = window_status("2026-12-25T04:47:00Z",
                                   "2026-12-24T15:40:00Z")
    assert missed == 1
    assert window == _epoch("2026-12-25T03:17:00Z")


def test_healthy_twice_daily_cadence_never_alerts(window_status):
    """Heads landing ~25min after each window keep every 2h check
    (:47) silent across a full day."""
    heads = ["2026-12-24T03:42:00Z", "2026-12-24T15:42:00Z",
             "2026-12-25T03:42:00Z"]
    checks = ["2026-12-24T04:47:00Z", "2026-12-24T06:47:00Z",
              "2026-12-24T14:47:00Z", "2026-12-24T16:47:00Z",
              "2026-12-24T22:47:00Z", "2026-12-25T04:47:00Z"]
    for check in checks:
        head = max(h for h in heads if h <= check)
        missed, _ = window_status(check, head)
        assert missed == 0, f"false alert at {check} with head {head}"


def test_workflow_wires_window_rule_into_stale_decision():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "capture_window_status" in text
    assert "window_missed" in text
    # Age backstop retained.
    assert 'threshold_hours="${THRESHOLD_HOURS:-14}"' in text


def test_data_license_discloses_official_portal_raw():
    lic = (REPO_ROOT / "DATA_LICENSE.md").read_text(encoding="utf-8")
    for name in ("damairport", "alpairport", "qamishliairport",
                 "deirezzorairport", "_official_flights_raw.json"):
        assert name in lic
    # No claim of ownership/licence over that raw.
    assert "ليس مملوكاً للمشروع" in lic


def test_briefing_has_no_dead_monitor_page_references():
    doc = (REPO_ROOT / "docs" / "STAKEHOLDER_BRIEFING_AND_DEMO_PACKAGE.md"
           ).read_text(encoding="utf-8")
    assert "air_traffic_monitor" not in doc
    assert "Air Traffic Monitor" not in doc
