"""2026-12-21: Convex volm = 0 on trading contracts, and vendor deltas frozen for hours (cvx_live.fill_volume / own_delta)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))
import cvx_live as L            # noqa: E402

PAR = ["bid_price", "ask_price", "volm", "day_volume", "oi", "delta", "volm_buy", "volm_sell"]


def _rec(scale=1.0, empty=((7345.0, "P"), (7365.0, "C"))):
    rows = []
    for i, k in enumerate(range(7300, 7405, 5)):
        legs = []
        for cp in "CP":
            v = 0 if (float(k), cp) in empty else 1000 + 10 * i
            legs.append([f".SPXW261221{cp}{k}", 1.0, 1.2, v, (1000 + 10 * i) * scale, 500, 0.4, v * 0.6, v * 0.4])
        rows.append([k, *legs])
    return {"params": PAR, "symbols": ["SPX"], "data": [{"spot": 7345.0, "chain": [[20808, rows]]}]}


def _book(rec):
    return L.decode(rec)["SPX"]["exps"][0][1]


def test_empty_volume_is_filled_and_stays_unsigned():
    b = _book(_rec())
    p = b[7345.0][1]
    assert p["volm"] == 1090 and p["_vfix"] == 1 and not p["volm_buy"] and not p["volm_sell"]
    assert b[7365.0][0]["volm"] == 1130 and "_vfix" not in b[7340.0][1] and b[7340.0][1]["volm"] == 1080


def test_yesterdays_day_volume_is_never_used():
    b = _book(_rec(scale=4.4))           # SPY 09:29 on 12/21: day_volume was 4.4x volm = still the prior day
    assert b[7345.0][1]["volm"] == 0 and "_vfix" not in b[7345.0][1]


def test_no_fill_without_enough_good_contracts():
    every = tuple((float(k), cp) for k in range(7300, 7405, 5) for cp in "CP")
    assert _book(_rec(empty=every))[7345.0][1]["volm"] == 0


def test_own_delta_replaces_a_frozen_vendor_delta():
    """Real 15:46 quotes: vendor said 7,315P -0.567 and 7,335C 0.274; price was 7,343.7 with 14 minutes left."""
    d = json.loads((ROOT / "tests" / "fixtures" / "live_close_20261221.json").read_text(encoding="utf-8"))["SPX"]
    F, T, iv0 = d["forward"], d["T_iv"], d["iv"]
    book, ivm = {}, {}
    for r in d["rows"]:
        c = {"bid_price": r["cB"], "ask_price": r["cA"], "oi": 100, "delta": r["cD"]}
        p = {"bid_price": r["pB"], "ask_price": r["pA"], "oi": 100, "delta": r["pD"]}
        book[float(r["k"])] = (c, p)
        ivm[(float(r["k"]), "C")] = L.implied(L.mid(c), F, r["k"], T, "C")
        ivm[(float(r["k"]), "P")] = L.implied(L.mid(p), F, r["k"], T, "P")
    rows, _ = L.tos_rows("SPX", d["spot"], book, T, iv0, ivm, F=F, Tiv=T)
    by = {r["k"]: r for r in rows}
    assert -0.02 < by[7315.0]["pD"] <= 0 and by[7335.0]["cD"] > 0.8 and 0.35 < by[7345.0]["cD"] < 0.5
    cds = [r["cD"] for r in rows]
    assert all(a >= b - 1e-6 for a, b in zip(cds, cds[1:]))              # falls strike by strike, no jumps
    assert all(abs(r["cD"] - r["pD"] - 1.0) < 1e-9 for r in rows)
    old, _ = L.tos_rows("SPX", d["spot"], book, T, iv0, ivm)             # without F / Tiv: the vendor's, as before
    assert {r["k"]: r for r in old}[7315.0]["pD"] == -0.567


# ------------------------------------------------------------------ 2026-12-21 16:42: optionsdata backup + OI-only books
import datetime as dt            # noqa: E402

import pytest                    # noqa: E402

NOW = dt.datetime(2026, 12, 21, 11, 0)


def _od_file(tmp_path, scale=1.0, made=NOW, k_empty=7345.0):
    rows = []
    for i, k in enumerate(range(7300, 7405, 5)):
        v = (1000 + 10 * i) * scale
        rows.append({"e": "2026-12-21", "k": float(k), "fam": "PM", "cV": v, "pV": v, "cOI": 5, "pOI": 5})
    (tmp_path / "od_vol.json").write_text(json.dumps({"generated": made.isoformat(), "SPX": {"spot": 7345.0, "rows": rows}}))


def _dec_without_day_volume():
    rec = _rec()
    i = PAR.index("day_volume")
    rec["params"] = [p for p in PAR if p != "day_volume"]
    for row in rec["data"][0]["chain"][0][1]:
        for leg in row[1:]:
            del leg[1 + i]
    return L.decode(rec)


def test_optionsdata_fills_what_convex_still_leaves_empty(tmp_path):
    dec = _dec_without_day_volume()
    book = dec["SPX"]["exps"][0][1]
    assert book[7345.0][1]["volm"] == 0
    _od_file(tmp_path)
    assert L.od_fill(dec, now=NOW, data_dir=str(tmp_path)) == 2
    assert book[7345.0][1]["volm"] == 1090 and book[7345.0][1]["_vfix"] == 2
    share = L.vol_sources([{"k": k} for k in book], book)
    assert share["optionsdata"] > 0 and share["convex day_volume"] == 0 and abs(sum(share.values()) - 100) < 0.2


@pytest.mark.parametrize("kw", [{"scale": 4.0}, {"made": NOW - dt.timedelta(minutes=30)}])
def test_optionsdata_is_not_used_when_it_disagrees_or_is_old(tmp_path, kw):
    dec = _dec_without_day_volume()
    _od_file(tmp_path, **kw)
    assert L.od_fill(dec, now=NOW, data_dir=str(tmp_path)) == 0


def test_no_backup_file_is_fine(tmp_path):
    assert L.od_fill(_dec_without_day_volume(), now=NOW, data_dir=str(tmp_path)) == 0


def test_volume_moves_the_0dte_flip_and_nothing_else():
    import sd_live as SL
    day = NOW.date()

    def legs(vol):
        out = []
        for e in (day, day + dt.timedelta(days=2)):
            for k in range(7000, 7701, 25):
                out.append({"e": e, "fam": "PM", "k": float(k), "cOI": 900 if k > 7300 else 100, "pOI": 900 if k <= 7300 else 100,
                            "cV": 0, "pV": vol if e == day and k == 7400 else 0, "cIV": 0.15, "pIV": 0.15, "cM": None, "pM": None})
        return out

    def flip(vol, basis):
        b, _ = SL.build_book(legs(vol), 7345.0, NOW, SL.D.LAST_RESORT, basis=basis)
        return SL.D.flip_scan(b, 5.0, 60.0, "gamma").official
    a, b = flip(0, "oi"), flip(60000, "oi")
    assert a is not None and a.price == b.price                       # open interest only: volume changes nothing
    c = flip(60000, "oiv")
    assert c is None or abs(c.price - a.price) > 5                    # the live 0DTE book moves
    assert SL.BASIS == {"0dte": "oiv", "0dte_oi": "oi", "week": "oiv", "week_oi": "oi", "month": "oi", "all": "oi"}


def test_todays_book_survives_a_stopped_convex_file(tmp_path):
    import sd_live as SL
    _od_file(tmp_path)
    od = json.loads((tmp_path / "od_vol.json").read_text())
    assert SL.backup_legs({"ts": "2026-12-21T10:59:05"}, od, "SPX", NOW) is None          # Convex is fresh
    legs, spot = SL.backup_legs({"ts": "2026-12-21T10:40:05"}, od, "SPX", NOW)
    assert spot == 7345.0 and len(legs) == 21 and legs[0]["cOI"] == 5
    assert SL.backup_legs({"ts": "2026-12-21T10:40:05"}, {**od, "generated": "2026-12-21T10:20:00"}, "SPX", NOW) is None
