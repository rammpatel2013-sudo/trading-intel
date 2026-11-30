"""monday1 #6 (2026-11-22): NYSE+Nasdaq breadth math, put/call fear, CNBC feed parse, Sunday coming week."""
from datetime import date, timedelta

from trading_intel.market import exchange_breadth as xb


def _bars(n, start=100.0, step=0.0, vol=1000, last=None):
    d0 = date(2025, 1, 1)
    out, px = [], start
    for i in range(n):
        px = px + step
        out.append({"date": d0 + timedelta(days=i), "high": px + 1, "low": px - 1, "close": px, "volume": vol})
    if last is not None:
        out[-1].update(close=last, high=last + 1, low=last - 1)
    return out


def test_per_symbol_new_low_and_change():
    b = _bars(260, start=100, last=80)               # flat, then a crash on the last day
    d = b[-1]["date"]
    r = xb.per_symbol(b, [d])[d]
    assert r["lo52"] is True and r["hi52"] is False
    assert round(r["chg"], 2) == -0.20
    assert r["a50"] is False


def test_short_history_not_counted_for_highs_lows():
    b = _bars(100, start=10, step=1)
    d = b[-1]["date"]
    r = xb.per_symbol(b, [d])[d]
    assert "hi52" not in r and r["a50"] is True


def test_aggregate_groups_and_ad_line():
    up = _bars(260, start=50, step=0.1)
    dn = _bars(260, start=100, last=80)
    d = up[-1]["date"]
    rows = {"UP": xb.per_symbol(up, [d]), "DN": xb.per_symbol(dn, [d])}
    agg = xb.aggregate(rows, {"UP": "nyse", "DN": "nasdaq"})
    both = agg["nyse_nasdaq"][d]
    assert both["advancers"] == 1 and both["decliners"] == 1 and both["n_constituents"] == 2
    assert both["new_highs"] == 1 and both["new_lows"] == 1 and both["down4"] == 1
    assert agg["nyse"][d]["advancers"] == 1 and agg["nasdaq"][d]["decliners"] == 1
    line = xb.with_ad_line({d: dict(both)}, 100.0)
    assert line[d]["ad_line"] == 100.0


def test_spike_reads_bounce():
    days = [date(2026, 11, 9) + timedelta(days=i) for i in range(5)]
    lows = [200, 1200, 900, 700, 400]
    n = [5000] * 5
    spx = dict(zip(days, [7000, 6800, 6850, 6900, 6950]))
    r = xb.spike_reads(days, lows, n, spx)
    assert r["spike_day"] == days[1] and r["super_day"] == days[1]
    assert r["bounce"] is True and r["super_bounce"] is True and r["latest_lows"] == 400


def test_spike_reads_no_bounce_when_lows_still_high():
    days = [date(2026, 11, 9) + timedelta(days=i) for i in range(3)]
    r = xb.spike_reads(days, [100, 800, 700], [5000] * 3, dict(zip(days, [7000, 6800, 6700])))
    assert r["spike_day"] == days[1] and r["bounce"] is False and r["super_day"] is None


def test_pc_fear_rank_and_fallback():
    from trading_intel.synthesis.brief_tape import pc_fear

    base = date(2026, 1, 1)
    calm = [(base + timedelta(days=i), 0.55) for i in range(200)]
    hot = calm + [(base + timedelta(days=200 + i), 0.95) for i in range(5)]
    r = pc_fear(hot)
    assert r["ok"] is True and r["rank"] >= 0.9
    assert pc_fear(calm)["ok"] is False
    assert pc_fear([(base, 0.85)])["ok"] is True          # short history -> any day >= 0.80
    assert pc_fear([])["ok"] is None


def test_news_parse_keeps_only_cnbc_turmoil():
    from trading_intel.scheduler.jobs.news_flags import parse

    xml = ("<rss><channel>"
           "<item><title>CNBC Special Report: Markets in Turmoil airs tonight - CNBC</title>"
           "<link>https://x/1</link><pubDate>Mon, 24 Feb 2020 08:00:00 GMT</pubDate></item>"
           "<item><title>Stocks fall - Reuters</title><link>https://x/2</link>"
           "<pubDate>Mon, 24 Feb 2020 08:00:00 GMT</pubDate></item></channel></rss>")
    items = parse(xml)
    assert len(items) == 1 and items[0]["link"] == "https://x/1" and items[0]["when"].year == 2020


def test_coming_week_has_thanksgiving():
    from trading_intel.scheduler.jobs.sunday_edition import coming_week

    lines = coming_week(date(2026, 11, 22))
    text = " ".join(lines)
    assert "Thu Nov 26: market closed" in text
    assert "Fri Nov 27: early close 13:00" in text
    assert any("OpEx" in x or "VIX expiration" in x for x in lines)
