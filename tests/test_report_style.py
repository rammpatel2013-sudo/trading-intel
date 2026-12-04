"""report_style (2026-12-04): the one look every Telegram report uses - no scripts, numbers in the HTML."""

from __future__ import annotations

import itertools

from trading_intel import report_style as rs


def test_page_is_self_contained() -> None:
    html = rs.page("T", rs.hero("kick", "Verdict <b>", [("1", "one")], ("calm", "g")),
                   [rs.section("S", "cap", rs.hbars([("A", 2.0, "g", "2"), ("B", None, "r", "–")]))], "foot")
    assert "<script" not in html and "Verdict &lt;b&gt;" in html and 'class="tone g"' in html


def test_empty_section_drops_out() -> None:
    assert rs.section("S", "cap", "") == ""
    assert rs.details("x", "") == ""


def test_big_three_significant_digits() -> None:
    assert rs.big(961_640_000) == "962M"
    assert rs.big(1_234_567) == "1.23M"
    assert rs.big(45_600) == "45.6k"
    assert rs.big(-2_520_000) == "−2.52M"
    assert rs.big(None) == "–"


def test_charts_keep_numbers_and_scale() -> None:
    d = rs.diverge([("SPX", -0.5, ""), ("QQQ", 1.1, "")])
    assert "−0.5%" in d and "+1.1%" in d and 'class="c"' in d
    d2 = rs.diverge([("X", 3.0, "")], texts=["+3 · $1M"])
    assert "+3 · $1M" in d2
    lad = rs.ladder([(7500, "cap", "b"), (7300, "floor", "o")], 7371, [(7291, 7443, "b", "80%")])
    assert "price 7,371" in lad and "80% 7,291 – 7,443" in lad
    assert "7,308" in rs.range_bars([("Daily", 7308, 7476, 7371, "lower third")])
    assert rs.trend_rows([("SPX", [1, 2, 3], "flip 3", "g")]).count("<polyline") == 1


def test_ladder_labels_never_overlap() -> None:
    lad = rs.ladder([(7385, "a", "a"), (7386, "b", "b"), (7387, "c", "o")], 7380)
    import re

    ys = sorted(float(y) for y in re.findall(r'<text class="k" x="178" y="([\d.]+)"', lad))
    assert len(ys) == 3
    assert all(b - a >= 13 for a, b in itertools.pairwise(ys))
