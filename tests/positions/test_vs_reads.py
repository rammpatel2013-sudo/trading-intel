"""vs_reads (2026-12-03): hedge split buckets, test / balance levels, VIX ladder, level scoring."""

from datetime import date

import pytest

from trading_intel.positions import vs_reads as V

D0, D1 = date(2026, 12, 1), date(2026, 12, 2)
EXP = date(2026, 12, 31)


def test_bs_delta_basics():
    assert V.bs_delta("C", 100, 100, 0.2, 30 / 365) == pytest.approx(0.51, abs=0.02)
    assert V.bs_delta("P", 100, 100, 0.2, 30 / 365) == pytest.approx(-0.49, abs=0.02)
    assert V.bs_delta("C", 110, 100, 0.2, 0) == 1.0 and V.bs_delta("P", 110, 100, 0.2, 0) == 0.0
    assert V.iv_dec(18.0) == pytest.approx(0.18) and V.iv_dec(0.18) == 0.18 and V.iv_dec(None) is None


def test_split_buckets_add_up_and_signs():
    key = ("SPXW", EXP, 7000.0, "P")
    p0 = {key: -10000.0}                 # customers short 10k puts -> dealers long puts
    p1 = {key: -12000.0}                 # customers sold 2k more
    iv0, iv1 = {key: 0.20}, {key: 0.18}
    out = V.split(p0, p1, iv0, iv1, 7000.0, 7070.0, D0, D1)
    assert out["price"] + out["vol"] + out["time"] + out["new_trades"] == pytest.approx(out["total"], abs=3)
    # customers short puts: put delta < 0 -> customer delta > 0 -> dealers hold +ES; a rally lowers |put delta|
    assert out["price"] < 0
    assert out["new_trades"] > 0         # more short puts from customers -> dealers must hold more ES


def test_levels_test_balance_fishbone_red_flag():
    rows = [
        {"strike": 7000.0, "cp": "P", "mm_gamma_usd_1pct": -9e8},
        {"strike": 7020.0, "cp": "C", "mm_gamma_usd_1pct": 6e8},
        {"strike": 7040.0, "cp": "C", "mm_gamma_usd_1pct": -2e8},
        {"strike": 7050.0, "cp": "C", "mm_gamma_usd_1pct": -3e8},
        {"strike": 7060.0, "cp": "C", "mm_gamma_usd_1pct": -5e8},
    ]
    lv = V.levels(rows, 7030.0)
    assert lv["tests"][0]["strike"] == 7000.0 and lv["balance"][0]["strike"] == 7020.0
    assert lv["red_flag"] and lv["red_flag"]["strikes"] == [7040.0, 7050.0, 7060.0]
    fish = [{"strike": 7000.0 + 5 * i, "cp": "C", "mm_gamma_usd_1pct": (1 if i % 2 else -1) * 5e8} for i in range(6)]
    assert V.levels(fish, 7012.0)["fishbone"]


def test_score_levels_held_and_broke():
    lv = {"tests": [{"strike": 7000.0}], "balance": [{"strike": 7050.0}]}
    path = [(570 + i, 7020.0 - i) for i in range(21)]                 # falls to 7000
    path += [(591 + i, 7000.0 + i) for i in range(20)]                # bounces back to 7019 -> test held
    path += [(611 + i, 7019.0 + 2 * i) for i in range(30)]            # runs through 7050 and away -> broke
    res = {r["strike"]: r["result"] for r in V.score_levels(lv, path)}
    assert res[7000.0] == "held" and res[7050.0] == "broke"


def test_vix_ladder_flags_dealer_side():
    rows = [{"strike": 17.0, "kind": "put", "oi": 20000.0, "side": 1},     # customers long puts
            {"strike": 35.0, "kind": "call", "oi": 5000.0, "side": -1}]    # customers short calls
    lad = {x["settle"]: x for x in V.vix_ladder(rows, levels_=range(14, 40))}
    assert lad[15]["itm_puts"] == 20000 and lad[15]["dealer_futures"] == 20000 and lad[15]["flag"]
    assert lad[38]["itm_calls"] == 5000 and lad[38]["dealer_futures"] == 5000
    assert lad[25]["dealer_futures"] == 0 and not lad[25]["flag"]


def test_job_runs_on_empty_db(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from trading_intel.memory.models_positions import PosBookDaily
    from trading_intel.scheduler.jobs import vs_reads as J

    eng = create_engine("sqlite://")
    PosBookDaily.__table__.create(eng)
    with Session(eng) as s:
        out = J.run(s, day=D1, out_dir=tmp_path)
    assert out["hedge_split"]["found"] is False
    assert out["levels"].get("found") is False
