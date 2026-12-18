"""tests for strategies/wall_absorption.py (2026-12-17): the live absorption-at-a-wall alert."""

from datetime import datetime, timedelta

from trading_intel.strategies import wall_absorption as wa

T0 = datetime(2026, 12, 17, 10, 0, 0)


def _path(points: list[tuple[int, float, float, float]]) -> list[dict]:
    """points: (second offset, price, buy contracts, sell contracts) -> one row per second, price stepped."""
    rows = []
    for (t0, px, b, s), nxt in zip(points, points[1:] + [(points[-1][0] + 1, 0, 0, 0)], strict=False):
        for t in range(t0, nxt[0]):
            rows.append({"ts": T0 + timedelta(seconds=t), "last": px, "buy_vol": b, "sell_vol": s, "vol": b + s})
    return rows


def _run(rows: list[dict], walls: list[dict], det: wa.Detector, until: int) -> list[dict]:
    out = []
    for t in range(0, until, 5):
        now = T0 + timedelta(seconds=t)
        out += det.step([r for r in rows if r["ts"] <= now], now, walls)
    return out


def _put_case() -> list[dict]:
    # drift down to 7,200, sellers hammer 7,200 for 3 minutes (no new low), then price rips back to 7,206,
    # later breaks the wall
    return _path([(0, 7210, 5, 5), (120, 7205, 2, 8), (240, 7200, 2, 22), (420, 7201, 3, 12), (480, 7206, 10, 2),
                  (700, 7208, 5, 5), (1000, 7193, 2, 10), (1100, 7193, 5, 5)])


PUT_WALL = [{"side": "put", "book": "0DTE", "fut": 7197.0, "idx": 7130.0}]


def test_put_wall_absorption_confirms_then_fails() -> None:
    det = wa.Detector("ES")
    evs = _run(_put_case(), PUT_WALL, det, 1100)
    kinds = [(e["kind"], e["side"]) for e in evs]
    assert kinds == [("confirmed", "put"), ("failed", "put")]
    c = evs[0]
    assert c["ext"] == 7200 and c["net"] >= 2000 and c["px"] >= 7204
    assert c["invalid"] == 7194.0
    assert det.status()["events"][0]["ts"].count(":") == 2


def test_no_alert_when_the_wall_jumps_under_an_old_low() -> None:
    det = wa.Detector("ES")
    rows = _put_case()
    far = [{"side": "put", "book": "0DTE", "fut": 7170.0, "idx": 7100.0}]
    evs = []
    for t in range(0, 1100, 5):
        now = T0 + timedelta(seconds=t)
        walls = far if t < 450 else PUT_WALL          # the wall moves up to the low only after it printed
        evs += det.step([r for r in rows if r["ts"] <= now], now, walls)
    assert evs == []


def test_no_alert_without_heavy_selling_or_outside_the_cash_session() -> None:
    quiet = _path([(0, 7210, 5, 5), (240, 7200, 5, 5), (480, 7206, 5, 5), (700, 7208, 5, 5)])
    assert _run(quiet, PUT_WALL, wa.Detector("ES"), 700) == []
    det = wa.Detector("ES")
    rows = [dict(r, ts=r["ts"].replace(hour=8)) for r in _put_case()]
    now = T0.replace(hour=8) + timedelta(seconds=600)
    assert det.step(rows, now, PUT_WALL) == []


def test_call_wall_is_the_mirror() -> None:
    rows = _path([(0, 7190, 5, 5), (120, 7195, 8, 2), (240, 7200, 22, 2), (420, 7199, 12, 3), (480, 7194, 2, 10),
                  (700, 7192, 5, 5)])
    walls = [{"side": "call", "book": "Week", "fut": 7203.0, "idx": 7140.0}]
    evs = _run(rows, walls, wa.Detector("ES"), 700)
    assert [(e["kind"], e["side"], e["book"]) for e in evs] == [("confirmed", "call", "Week")]
    assert "trapped" in wa.alert_text(evs[0], "SPX")


def test_one_alert_per_wall_and_restart_safety() -> None:
    det = wa.Detector("ES")
    det.seen = wa.seen_from_rows([{"kind": "confirmed", "side": "put", "wall": 7197.0}])
    two_books = PUT_WALL + [{"side": "put", "book": "Week", "fut": 7198.0, "idx": 7131.0}]
    assert _run(_put_case(), two_books, det, 900) == []


def test_walls_from_opt_uses_basis_and_skips_stale_levels() -> None:
    now = datetime(2026, 12, 17, 11, 0, 0)
    opt = {"SPX": {"found": True, "asof": "2026-12-17T10:59:30",
                   "zero": {"put_wall": 7130, "call_wall": 7150}, "week": {"put_wall": 7100, "call_wall": None}},
           "NDX": {"found": True, "age_s": 900, "zero": {"put_wall": 27200, "call_wall": 27400}}}
    w = wa.walls_from_opt("ES", opt, {"ES": 65.5, "NQ": 290.0}, now)
    assert {(x["side"], x["book"], x["fut"]) for x in w} == {("put", "0DTE", 7195.5), ("call", "0DTE", 7215.5),
                                                              ("put", "Week", 7165.5)}
    assert wa.walls_from_opt("NQ", opt, {"ES": 65.5, "NQ": 290.0}, now) == []      # NDX quotes 15 min old
    old = dict(opt, SPX=dict(opt["SPX"], asof="2026-12-17T10:40:00"))
    assert wa.walls_from_opt("ES", old, {"ES": 65.5}, now) == []
    assert wa.walls_from_opt("ES", opt, {"ES": None}, now) == []


def test_signal_row_shape() -> None:
    ev = {"kind": "confirmed", "symbol": "NQ", "side": "put", "wall": 27494.4, "ts": T0, "t_ext": T0, "net": 500}
    row = wa.signal_row(ev)
    assert row["signal_type"] == "wall_absorption" and row["symbol"] == "NQ"
    assert row["payload"]["ts"] == "10:00:00"
