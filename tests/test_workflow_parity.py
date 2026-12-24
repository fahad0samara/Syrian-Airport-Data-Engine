"""Byte-for-byte parity between activated and documented workflows.

`docs/workflows/` holds the reviewed reference copy of every workflow
(the agent tooling cannot push `.github/workflows/`, so activation is
a manual copy through the GitHub web UI). That arrangement is only
safe if the two copies can never drift silently: on 2026-12-23 the
activated `monthly-archive.yml` turned out to be a different, older
workflow than the documented one (wrong day, current-month tag,
manifest-only verification) and nothing failed.

So: the two directories must contain exactly the same files, byte
for byte. A failure here is not a test bug to relax -- it means the
activated workflow is not the reviewed one. Fix it by copying the
`docs/workflows/` version over `.github/workflows/` via the browser
(see docs/workflow-parity-and-activation.md), or, if the activated
change was intentional, update the docs copy in the same change.
Never add an exception/allowlist for a drifted file.
"""

import difflib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ACTIVATED_DIR = REPO_ROOT / ".github" / "workflows"
DOCUMENTED_DIR = REPO_ROOT / "docs" / "workflows"
ACTIVATION_DOC = REPO_ROOT / "docs" / "workflow-parity-and-activation.md"
WATCHDOG_DOC = REPO_ROOT / "docs" / "ingestion-watchdog.md"


def _workflow_names(directory: Path) -> set[str]:
    return {
        path.name
        for path in directory.iterdir()
        if path.is_file() and path.suffix in {".yml", ".yaml"}
    }


def test_workflow_file_sets_match_exactly():
    activated = _workflow_names(ACTIVATED_DIR)
    documented = _workflow_names(DOCUMENTED_DIR)
    assert activated == documented, (
        "Workflow file sets drifted: "
        f"only in .github/workflows: {sorted(activated - documented)}, "
        f"only in docs/workflows: {sorted(documented - activated)}. "
        "Every activated workflow needs a reviewed reference copy in "
        "docs/workflows/ and vice versa."
    )


@pytest.mark.parametrize(
    "name", sorted(_workflow_names(ACTIVATED_DIR) | _workflow_names(DOCUMENTED_DIR))
)
def test_workflow_copies_are_byte_identical(name: str):
    activated_path = ACTIVATED_DIR / name
    documented_path = DOCUMENTED_DIR / name
    assert activated_path.is_file(), f"{name} missing from .github/workflows/"
    assert documented_path.is_file(), f"{name} missing from docs/workflows/"

    activated = activated_path.read_bytes()
    documented = documented_path.read_bytes()
    if activated != documented:
        diff = "\n".join(
            list(
                difflib.unified_diff(
                    documented.decode("utf-8").splitlines(),
                    activated.decode("utf-8").splitlines(),
                    fromfile=f"docs/workflows/{name} (reviewed)",
                    tofile=f".github/workflows/{name} (activated)",
                    lineterm="",
                )
            )[:120]
        )
        pytest.fail(
            f"{name} drifted: the activated .github/workflows/ copy is not "
            "the reviewed docs/workflows/ copy. Copy the docs version over "
            "the activated one via the GitHub web UI (see "
            "docs/workflow-parity-and-activation.md); do not relax this "
            f"test.\n{diff}"
        )


def test_activation_doc_embeds_current_monthly_archive_text():
    """The copy-paste text in the activation doc must not drift either."""
    doc = ACTIVATION_DOC.read_text(encoding="utf-8")
    begin = "<!-- BEGIN COPY: monthly-archive.yml -->"
    end = "<!-- END COPY: monthly-archive.yml -->"
    assert begin in doc and end in doc, (
        "docs/workflow-parity-and-activation.md lost its copy-paste "
        "markers for monthly-archive.yml"
    )
    block = doc.split(begin, 1)[1].split(end, 1)[0].strip()
    assert block.startswith("```yaml") and block.endswith("```")
    embedded = block[len("```yaml") : -len("```")].strip("\n") + "\n"
    documented = (DOCUMENTED_DIR / "monthly-archive.yml").read_text(
        encoding="utf-8"
    )
    assert embedded == documented, (
        "The copy-paste monthly-archive.yml text in "
        "docs/workflow-parity-and-activation.md no longer matches "
        "docs/workflows/monthly-archive.yml; regenerate the embedded "
        "block from the docs copy."
    )


def test_watchdog_doc_embeds_current_ingestion_watchdog_text():
    """The copy-paste text in the watchdog doc must not drift either.

    Same guard as monthly-archive above: Fahad activates the
    watchdog by pasting the block in docs/ingestion-watchdog.md
    into .github/workflows/, so that block must stay byte-identical
    to the reviewed docs/workflows/ingestion-watchdog.yml.
    """
    doc = WATCHDOG_DOC.read_text(encoding="utf-8")
    begin = "<!-- BEGIN COPY: ingestion-watchdog.yml -->"
    end = "<!-- END COPY: ingestion-watchdog.yml -->"
    assert begin in doc and end in doc, (
        "docs/ingestion-watchdog.md lost its copy-paste "
        "markers for ingestion-watchdog.yml"
    )
    block = doc.split(begin, 1)[1].split(end, 1)[0].strip()
    assert block.startswith("```yaml") and block.endswith("```")
    embedded = block[len("```yaml") : -len("```")].strip("\n") + "\n"
    documented = (DOCUMENTED_DIR / "ingestion-watchdog.yml").read_text(
        encoding="utf-8"
    )
    assert embedded == documented, (
        "The copy-paste ingestion-watchdog.yml text in "
        "docs/ingestion-watchdog.md no longer matches "
        "docs/workflows/ingestion-watchdog.yml; regenerate the embedded "
        "block from the docs copy."
    )


def test_ingestion_watchdog_is_secret_free_and_writes_no_data():
    """The watchdog must stay a read-only freshness check.

    It exists to alert when a capture never started, so it must
    never gain the power to alter the state it watches: no secrets,
    no contents: write, and its only write is the alert issue.
    """
    documented = (DOCUMENTED_DIR / "ingestion-watchdog.yml").read_text(
        encoding="utf-8"
    )
    assert 'cron: "47 */2 * * *"' in documented
    assert "contents: read" in documented
    assert "issues: write" in documented
    assert "contents: write" not in documented
    assert "secrets." not in documented
    assert "ingestion-watchdog" in documented


def test_workflow_schedules_and_triggers_are_pinned():
    """Semantic guards: parity alone would pass if BOTH copies were
    changed to a wrong schedule. Pin the audited triggers so a
    schedule change is a deliberate, reviewed edit to this test."""
    daily = (DOCUMENTED_DIR / "daily-refresh.yml").read_text(encoding="utf-8")
    assert 'cron: "17 3 * * *"' in daily   # 06:17 Asia/Damascus
    assert 'cron: "17 15 * * *"' in daily  # 18:17 Asia/Damascus
    monthly = (DOCUMENTED_DIR / "monthly-archive.yml").read_text(
        encoding="utf-8")
    assert 'cron: "23 2 1 * *"' in monthly
    ci = (DOCUMENTED_DIR / "ci.yml").read_text(encoding="utf-8")
    assert "pull_request" in ci
    pages = (DOCUMENTED_DIR / "pages.yml").read_text(encoding="utf-8")
    # Pages republishes from the daily capture; it is manual-only so
    # a UI merge alone never deploys against stale state.
    assert "workflow_dispatch" in pages
    assert "schedule:" not in pages


def test_watchdog_doc_status_matches_activation():
    """The doc must not claim 'not activated' while the activated
    workflow file exists (it was activated in 6a9e107)."""
    if (ACTIVATED_DIR / "ingestion-watchdog.yml").is_file():
        doc = WATCHDOG_DOC.read_text(encoding="utf-8")
        assert "غير مفعَّل بعد" not in doc
        assert "مفعَّل" in doc
