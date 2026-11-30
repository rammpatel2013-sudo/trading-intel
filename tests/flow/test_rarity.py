"""Rarity flow (2026-11-28, build-queue 0m): points table, clean sessions, baselines, new contract/strike, DB read."""

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.flow import rarity as R
from trading_intel.memory.models import TasDailyContract, TasPrint

DAY = date(2026, 11, 27)
EXP = date(2026, 12, 19)


def _hist(n_days=25, roots=("AAA", "BBB", "CCC"), usd=1_000_000.0, thin=()):
    out = []
    for i in range(1, n_days + 1):
        d = DAY - timedelta(days=i)
        for r in roots if d not in thin else roots[:1]:
            out.append({"trade_date": d, "root": r, "expiry": EXP, "strike": 100.0, "cp": "C", "notional": usd})
    return out


def _c(root="AAA", strike=120.0, cp="C", usd=800_000.0, size=2000, buy=800_000.0, sell=0.0, exp=EXP):
    return {"root": root, "expiry": exp, "strike": strike, "cp": cp, "notional": usd, "size": size,
            "buy_notional": buy, "sell_notional": sell, "financing_notional": 0.0, "avg_delta": 0.2, "spot": 100.0}


def test_points_table_and_labels():
    s, why = R.score({"vs_oi": 1.2, "vs_root": 0.6, "root_day": 3.5, "new_contract": True, "new_strike": True})
    assert s == min(100, 30 + 15 + 20 + 15 + 10) and len(why) == 5
    assert R.label(75) == "very rare" and R.label(55) == "rare" and R.label(10) == "usual"
    assert R.score({"vs_oi": None, "vs_root": 0.1, "root_day": 1.0})[0] == 0


def test_clean_sessions_drop_thin_days():
    counts = {DAY - timedelta(days=i): 300 for i in range(1, 21)}
    counts[DAY - timedelta(days=30)] = 40          # $250k-only era day
    clean = R.clean_sessions(counts)
    assert DAY - timedelta(days=30) not in clean and len(clean) == 20


def test_baseline_counts_missing_clean_session_as_zero():
    clean = {date(2026, 11, d) for d in (2, 3, 4)}
    assert R.root_baseline({date(2026, 11, 2): 9.0}, clean) == 0.0
    assert R.root_baseline({date(2026, 11, 2): 9.0, date(2026, 11, 3): 3.0}, clean) == 3.0


def test_rank_scores_size_over_oi_new_strike_and_busy_name():
    hist = _hist()
    oi = {("AAA", EXP, 120.0, "C"): 1000.0}
    res = R.rank([_c(), _c(root="BBB", strike=100.0, usd=300_000.0, size=100)], hist, oi, DAY)
    top = res["rows"][0]
    assert top["root"] == "AAA" and top["vs_oi"] == 2.0 and top["new_strike"] and top["new_contract"]
    assert top["vs_root"] == 0.8 and top["side"] == "bought" and top["otm_pct"] == 20.0
    assert top["score"] == 30 + 15 + 15 + 10 and top["label"] == "very rare"
    bbb = [r for r in res["rows"] if r["root"] == "BBB"][0]
    assert not bbb["new_contract"] and bbb["score"] < 50
    assert res["trusted"] and res["clean_sessions"] == 25


def test_index_out_by_default_and_floor():
    res = R.rank([_c(root="SPXW"), _c(usd=100_000.0)], _hist(), {}, DAY)
    assert res["n_scored"] == 0
    res = R.rank([_c(root="SPXW")], _hist(roots=("SPXW", "AAA")), {}, DAY, include_index=True)
    assert res["n_scored"] == 1


def test_name_without_history_is_not_called_new():
    res = R.rank([_c(root="ZZZ")], _hist(), {}, DAY)
    r = res["rows"][0]
    assert r["vs_root"] is None and not r["new_contract"] and not r["baseline_ok"] and r["score"] == 0


def test_financing_taken_out():
    c = _c(usd=600_000.0)
    c["financing_notional"] = 500_000.0
    assert R.rank([c], _hist(), {}, DAY)["n_scored"] == 0


@pytest.fixture()
def session():
    eng = create_engine("sqlite://")
    TasPrint.__table__.create(eng)
    TasDailyContract.__table__.create(eng)
    with Session(eng) as s:
        yield s


def test_db_read_uses_raw_prints_then_rollup(session):
    from datetime import datetime

    for i in range(1, 26):
        session.add(TasDailyContract(trade_date=DAY - timedelta(days=i), root="AAA", expiry=EXP, strike=100.0,
                                     cp="C", total_notional=1_000_000.0, total_size=100))
    session.add(TasPrint(captured_at=datetime(2026, 11, 27, 11), ts=datetime(2026, 11, 27, 11), trade_date=DAY,
                         symbol=".AAA261219C120", root="AAA", expiry=EXP, strike=120.0, cp="C", side="buy",
                         price=4.0, size=2000, notional=800_000.0, spot=100.0, delta=0.2, source="convex"))
    session.commit()
    res = R.rare_flow(session, DAY)
    assert res["source"] == "tas_prints" and res["rows"][0]["root"] == "AAA" and res["rows"][0]["new_strike"]
    res2 = R.rare_flow(session, DAY - timedelta(days=1))
    assert res2["source"] == "tas_daily_contract"
    assert R.rare_flow(session)["day"] == DAY.isoformat()


def test_page_renders_cards_and_trust_note():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("rare_flow_page", Path(__file__).parents[2] / "scripts" /
                                                  "rare_flow_page.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    res = R.rank([_c()], _hist(n_days=5), {("AAA", EXP, 120.0, "C"): 1000.0}, DAY)
    page = m.render(res)
    assert "AAA" in page and "120C" in page and "Baseline not trusted" in page and "size/OI 2.00x" in page
