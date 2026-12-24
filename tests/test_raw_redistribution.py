"""Raw commercial payloads must not return to the public master tree."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"


def test_no_fr24_or_aviationstack_raw_payloads_in_public_tree():
    offenders = [
        p.relative_to(ROOT).as_posix()
        for p in RAW.rglob("*_raw.json")
        if "flightradar24" in p.name or "aviationstack" in p.name
    ]
    assert offenders == []


def test_gitignore_and_history_disclosure_present():
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/raw/*flightradar24*_raw.json" in gitignore
    assert "data/raw/*aviationstack*_raw.json" in gitignore
    license_text = (ROOT / "DATA_LICENSE.md").read_text(encoding="utf-8")
    assert "تاريخ git" in license_text
    assert "غير نظيف" in license_text
