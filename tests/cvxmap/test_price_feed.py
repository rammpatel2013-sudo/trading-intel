"""D18 price owner (2026-12-12): pure parts of scripts/cvxmap/price_feed.py."""

from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("price_feed", ROOT / "scripts" / "cvxmap" / "price_feed.py")
PF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PF)


def test_phase_fast_slow_idle():
    assert PF.phase(datetime(2026, 12, 11, 10, 0)) == "fast"          # Friday RTH
    assert PF.phase(datetime(2026, 12, 11, 4, 0)) == "fast"           # pre-market starts 04:00
    assert PF.phase(datetime(2026, 12, 11, 2, 0)) == "slow"           # only futures
    assert PF.phase(datetime(2026, 12, 11, 17, 30)) == "fast"         # after-hours to 20:00
    assert PF.phase(datetime(2026, 12, 11, 20, 30)) == "idle"         # Friday night: futures shut
    assert PF.phase(datetime(2026, 12, 12, 12, 0)) == "idle"          # Saturday
    assert PF.phase(datetime(2026, 12, 13, 18, 30)) == "slow"         # Sunday night open
    assert PF.phase(datetime(2026, 12, 14, 17, 30)) == "fast"         # Monday after-hours


def test_minute_bars_roll_on_the_minute():
    mb = PF.MinuteBars()
    assert mb.add("SPY", datetime(2026, 12, 11, 10, 0, 1), 600.0) == []
    assert mb.add("SPY", datetime(2026, 12, 11, 10, 0, 30), 601.0) == []
    assert mb.add("SPY", datetime(2026, 12, 11, 10, 0, 59), 599.5) == []
    done = mb.add("SPY", datetime(2026, 12, 11, 10, 1, 1), 600.2)
    assert done == [("SPY", datetime(2026, 12, 11, 10, 0), 600.0, 601.0, 599.5, 599.5)]


def test_age_log_rolls_per_minute_with_median_and_max():
    al = PF.AgeLog()
    assert al.roll(datetime(2026, 12, 11, 10, 0, 0)) == []
    al.add("schwab", "SPX", 1.0, True)
    al.add("schwab", "SPX", 3.0, True)
    al.add("schwab", "SPX", 2.0, True)
    al.add("cvforge", "SPX", None, False)
    assert al.roll(datetime(2026, 12, 11, 10, 0, 30)) == []
    rows = {r["source"]: r for r in al.roll(datetime(2026, 12, 11, 10, 1, 0))}
    assert rows["schwab"]["n_ok"] == 3 and rows["schwab"]["age_med"] == 2.0 and rows["schwab"]["age_max"] == 3.0
    assert rows["cvforge"]["n_err"] == 1 and rows["cvforge"]["age_med"] is None
    assert rows["schwab"]["ts"] == datetime(2026, 12, 11, 10, 0)


def test_iso_epoch_and_keys():
    assert PF.iso_epoch("1970-01-01T00:00:10+00:00") == 10.0
    assert PF.iso_epoch(None) is None and PF.iso_epoch("junk") is None
    assert PF.schwab_key("SPX") == "$SPX" and PF.schwab_key("SPY") == "SPY"


def test_sym_block_has_every_name():
    live = {"px": None, "src": None, "age": None, "fresh": False}
    b = PF.sym_block("SPY", live, None, 600.0, None, {})
    assert b["header"]["name"] == "last_close" and b["last_close"] == 600.0
    for k in ("live", "calculated_live", "todays_close", "open", "rth_high", "night_low", "day_high", "pre_low"):
        assert k in b


def test_the_last_bar_of_an_index_is_saved_after_the_bell():
    """12/21 and 12/22: SPX / NDX lost their 15:59 bar, because no 16:00 price ever came to close it."""
    mb = PF.MinuteBars()
    mb.add("SPX", datetime(2026, 12, 22, 15, 59, 58), 7316.91)
    assert mb.flush(datetime(2026, 12, 22, 15, 59, 59)) == []
    assert mb.flush(datetime(2026, 12, 22, 16, 0, 1)) == [("SPX", datetime(2026, 12, 22, 15, 59), 7316.91, 7316.91, 7316.91, 7316.91)]
    assert mb.flush(datetime(2026, 12, 22, 16, 0, 3)) == []
