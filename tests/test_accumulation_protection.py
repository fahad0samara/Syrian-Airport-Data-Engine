"""Accumulation-protection workflows (runbook section 9).

The documented copies in docs/workflows/ are what gets copied into
.github/workflows/ via the browser, so these tests pin their shape:
twice-daily capture, deduplicated failure-alert issue that closes on
recovery, and the idempotent monthly Release archive.  Split
privileges must hold: alert jobs get issues:write only, the archive
job contents:write only, and nothing force-pushes.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DAILY = (REPO_ROOT / "docs/workflows/daily-refresh.yml").read_text(encoding="utf-8")
ARCHIVE = (REPO_ROOT / "docs/workflows/monthly-archive.yml").read_text(encoding="utf-8")
RUNBOOK = (REPO_ROOT / "docs/daily-ingestion-runbook.md").read_text(encoding="utf-8")


def test_twice_daily_capture_crons():
    # 06:17 and 18:17 Asia/Damascus (UTC+3 year-round).
    assert 'cron: "17 3 * * *"' in DAILY
    assert 'cron: "17 15 * * *"' in DAILY
    assert "Asia/Damascus" in DAILY
    # Quota consequence of doubling is documented, not silent.
    assert "Quota" in DAILY


def test_failure_alert_issue_deduplicated_and_loud():
    assert "report-failure:" in DAILY
    assert "ingestion-alert" in DAILY
    assert "gh issue create" in DAILY
    assert "gh issue comment" in DAILY  # repeat failures comment, not spam
    assert "issues: write" in DAILY
    # Failure is never masked: the alert job still fails the run.
    assert "::error::Daily refresh failed" in DAILY


def test_alert_closes_on_healthy_run():
    assert "alert-resolved:" in DAILY
    assert "gh issue close" in DAILY
    assert "publish_completed == 'true'" in DAILY
    assert "push-state.result == 'success'" in DAILY


def test_alert_jobs_hold_no_secret_and_no_contents_write():
    for job in ("report-failure:", "alert-resolved:"):
        block = DAILY.split(job, 1)[1].split("\n  alert-resolved:", 1)[0]
        assert "secrets." not in block
        assert "contents: write" not in block


def test_monthly_archive_workflow_shape():
    # Day 1 at 02:23 UTC: before the 03:17 UTC daily refresh, so the
    # archive holds only the previous month's captures (04:23 raced
    # the new month's first capture into the previous month's tag).
    assert 'cron: "23 2 1 * *"' in ARCHIVE
    assert "workflow_dispatch:" in ARCHIVE
    # Previous-month computation must not use `date -d 'last month'`
    # (wrong on the 29th-31st) and the current/future month is
    # rejected so its tag can never be reserved mid-month.
    assert "date -u -d 'last month'" not in ARCHIVE
    assert "-1 day" in ARCHIVE
    assert "current or a future month" in ARCHIVE
    assert "data-$month" in ARCHIVE or 'data-${{ steps.target.outputs.month }}' in ARCHIVE
    assert "gh release create" in ARCHIVE
    assert "sha256sum" in ARCHIVE
    # State is verified before packing, never archived blind.
    assert "scripts/data_state.py verify" in ARCHIVE
    # Idempotent: an existing release is left untouched.
    assert "gh release view" in ARCHIVE
    assert "exists" in ARCHIVE
    # No branch pushes, no pruning, no force, from the archive job.
    assert "git push" not in ARCHIVE
    assert "--force" not in ARCHIVE
    assert "secrets." not in ARCHIVE


def test_no_force_push_anywhere():
    assert "git push --force" not in DAILY
    assert "push -f" not in DAILY


def test_runbook_documents_protection_and_local_copy():
    assert "ingestion-alert" in RUNBOOK
    assert "18:17" in RUNBOOK
    assert "monthly-archive" in RUNBOOK
    assert "Get-FileHash" in RUNBOOK  # Fahad's off-GitHub copy check
