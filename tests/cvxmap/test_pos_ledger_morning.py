"""pos_ledger --morning (2026-11-21): today's OI goes into the ledger once the first SPX pull lands."""
import datetime
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import pos_ledger as pl

DAY = datetime.date(2026, 11, 23)


def _raw(tmp_path, recs):
    p = tmp_path / "raw_20261123.ndjson.gz"
    with gzip.open(p, "wt", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    return str(p)


def test_first_idx_pull_ready(tmp_path):
    assert not pl.first_idx_pull_ready(str(tmp_path / "missing.gz"), DAY)
    p = _raw(tmp_path, [{"pull": "ext", "symbols": ["SPX"], "ts": "2026-11-23T09:12:00"}])
    assert not pl.first_idx_pull_ready(p, DAY)                      # ext pull only
    p = _raw(tmp_path, [{"pull": "idx", "symbols": ["SPX"], "ts": "2026-11-20T15:59:00"}])
    assert not pl.first_idx_pull_ready(p, DAY)                      # wrong day
    p = _raw(tmp_path, [{"pull": "idx", "symbols": ["SPX", "SPY"], "ts": "2026-11-23T09:12:03"}])
    assert pl.first_idx_pull_ready(p, DAY)


def test_morning_refresh_keeps_health_and_gives_up(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "DATA", str(tmp_path))
    calls = []
    monkeypatch.setattr(pl, "reconcile_oi", lambda engine, d: calls.append(("rec", d)) or 7)
    monkeypatch.setattr(pl, "export_ledger_json", lambda engine, d, h=None: calls.append(("exp", d, h)))
    (tmp_path / "ledger.json").write_text(json.dumps({"as_of": "2026-11-23", "health": {"n": 5}}))
    # no raw yet -> gives up without touching the ledger
    assert pl.morning_refresh(None, DAY, wait_s=0, poll_s=1) == 0 and calls == []
    _raw(tmp_path, [{"pull": "idx", "symbols": ["SPX"], "ts": "2026-11-23T09:12:03"}])
    assert pl.morning_refresh(None, DAY, wait_s=0, poll_s=1) == 7
    assert calls == [("rec", DAY), ("exp", DAY, {"n": 5})]


def test_morning_oi_from_db_whole_chain():
    """2026-11-23 fix: today's OI comes from the 08:35 DB book (whole chain), PM rows only, summed per contract."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models import OiChainEod

    e = create_engine("sqlite://")
    OiChainEod.__table__.create(e)
    ts = datetime.datetime(2026, 11, 23)
    exp = datetime.date(2026, 11, 27)
    with Session(e) as s:
        for k, cp, oi, src in [(6900.0, "C", 100, "convex_am"), (7400.0, "P", 50, "convex_am"),   # 7400 = outside +-3.5%
                               (6900.0, "C", 999, "convex_am_set"), (6900.0, "C", 7, "convex_eod")]:
            s.add(OiChainEod(symbol="SPX", ts=ts, expiry=exp, strike=k, cp=cp, oi=oi, source=src))
        s.add(OiChainEod(symbol="SPX", ts=datetime.datetime(2026, 11, 20), expiry=exp, strike=6900.0, cp="C",
                         oi=1, source="convex_am"))
        s.commit()
    got = pl.morning_oi_from_db(e, DAY)
    assert got == {("2026-11-27", 6900.0, "C"): 100, ("2026-11-27", 7400.0, "P"): 50}
    assert pl.morning_oi_from_db(None, DAY) == {}        # no DB -> empty (falls back to the raw pull)
