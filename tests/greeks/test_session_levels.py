"""One flip per book, stored once, read by every tool (2026-12-20, greeks/session_levels.py). Synthetic chains priced
with Black-76, so the right answer can be checked by hand; SQLite, no network."""
from __future__ import annotations

import math
from datetime import date, datetime, time

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.greeks import session_levels as sl
from trading_intel.greeks.tenor_buckets import ladder_step, spot_ladder
from trading_intel.market import clean_book as cb
from trading_intel.mcp import exposure_tools as ext
from trading_intel.memory.models import GreeksSnapshot, OiChainEod, SdLevel

FRI = date(2026, 12, 18)
MON = date(2026, 12, 21)
EXPS = (MON, date(2026, 12, 22), date(2026, 12, 24), date(2026, 12, 31), date(2027, 1, 15), date(2027, 3, 19))


@pytest.fixture
def s():
    engine = create_engine("sqlite://")
    for t in (OiChainEod, GreeksSnapshot, SdLevel):
        t.__table__.create(engine)
    with Session(engine) as session:
        yield session


def _oi(k: float, spot: float, cp: str, exp: date) -> int:
    """Calls above price, puts below, more puts in total - the shape that blanked SPY on 12/18."""
    x = (k / spot - 1.0) * 100.0
    if cp == "C":
        return int(9000 * math.exp(-((x - 2.0) / 2.0) ** 2))
    far = 2.0 if exp > date(2027, 2, 15) else 1.0
    return int(11000 * far * math.exp(-((x + 2.5) / 2.5) ** 2))


def _chain(s: Session, sym: str, spot: float, step: float, ts: datetime, source: str, at: datetime,
           exps=EXPS, scale: float = 1.0) -> None:
    ks = np.arange(math.floor(spot * 0.88 / step) * step, spot * 1.12, step)
    for e in exps:
        t = cb.years(at, cb.settle_dt(e, False))
        iv = 0.12 + 0.4 * np.maximum(0.0, 1.0 - ks / spot)
        for cp in ("C", "P"):
            px = cb.b76(spot, ks, iv, t, np.full(len(ks), cp == "C"))
            for k, v, p in zip(ks, iv, px):
                p = max(float(p), 0.05)
                oi = int(_oi(k, spot, cp, e) * scale)
                g = float(cb.b76_gamma(spot, np.array([k]), np.array([v]), t)[0])
                s.add(OiChainEod(symbol=sym, ts=ts, source=source, expiry=e, strike=float(k), cp=cp,
                                 dte=(e - ts.date()).days, oi=oi, iv=float(v), bid_price=p * 0.99, ask_price=p * 1.01,
                                 gamma=g, gxoi=g * oi, dxoi=0.0))
    s.commit()


def _spot(s: Session, sym: str, ts: datetime, spot: float) -> None:
    s.add(GreeksSnapshot(symbol=sym, ts=ts, spot=spot, source="convex"))
    s.commit()


def _spy(s: Session) -> None:
    _spot(s, "SPY", datetime(2026, 12, 17, 15), 715.0)
    _spot(s, "SPY", datetime(2026, 12, 18, 15), 727.0)
    _chain(s, "SPY", 715.0, 1.0, datetime(2026, 12, 18), "convex_am", datetime(2026, 12, 18, 8, 35))
    _chain(s, "SPY", 727.0, 1.0, datetime(2026, 12, 18), "cvx_full", datetime(2026, 12, 18, 16))


def test_evening_uses_the_nightly_chain_and_serves_the_next_session(s):
    _spy(s)
    ref = sl.newest_chain(s, "SPY")
    assert ref.sources == sl.FULL and ref.session == MON and ref.priced_at == datetime(2026, 12, 18, 16)
    got = sl.read(s, "SPY", now=datetime(2026, 12, 20, 22))
    assert got["found"] and got["for_session"] == "2026-12-21" and got["spot"] == 727.0
    assert set(got["books"]) == {"0dte", "week", "month", "all"} and "warning" not in got


def test_flip_is_where_the_books_gamma_is_zero(s):
    _spy(s)
    ref = sl.newest_chain(s, "SPY")
    books = {}
    got = sl.price_books(sl.chain_rows(s, ref), 727.0, ref.priced_at, ref.session, 1.0, keep=books)
    for bk in sl.BOOKS:
        x = got[bk]["gamma_flip"]
        lo, hi = sl.D.gex_at(books[bk], [x - 1.5, x + 1.5])
        assert lo < 0 < hi, bk
    # by hand, front expiry only: calls minus puts of Black-76 gamma x OI sums to ~0 at the flip
    rows = [r for r in sl.chain_rows(s, ref) if r["expiry"] == MON]
    t = cb.years(ref.priced_at, cb.settle_dt(MON, False))
    x = got["0dte"]["gamma_flip"]
    side = {cp: sum(r["oi"] * float(cb.b76_gamma(x, np.array([r["strike"]]), np.array([r["iv"]]), t)[0])
                    for r in rows if r["cp"] == cp) for cp in "CP"}
    assert abs(side["C"] - side["P"]) < 0.02 * side["C"]


def test_all_counts_every_expiry(s):
    _spy(s)
    ref = sl.newest_chain(s, "SPY")
    rows = sl.chain_rows(s, ref)
    full = sl.price_books(rows, 727.0, ref.priced_at, ref.session, 1.0)["all"]
    near = sl.price_books([r for r in rows if (r["expiry"] - FRI).days <= 60], 727.0, ref.priced_at, ref.session, 1.0)["all"]
    assert full["n_contracts"] > near["n_contracts"]
    assert full["gamma_flip"] > near["gamma_flip"] + 0.5      # the put-heavy March expiry lifts it (SPX 12/18: ~40 pts)


def test_store_then_read_gives_the_same_numbers_and_rerun_is_safe(s):
    _spy(s)
    now = datetime(2026, 12, 20, 22)
    before = sl.read(s, "SPY", now=now)
    assert before["source"].startswith("computed now")
    assert sl.write(s, ("SPY",)) == 4 and sl.write(s, ("SPY",)) == 4
    assert s.query(SdLevel).count() == 4
    after = sl.read(s, "SPY", now=now)
    assert after["source"].startswith("stored")
    assert {b: v["flip"] for b, v in after["books"].items()} == {b: v["flip"] for b, v in before["books"].items()}


def test_put_heavy_spy_no_longer_blank_in_the_strike_tool(s):
    _spy(s)
    out = ext.get_exposure_by_strike(s, "SPY")
    assert sum(x["net_gex"] for x in out["strikes"]) < 0      # nets one way: the old running total had no crossing
    assert out["gex_flip"] == sl.read(s, "SPY")["books"]["all"]["flip"] is not None
    assert "every expiry" in out["gex_flip_source"]


def test_card_and_store_show_the_same_flips(s):
    from trading_intel.market.odte_card import build_odte_card

    _spot(s, "SPX", datetime(2026, 12, 18, 15), 7300.0)
    at = datetime(2026, 12, 18, 16)
    _chain(s, "SPX", 7300.0, 10.0, datetime(2026, 12, 18), "cvx_full", at)
    _chain(s, "SPX", 7300.0, 10.0, at, "convex_eod", at)
    sl.write(s, ("SPX",))
    got = sl.read(s, "SPX", now=datetime(2026, 12, 20, 22))["books"]
    card = build_odte_card(s, "SPX")
    assert card["found"]
    assert card["board_switch"] == got["all"]["flip"] and card["switch_0dte"] == got["0dte"]["flip"]
    assert "house flips" in card["sources"]["switches"]
    assert (card["gamma"]["at_centre"] > 0) == (card["centre"] > card["board_switch"])   # sign and flip agree


def test_live_minute_wins_in_the_session_only(s):
    _spy(s)
    t = datetime(2026, 12, 21, 10, 30)
    s.add_all([SdLevel(ts=t, symbol="SPY", book="0dte", spot=730.0, gamma_flip=728.0, em=4.0),
               SdLevel(ts=t, symbol="SPY", book="all", spot=730.0, gamma_flip=725.0, em=12.0)])
    s.commit()
    live = sl.read(s, "SPY", now=datetime(2026, 12, 21, 10, 32))
    assert live["source"].startswith("stored live") and live["books"]["0dte"]["flip"] == 728.0
    assert live["books"]["0dte"]["price_is"] == "above" and live["books"]["0dte"]["in_house_window"]
    late = sl.read(s, "SPY", now=datetime(2026, 12, 21, 17, 0))
    assert late["for_session"] == "2026-12-21" and "over" in late["warning"]     # tonight's chain not stored yet


def test_far_crossing_is_shown_as_far_not_blank(s):
    row = {"ts": datetime(2026, 12, 18, 16), "spot": 7301.0, "gamma_flip": 7111.0, "gex_at_spot_bn": 4.7, "em": 41.6}
    d = sl._shape({"0dte": row}, "x")["books"]["0dte"]
    assert d["flip"] == 7111.0 and d["points_away"] == 190.0
    assert d["expected_moves_away"] == 4.6 and d["in_house_window"] is False


def test_morning_chain_serves_its_own_day_and_drops_that_days_am_expiry(s):
    _spot(s, "SPX", datetime(2026, 12, 17, 15), 7200.0)
    at = datetime(2026, 12, 18, 8, 35)
    _chain(s, "SPX", 7200.0, 10.0, datetime(2026, 12, 18), "convex_am", at, exps=(FRI, MON))
    _chain(s, "SPX", 7200.0, 10.0, datetime(2026, 12, 18), "convex_am_set", at, exps=(FRI,), scale=50.0)
    ref = sl.newest_chain(s, "SPX")
    assert ref.session == FRI and ref.priced_at == at
    books = {}
    got = sl.price_books(sl.chain_rows(s, ref), 7200.0, at, FRI, 5.0, keep=books)
    assert max(books["all"].w) < 50000 and got["0dte"]["last_expiry"] == FRI


def test_no_chain_or_broken_table_never_raises(s):
    assert sl.read(s, "SPY")["found"] is False
    assert sl.write(s, ("SPY",)) == 0
    SdLevel.__table__.drop(s.bind)
    assert sl.read(s, "SPY")["found"] is False


def test_price_ladder_scales_with_the_price():
    assert ladder_step(7301) == 25.0 and ladder_step(727) == 2.5 and ladder_step(678) == 2.5
    assert len(spot_ladder(727.33)) > 60 and spot_ladder(7376.86)[1] - spot_ladder(7376.86)[0] == 25.0


def _rows(price: float, at: datetime, exps, source: str = "convex_am") -> list[dict]:
    """One chain quoted while the index trades at ``price`` (open interest placed around 7,200)."""
    ks = np.arange(6400.0, 8000.0, 10.0)
    out = []
    for e in exps:
        t = cb.years(at, cb.settle_dt(e, False))
        f = price * math.exp(0.0375 * t)
        iv = np.full(len(ks), 0.14)
        for cp in ("C", "P"):
            px = cb.b76(f, ks, iv, t, np.full(len(ks), cp == "C"))
            out += [{"expiry": e, "strike": float(k), "cp": cp, "oi": _oi(k, 7200.0, cp, e),
                     "bid": p * 0.99 if p >= 0.05 else None, "ask": p * 1.01 if p >= 0.05 else None,   # worthless: no quote
                     "source": source, "iv": float(v)} for k, v, p in zip(ks, iv, px)]
    return out


@pytest.mark.parametrize("gap", [-0.02, -0.005, 0.005, 0.02])
def test_overnight_gap_does_not_move_the_morning_flip(gap):
    """2026-12-21: 08:35 quotes at +-2% against the prior close moved the flip by the same 2% (150 points)."""
    at, exps = datetime(2026, 12, 18, 8, 35), (FRI, MON, date(2026, 12, 31), date(2027, 1, 15), date(2027, 3, 19))
    flat = sl.price_books(_rows(7200.0, at, exps), 7200.0, at, FRI, 5.0)
    moved = sl.price_books(_rows(7200.0 * (1 + gap), at, exps), 7200.0, at, FRI, 5.0)
    for bk in ("0dte", "week", "all"):
        assert abs(moved[bk]["gamma_flip"] - flat[bk]["gamma_flip"]) < 3.0


def test_session_and_close_chains_are_not_shifted():
    at = datetime(2026, 12, 18, 16)
    rows = _rows(7230.0, at, (MON, date(2027, 1, 15)), "cvx_full")
    sm = cb.build_smiles(rows, at)
    assert sl._quote_shift(sm, 7200.0, at, MON, sl.D.LAST_RESORT, "SPY") == 1.0


def test_far_expiries_from_the_morning_pull_follow_the_live_price():
    """09:45 card: near expiries live at 7,340, far ones from 08:35 when price was 7,200."""
    am, live = datetime(2026, 12, 18, 8, 35), datetime(2026, 12, 18, 9, 45)
    near, far = (FRI, MON), (date(2027, 1, 15), date(2027, 3, 19))
    truth = sl.price_books(_rows(7340.0, live, near + far), 7340.0, live, FRI, 5.0)["all"]["gamma_flip"]
    mixed = _rows(7340.0, live, near) + _rows(7200.0, am, far)
    got = sl.price_books(mixed, 7340.0, live, FRI, 5.0, late=(MON, 7200.0))["all"]["gamma_flip"]
    assert abs(got - truth) < 3.0


def test_rolloff_path_starts_at_the_stored_house_flip(s):
    from trading_intel.greeks.rolloff_path import rolloff_path

    _spot(s, "SPX", datetime(2026, 12, 18, 15), 7200.0)
    at = datetime(2026, 12, 18, 16)
    for r in _rows(7200.0, at, EXPS, "cvx_full"):
        s.add(OiChainEod(symbol="SPX", ts=datetime(2026, 12, 18), source="cvx_full", expiry=r["expiry"], cp=r["cp"],
                         strike=r["strike"], dte=1, oi=r["oi"], iv=r["iv"], bid_price=r["bid"], ask_price=r["ask"],
                         gamma=0.0, gxoi=0.0, dxoi=0.0))
    s.commit()
    b = sl.next_book(s, "SPX")
    p = rolloff_path(b["chain"], b["spot"], FRI)
    want = sl.rows_for(s, "SPX")[-1]["gamma_flip"]
    assert p["steps"][0]["zero_line"] == pytest.approx(want, abs=0.02)
    assert p["steps"][1]["zero_line"] is not None        # the later dates are priced the same way


def test_close_chain_is_not_priced_at_the_morning_snapshot(s):
    """12/21: the 17:02 job took the 09:45 snapshot (7,337.85) for the close; the closing one is stored at 18:10."""
    day = date(2026, 12, 21)
    ref = sl.ChainRef("SPX", datetime(2026, 12, 21), sl.FULL, datetime(2026, 12, 21, 16, 0), date(2026, 12, 22))
    _spot(s, "SPX", datetime.combine(day, time(9, 45)), 7337.85)
    assert sl.chain_spot(s, ref) == 7337.85                                  # nothing better stored: as before
    for hm, px in ((time(15, 59), 7350.56), (time(16, 0), 7348.07), (time(16, 1), 7348.56), (time(16, 30), 7300.0)):
        s.add(SdLevel(ts=datetime.combine(day, hm), symbol="SPX", book="all", spot=px))
    s.flush()
    assert sl.chain_spot(s, ref) == 7348.56


@pytest.mark.parametrize("quotes_at", [7183.45, 7200.0, 7215.0])
def test_spx_close_flip_does_not_depend_on_where_the_quotes_stopped(quotes_at):
    """12/17: SPX options quote to 16:15 (7,183) while the index closed 7,194 at 16:00."""
    at, exps = datetime(2026, 12, 17, 16), (FRI, MON, date(2027, 1, 15))
    flat = sl.price_books(_rows(7200.0, at, exps, "cvx_full"), 7200.0, at, FRI, 5.0, symbol="SPX")["all"]["gamma_flip"]
    got = sl.price_books(_rows(quotes_at, at, exps, "cvx_full"), 7200.0, at, FRI, 5.0, symbol="SPX")["all"]["gamma_flip"]
    assert abs(got - flat) < 3.0
