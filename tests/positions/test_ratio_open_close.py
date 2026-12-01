"""2026-11-23 (Mithil: "look for 1:2 ... sometimes we think it's a buy but it might be closing short").
Ratio packages from the tape, ratio pairs from single-leg lines, open/close caps in the ledger, BTO/BTC labels."""
from datetime import date, datetime

from trading_intel.positions import book as B
from trading_intel.positions import book_data as D
from trading_intel.positions import book_events as E
from trading_intel.positions import packages as P

N27 = date(2026, 11, 27)


def _c(t, k, side, px, size, loc):
    return {"ts": datetime(2026, 11, 23, 11, 0, t), "root": "SPXW", "expiry": N27, "strike": float(k), "cp": "C",
            "side": side, "price": px, "size": size, "quote_loc": loc}


def test_one_by_two_call_ratio_is_one_package():
    # customer buys 500 7000C, sells 1000 7050C in the same second
    ev = P.events_for_day([_c(1, 7000, "buy", 30.0, 500, "in_hi"), _c(1, 7050, "sell", 12.0, 1000, "in_lo")])
    assert len(ev) == 1
    e = ev[0]
    assert e.structure == "ratio1x2" and e.size == 500 and float(e.ratio) == 2.0
    assert e.legs[0][2] == 7000.0 and e.side == 1           # bought the 1x2 (long the dear leg)
    assert e.net == 6.0                                      # 30 - 2 x 12
    assert P.ratio_of(e.structure) == 2.0 and P.ratio_of("vertical") == 1.0


def test_odd_sizes_are_not_a_ratio():
    assert P.events_for_day([_c(1, 7000, "buy", 30.0, 10, "in_hi"), _c(1, 7050, "sell", 12.0, 11, "in_lo")]) == []


def test_ratio_open_close_reads_each_leg_per_lot():
    e = P.events_for_day([_c(1, 7000, "buy", 30.0, 500, "in_hi"), _c(1, 7050, "sell", 12.0, 1000, "in_lo")])[0]
    doi = {e.legs[0]: 500, e.legs[1]: 1000}
    assert P.oi_score(e, doi) == 1.0                          # both legs opened in full -> open
    assert P.classify([e], {e.legs[0]: -500, e.legs[1]: -1000})[0]["action"] == "close"


def test_package_legs_scale_the_cheap_leg():
    pk = [{"side": 1, "lots": 500, "structure": "ratio1x2", "cp": "C",
           "dear_root": "SPXW", "dear_expiry": N27, "dear_strike": 7000, "cheap_root": "SPXW", "cheap_expiry": N27,
           "cheap_strike": 7050}]
    legs = D.package_legs(pk)
    assert legs[("SPXW", N27, 7000.0, "C")] == [500, 0.0]
    assert legs[("SPXW", N27, 7050.0, "C")] == [0.0, 1000]


def test_buying_while_oi_falls_closes_shorts_not_new_longs():
    # ledger: customers short 4,000 of a 10,000 OI line; session buys, OI falls by 3,000
    line = B.Line(pos=-4000, known=4000, oi=10000, seed_oi=6000)
    new = B.step(line, 10000, 7000, lean=1.0, weight=1.0)
    assert -4000 < new.pos <= -1000                           # short shrinks; never flips long
    # ledger already flat: buying while OI falls can only be unsigned holders covering -> capped at seed
    flat = B.Line(pos=0, known=0, oi=10000, seed_oi=500)
    assert B.step(flat, 10000, 7000, lean=1.0, weight=1.0).pos <= 500


def test_net_beyond_the_oi_rise_closes_the_opposite_side():
    line = B.Line(pos=-5000, known=5000, oi=8000, seed_oi=0)
    plain = B.step(line, 8000, 10000, lean=0.9, weight=1.0)
    with_net = B.step(line, 8000, 10000, lean=0.9, weight=1.0, net=9000)
    assert with_net.pos > plain.pos                           # 7,000 extra bought = shorts covered
    assert with_net.pos <= 10000 and with_net.pos >= plain.pos
    # same-direction net is not "closing"
    long_line = B.Line(pos=5000, known=5000, oi=8000, seed_oi=0)
    assert B.step(long_line, 8000, 10000, 0.9, 1.0, net=9000).pos == B.step(long_line, 8000, 10000, 0.9, 1.0).pos


def _line(k, lots, action, side=1):
    return {"date": N27, "ref": f"x{k}", "structure": "single", "cp": "P", "expiry": N27, "strike": float(k),
            "strike2": None, "dte": 4, "otm": None, "width": None, "lots": lots, "side": side, "action": action,
            "premium": None, "clips": None, "legs": [("SPXW", N27, float(k), "P")]}


def test_single_lines_pair_as_ratio_and_labels():
    ev = E.pair_lines([_line(6500, 3000, "build"), _line(6450, 6100, "build")],
                      {("SPXW", N27, 6500.0, "P"): 0.6, ("SPXW", N27, 6450.0, "P"): -0.5})
    assert len(ev) == 1 and ev[0]["structure"] == "ratio1x2" and ev[0]["lots"] == 3000 and ev[0]["side"] == 1
    lab = E.label_actions([_line(6500, 3000, "unwind", side=1), _line(6400, 3000, "build", side=-1),
                           dict(ev[0])])
    assert [x["action"] for x in lab] == ["BTC", "STO", "open"]


def test_size_ratio_symmetric_no_crash_20261130():
    # 11/30 pos_book --backfill crash: lots 100 vs 180 paired as 2:1 one way, missed 1:2 the other way
    from trading_intel.positions.book_events import _ratio_name, _size_ratio

    for a, b in [(100, 180), (100, 220), (100, 270), (100, 330), (100, 140), (100, 165)]:
        r1, r2 = _size_ratio(a, b), _size_ratio(b, a)
        assert (r1 is None) == (r2 is None), (a, b)
        if r1 is not None:
            assert abs(r1 * r2 - 1.0) < 1e-9
            assert _ratio_name(r1).startswith("ratio")
    assert _ratio_name(None) == "ratio"
