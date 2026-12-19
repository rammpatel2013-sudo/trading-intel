"""Whole structures (2026-12-19): the Dec 31 7200/7250/7300 call fly kept as ONE package, glue split off, late fills
re-joined, financing tagged, side vs mid, open / close from OI, one trader slug per position across days."""
from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from trading_intel.memory.models import Base
from trading_intel.memory.models_positions import FlowPlayerSighting, PosPackage
from trading_intel.positions import book_data as BD
from trading_intel.positions import players as PL
from trading_intel.positions import structures as S
from trading_intel.scheduler.jobs import pos_packages as J

D14, D15, D17 = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 17)
X31 = date(2026, 12, 31)


def _p(t, k, size, px, lg="fly", exp=X31, cp="C", root="SPXW", spot=7010.56):
    return {"ts": t, "root": root, "expiry": exp, "strike": float(k), "cp": cp, "price": px, "size": size, "spot": spot,
            "leg_group": lg}


def _fly(day=D14, sizes=(1700, 3400, 1700), px=(45.02, 30.17, 19.07), hh=15, mm=46, ss=53, spot=7010.56):
    t = datetime(day.year, day.month, day.day, hh, mm, ss, 101000)
    a, b, c = sizes
    return [
        _p(t, 7250, b - 600, px[1], spot=spot), _p(t + timedelta(milliseconds=1), 7200, a - 800, px[0], spot=spot),
        _p(t + timedelta(milliseconds=1), 7250, 600, px[1], spot=spot),
        _p(t + timedelta(milliseconds=2), 7300, c - 800, px[2], spot=spot),
        # wings' late fill 59 ms after the first cluster: re-joined (shares contracts)
        _p(t + timedelta(milliseconds=59), 7200, 800, px[0], spot=spot),
        _p(t + timedelta(milliseconds=59), 7300, 800, px[2], spot=spot),
        # a 3-lot 0DTE call the vendor glued into the same group: loose print
        _p(t + timedelta(milliseconds=2), 7010, 3, 9.0, exp=day, spot=spot),
    ]


def test_fly_is_one_package_with_glue_and_late_fill():
    out = S.build(_fly())
    assert len(out) == 1
    s = out[0]
    assert s["kind"] == "fly" and s["base"] == 1700
    assert {k[2]: x["sz"] for k, x in s["legs"].items()} == {7200.0: 1700, 7250.0: 3400, 7300.0: 1700}
    assert abs(s["debit"] - 3.75) < 1e-6
    assert s["position_key"] == "SPXW|2026-12-31|7200Cx1 SPXW|2026-12-31|7250Cx2 SPXW|2026-12-31|7300Cx1"
    assert s["signs"][("SPXW", X31, 7250.0, "C")] == -1 and s["signs"][("SPXW", X31, 7200.0, "C")] == 1


def test_unrelated_trade_in_the_same_group_is_cut_at_50ms():
    t = datetime(2026, 12, 14, 12, 19, 1)
    a = [_p(t, 7060, 10, 3.4, exp=D14), _p(t, 7065, 10, 2.5, exp=D14)]
    aug = date(2027, 8, 20)
    b = [_p(t + timedelta(milliseconds=300), k, n, px, exp=aug, cp="P")
         for k, n, px in ((6625, 1400, 271.35), (7225, 2800, 459.52), (7825, 1400, 760.7))]
    kinds = sorted(s["kind"] for s in S.build(a + b))
    assert kinds == ["fly", "vertical"]


def test_straddle_calendar_halves_rejoin_and_box_roll_is_financing():
    t = datetime(2026, 12, 14, 13, 17, 32)
    m19 = date(2027, 3, 19)
    halves = [_p(t, 7050, 15000, 82.04, "c", D14 + timedelta(days=4), "P", spot=7020.0),
              _p(t, 7050, 15000, 300.92, "c", m19, "C", spot=7020.0),
              _p(t + timedelta(milliseconds=300), 7050, 15000, 55.64, "c", D14 + timedelta(days=4), "C", spot=7020.0),
              _p(t + timedelta(milliseconds=300), 7050, 15000, 265.92, "c", m19, "P", spot=7020.0)]
    s = S.build(halves)
    assert len(s) == 1 and s[0]["kind"] == "calendar" and len(s[0]["legs"]) == 4
    d18, f19 = date(2026, 12, 18), date(2027, 2, 19)
    roll = [_p(t, 7000, 5000, 185.09, "b", d18, "C", spot=7180.0), _p(t, 8000, 5000, 817.03, "b", d18, "P", spot=7180.0),
            _p(t, 8000, 5000, 5.3, "b", f19, "C", spot=7180.0), _p(t, 7000, 5000, 133.6, "b", f19, "P", spot=7180.0)]
    assert S.build(roll)[0]["kind"] == "box"


def test_iron_condor_with_uneven_sides_stays_whole():
    t = datetime(2026, 11, 25, 13, 13, 25)
    j8 = date(2027, 1, 8)
    legs = [_p(t, 7125, 11000, 247.37, "i", j8, "C", spot=7127.6), _p(t, 7175, 11000, 216.51, "i", j8, "C", spot=7127.6),
            _p(t, 7075, 14000, 195.4, "i", j8, "P", spot=7127.6), _p(t, 7100, 14000, 203.9, "i", j8, "P", spot=7127.6)]
    s = S.build(legs)
    assert len(s) == 1 and s[0]["kind"] == "iron" and len(s[0]["legs"]) == 4


def _quotes(mids, t, spread=0.6, spot=7010.56):
    rows = [(t - timedelta(minutes=16), "SPXW", X31, float(k), "C", m - spread / 2, m + spread / 2, 0.0, spot)
            for k, m in mids.items()]
    return S.quote_book(rows)


def test_side_from_price_vs_mid():
    t = datetime(2026, 12, 14, 15, 46, 53)
    at_mid = _quotes({7200: 45.05, 7250: 30.15, 7300: 19.10}, t)          # fly mid 3.85, fill 3.75: z ~ -0.08
    assert S.build(_fly(), at_mid)[0]["side"] == 0
    cheap = _quotes({7200: 44.5, 7250: 30.4, 7300: 19.0}, t)             # fly mid 2.70: paid 1.05 over -> bought
    s = S.build(_fly(), cheap)[0]
    assert s["side"] == 1 and abs(s["z"] - 0.875) < 1e-3              # 1.05 over mid / half-spread 1.2
    assert S.build(_fly(), {})[0]["z"] is None                            # no quotes -> side 0, never a guess


def test_open_close_from_next_session_oi():
    k = ("SPXW", X31)
    doi = {k + (7200.0, "C"): 2788, k + (7250.0, "C"): 5656, k + (7300.0, "C"): 2632}
    assert S.build(_fly(), None, doi)[0]["action"] == "open"
    shut = {key: -v for key, v in doi.items()}
    assert S.build(_fly(), None, shut)[0]["action"] == "close"
    assert S.build(_fly(), None, {})[0]["action"] == "unknown"


def test_fingerprint_inputs():
    s = S.build(_fly())[0]
    ev = S.event(s, D14)
    assert (ev["cp"], ev["structure"], ev["dte"], ev["width"]) == ("C", "fly", 17, 50.0)
    assert PL.fingerprint(ev) == "C-fly-x-d30-o5-w60"


def _db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng, tables=[PosPackage.__table__, FlowPlayerSighting.__table__])
    return Session(eng)


def test_job_rows_and_one_slug_across_days():
    now = datetime(2026, 12, 19, 3, 0)
    with _db() as s:
        day1 = S.build(_fly())
        assert J.save(s, J.structure_rows(D14, day1, now)) == 1
        row = s.scalars(select(PosPackage)).one()
        assert row.source == "structure" and row.structure == "fly" and row.lots == 1700 and row.cp == "C"
        assert '"7250' not in row.legs and "7250.0" in row.legs and row.position_key == day1[0]["position_key"]
        sight1 = J.structure_sightings(s, D14, day1, now)
        assert [x["player_slug"] for x in sight1] == ["auto-C-fly-x-d30-o5-w60"]
        J.save_sightings(s, sight1)
        # 12/15: SPX fell to 6,945 (o-bucket would move) - same position keeps its first slug
        day2 = S.build(_fly(D15, (1800, 3600, 1800), (26.58, 17.11, 10.54), 14, 52, 40, spot=6945.23))
        sight2 = J.structure_sightings(s, D15, day2, now)
        assert [x["player_slug"] for x in sight2] == ["auto-C-fly-x-d30-o5-w60"]
        J.save_sightings(s, sight2)
        # 12/17: a small sale (461 lots, under the size bar) is still sighted on the same trader
        day3 = S.build(_fly(D17, (250, 500, 250), (72.09, 50.78, 33.82), 10, 54, 8, spot=7150.0))
        sight3 = J.structure_sightings(s, D17, day3, now)
        assert [x["player_slug"] for x in sight3] == ["auto-C-fly-x-d30-o5-w60"]
        # a new small position is not sighted
        t = datetime(2026, 12, 17, 11, 0)
        small = S.build([_p(t, 7400, 20, 5.0, "z"), _p(t, 7450, 40, 3.0, "z"), _p(t, 7500, 20, 1.5, "z")])
        assert J.structure_sightings(s, D17, small, now) == []


def test_book_reads_only_two_leg_rows():
    now = datetime(2026, 12, 19, 3, 0)
    with _db() as s:
        J.save(s, J.structure_rows(D14, S.build(_fly()), now))
        assert BD.load_packages(s, D14) == []


def test_side_from_the_prints_own_quotes_beats_the_snapshot():
    """2026-12-19: tas_prints.bid / ask (each print's quote at trade time) give the mid on any strike."""
    quotes = {7200.0: (44.4, 45.6), 7250.0: (29.6, 30.8), 7300.0: (18.5, 19.7)}   # fly mid 3.70, half-spread 2.4
    pr = _fly()
    for p in pr:
        if p["strike"] in quotes:
            p["bid"], p["ask"] = quotes[p["strike"]]
    s = S.build(pr, {})[0]
    assert s["z"] == round((3.75 - 3.70) / 2.4, 3) and s["side"] == 0          # filled near mid: not a guess
    for p in pr:
        if p["strike"] == 7250.0:
            p["bid"], p["ask"] = 30.6, 31.0                                     # body quote higher -> fly mid 2.50
    s = S.build(pr, {})[0]
    assert s["side"] == 1                                                        # paid over mid -> bought
    pr[-2]["bid"] = None                                                         # one wing print without a quote
    t = datetime(2026, 12, 14, 15, 46, 53)
    snap = _quotes({7200: 45.05, 7250: 30.15, 7300: 19.10}, t)
    assert S.build(pr, snap)[0]["side"] == 0                                     # falls back to the snapshot


def test_long_keys_fit_the_columns():
    """2026-12-19 ship check: a 10+ leg package's key overflowed position_key String(200) and Postgres refused the
    day; every stored text must fit its column."""
    t = datetime(2026, 12, 15, 10, 24, 19)
    legs = [_p(t, 6000 + 100 * i, 1714, 50.0 + i, "big", date(2027, 5, 21), "C" if i % 2 else "P", spot=6978.0)
            for i in range(14)]
    st = S.build(legs)[0]
    assert len(st["position_key"]) <= S.KEY_MAX
    assert st["position_key"] == S.build(legs)[0]["position_key"]          # stable
    row = J.structure_rows(D15, [st], datetime(2026, 12, 19, 4, 0))[0]
    cols = {c.name: c.type for c in PosPackage.__table__.columns}
    for k, v in row.items():
        n = getattr(cols[k], "length", None)
        if n and isinstance(v, str):
            assert len(v) <= n, (k, len(v), n)
    sight = J.structure_sightings(None, D15, [st], datetime(2026, 12, 19, 4, 0))
    scols = {c.name: c.type for c in FlowPlayerSighting.__table__.columns}
    for r in sight:
        for k, v in r.items():
            n = getattr(scols[k], "length", None)
            if n and isinstance(v, str):
                assert len(v) <= n, (k, len(v), n)


def test_same_legs_same_millisecond_get_distinct_keys():
    now = datetime(2026, 12, 19, 4, 0)
    a = S.build(_fly())
    b = S.build([dict(p, leg_group="fly2") for p in _fly()])
    rows = J.structure_rows(D14, a + b, now)
    assert len({r["pkg_key"] for r in rows}) == 2
    with _db() as s:
        assert J.save(s, rows) == 2
        assert J.save(s, J.structure_rows(D14, a + b, now)) == 2               # re-run: same keys, no new rows
        assert len(s.scalars(select(PosPackage)).all()) == 2
