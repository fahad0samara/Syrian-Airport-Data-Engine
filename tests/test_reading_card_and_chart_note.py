"""Pedant checks: the GACA/Flightradar24 warning must sit inside the
'how to read the numbers' card itself (both languages), not only in
the methodology section, and the daily chart note must say plainly
that a column's height is a sum of records — the three kinds shown,
marketing codeshare excluded — not a number of flights.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _card_section(html: str, heading: str) -> str:
    """The <article> card that starts with the given <h2> heading."""
    start = html.index(f"<h2>{heading}</h2>")
    end = html.index("</article>", start)
    return html[start:end]


def test_gaca_warning_inside_arabic_reading_card():
    html = (ROOT / "static/index.html").read_text(encoding="utf-8")
    assert '<html lang="ar" dir="rtl">' in html
    card = _card_section(html, "كيف تقرأ الأرقام؟")
    assert "GACA" in card
    assert "تعيد نشر بيانات Flightradar24" in card
    assert "ليست مصدراً رسمياً مستقلاً" in card
    assert "ليست شاهداً ثانياً" in card


def test_gaca_warning_inside_english_reading_card():
    html = (ROOT / "static/en/index.html").read_text(encoding="utf-8")
    assert '<html lang="en" dir="ltr">' in html
    card = _card_section(html, "How to read the numbers")
    assert "GACA" in card
    assert "republishes Flightradar24" in card
    assert "not an independent official source" in card
    assert "not a second witness" in card


def test_daily_chart_note_column_height_is_records_not_flights():
    js = (ROOT / "static/redesign.js").read_text(encoding="utf-8")
    # English: three kinds named, marketing outside the sum.
    assert ("Each column’s height is the sum of that day’s captured "
            "records in the three kinds shown (commercially observed "
            "+ scheduled only + unconfirmed) — a total of records, "
            "not a number of flights.") in js
    assert "Marketing codeshare listings are not in that sum" in js
    # Arabic: same, explicitly.
    assert ("ارتفاع كل عمود مجموع سجلات ذلك اليوم الملتقطة في الأنواع "
            "الثلاثة المعروضة (مرصودة تجارياً + مجدولة + غير مؤكدة) — "
            "مجموع سجلات، لا عدد رحلات.") in js
    assert "قوائم المشاركة التسويقية ليست داخلة في هذا المجموع" in js


def test_daily_chart_axis_title_counts_records():
    js = (ROOT / "static/redesign.js").read_text(encoding="utf-8")
    css = (ROOT / "static/redesign.css").read_text(encoding="utf-8")
    assert "المحور العمودي: سجلات ملتقطة في اليوم — لا رحلات" in js
    assert ("Vertical axis: captured records per day — not flights"
            in js)
    assert ".chart-y-title{" in css
