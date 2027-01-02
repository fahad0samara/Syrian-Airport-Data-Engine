"""Print must carry every view, not only the active tab.

The headline counts, history/coverage and methodology warnings live in
separate ``.view`` sections; on screen only ``.view.active`` shows. Without
a print rule a printed/PDF page silently drops the other views, so the
numbers travel without their warnings. This guards the print block in
``static/redesign.css`` (shared by the Arabic and English editions).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "static" / "redesign.css").read_text(encoding="utf-8")


def print_block(css: str) -> str:
    match = re.search(r"@media\s+print\s*\{(.*)\}\s*$", css, re.S)
    return match.group(1) if match else ""


class TestPrintViews(unittest.TestCase):
    def test_print_shows_every_view(self):
        self.assertIn(".view{display:block!important}", print_block(CSS))

    def test_print_hides_navigation_and_filters(self):
        block = print_block(CSS)
        for selector in (".mainnav", ".filters", ".nature-chips"):
            self.assertIn(selector, block)
        self.assertIn("display:none!important", block)

    def test_print_does_not_clip_tables_or_closed_details(self):
        block = print_block(CSS)
        self.assertIn(".table-wrap{overflow:visible}", block)
        self.assertIn("details>*:not(summary){display:block}", block)


if __name__ == "__main__":
    unittest.main()
