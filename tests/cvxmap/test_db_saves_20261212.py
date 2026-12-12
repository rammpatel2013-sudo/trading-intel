"""2026-12-12: nothing the live feeds compute is thrown away - od_near (minute file + 15-min od_chain_snap rows) and
sd_live (sd_levels rows every minute)."""
import datetime as dt
import gzip
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import od_near  # noqa: E402
import sd_live  # noqa: E402

from trading_intel.memory.models import Base, OdChainSnap, SdLevel  # noqa: E402

BOOK = {"SPX": {"spot": 7000.0, "rows": [
    {"e": "2026-12-14", "k": 7000.0, "root": "SPXW", "fam": "PM", "cOI": 100, "pOI": 200, "cV": 5, "pV": 7, "cIV": 0.12,
     "pIV": 0.13, "cG": 0.01, "pG": 0.01, "cM": 10.5, "pM": 11.0},
    {"e": "2026-12-18", "k": 7000.0, "root": "SPX", "fam": "AM", "cOI": 50, "pOI": 60, "cIV": 0.14, "pIV": 0.15}]},
    "SPY": {"spot": 700.0, "rows": [{"e": "2026-12-14", "k": 700.0, "root": "SPY", "cOI": 1, "pOI": 2}]},
    "QQQ": {"error": "x", "rows": []}}


def _session():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[OdChainSnap.__table__, SdLevel.__table__])
    return Session(eng)


def test_minute_archive_appends_and_keeps_every_pass(tmp_path):
    t1, t2 = dt.datetime(2026, 12, 14, 10, 0, 5), dt.datetime(2026, 12, 14, 10, 1, 4)
    p = od_near.archive_pass(BOOK, t1, tmp_path)
    od_near.archive_pass(BOOK, t2, tmp_path)
    lines = gzip.open(p, "rt").read().splitlines()
    assert p.name == "20261214.ndjson.gz" and len(lines) == 2
    first = json.loads(lines[0])
    assert first["ts"].startswith("2026-12-14T10:00") and len(first["SPX"]["rows"]) == 2 and first["QQQ"]["rows"] == []


def test_snapshot_rows_keep_am_and_pm_apart_and_insert_once():
    rows = od_near.snap_rows(BOOK, dt.datetime(2026, 12, 14, 10, 15, 7))
    assert len(rows) == 3
    spx = [r for r in rows if r["symbol"] == "SPX"]
    assert {r["root"] for r in spx} == {"SPX", "SPXW"} and all(r["ts"] == dt.datetime(2026, 12, 14, 10, 15) for r in rows)
    with _session() as s:
        assert od_near.write_snap(s, rows) == 3
        od_near.write_snap(s, rows)                       # same slot again: skipped, never doubled
        got = s.execute(select(OdChainSnap)).scalars().all()
        assert len(got) == 3
        r = next(x for x in got if x.root == "SPXW")
        assert (r.call_oi, r.put_oi, r.call_vol, r.put_iv, r.call_mid) == (100, 200, 5, 0.13, 10.5)


def test_sd_levels_rows_from_a_pass():
    res = {"generated": "2026-12-14T10:15:42-05:00", "books": {"SPX": {
        "spot": 7000.0,
        "0dte": {"gamma_flip": {"price": 6990.0, "edge": False}, "flip_zone": True, "vanna_zero": {"price": 7040.0, "edge": True},
                 "max_gamma": {"max_pos": 7000.0, "max_neg": 6950.0, "max_abs": 7000.0}, "gex_at_spot_bn": 0.5, "em": 40.0,
                 "iv_h": 0.12, "sessions": 0.4, "n_contracts": 300},
        "week": {"same_as": "0dte"},
        "month": {"gamma_flip": None, "gamma_note": "NO FLIP inside 3 EM", "vanna_zero": None, "max_gamma": {"max_abs": None}}}}}
    rows = sd_live.level_rows(res)
    assert [r["book"] for r in rows] == ["0dte", "week", "month"]
    z = rows[0]
    assert z["ts"] == dt.datetime(2026, 12, 14, 10, 15) and z["gamma_flip"] == 6990.0 and z["flip_zone"] is True
    assert z["vanna_zero"] == 7040.0 and z["vanna_edge"] is True and z["max_gamma"] == 7000.0
    assert rows[1]["same_as"] == "0dte" and rows[2]["gamma_flip"] is None and rows[2]["note"].startswith("NO FLIP")
    with _session() as s:
        assert sd_live.write_levels(s, rows) == 3
        assert len(s.execute(select(SdLevel)).scalars().all()) == 3


def test_premarket_probe_summary_and_verdict():
    import premarket_probe as P
    now = 1_800_000_000_000_000_000
    cs = {1: {"strike": 700.0, "bid": 1.0, "ask": 1.2, "volume": 15, "quote_ns": now - 120 * 10**9},
          2: {"strike": 701.0, "bid": 0.0, "ask": 0.5, "volume": 0, "quote_ns": now - 3600 * 10**9},
          3: {"strike": 800.0, "bid": 1.0, "ask": 1.1, "volume": 99}}
    s = P.summarize(cs, 700.0, now)
    assert s == {"near_contracts": 2, "two_sided": 1, "day_volume_near": 15, "newest_quote_age_min": 2.0}
    assert P.verdict({"SPY": s}, {}).startswith("PRE-MARKET OPTION DATA IS THERE: optionsdata SPY")
    stale = dict(s, newest_quote_age_min=60.0)
    assert P.verdict({"SPY": stale, "QQQ": {"error": "x"}}, {"SPY": {"two_sided": 0}}).startswith("no fresh")


def test_pre_market_window_hands_over_before_the_day_feed():
    d = dt.date(2026, 12, 14)
    at = lambda h, m: dt.datetime.combine(d, dt.time(h, m))
    assert not od_near.in_pre_window(at(7, 24), True)
    assert od_near.in_pre_window(at(7, 25), True) and od_near.in_pre_window(at(9, 8), True)
    assert not od_near.in_pre_window(at(9, 9), True)          # cvxmap-odnear starts 09:10: never two pullers
    assert not od_near.in_pre_window(at(8, 0), False)         # holidays / weekends: nothing
    assert od_near.END == dt.time(16, 20)
