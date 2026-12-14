"""Cross-asset vol board - created 2026-12-10 (Moontower "Cross-Asset Volatility Daily" rebuilt on our data).

Mithil 12/10 14:50 "can we create this kind of report?" -> 14:59 "yes, full build with simulation first".
For ~19 ETFs (US indexes, world, Treasuries, credit, oil, gold, copper, euro, yen): 1-month implied vol against its own
year, against realized vol, against a year of realized outcomes (cone), weekly movers, term + skew curves, VIX / vol
of vol, cross-asset correlations. Numbers from Postgres only (vol/cross_asset_data.py); maths in vol/cross_asset.py
and vol/cross_asset_read.py; page in report_pages/cross_asset_vol.py (standard look, phone first, no scripts).

Writes: compass_daily xv_* for its names (rule 8), reports/cross_asset_vol.json (market-level read: gauges,
correlations, ✱ checks), reports/cross_asset_vol_<date>.html, one Telegram document. Descriptor only (rule 4).

Run (NAS, nightly, appended to "TI compass late" 18:50 - after the chain bank's 16:05 closing run and the compass
bars):  bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh cross_asset_vol_report
Options: --date YYYY-MM-DD  --no-push  --no-write  --out PATH
One-time (ship bat): --backfill 2026-11-20 2026-12-10  (own IV from the stored closing chains -> xv_iv30, xv_term)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import structlog

from trading_intel.vol import cross_asset as X
from trading_intel.vol import cross_asset_data as D
from trading_intel.vol import cross_asset_read as R

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[1]
Z_SYMS = ("SPY", "IEF", "USO", "GLD", "FXY", "LQD")


def _f(x: object) -> float | None:
    try:
        v = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return v if pd.notna(v) else None


def session_day(bars: dict[str, pd.DataFrame], want: date) -> date:
    spy = bars.get("SPY")
    if spy is None or spy.empty:
        return want
    days = [d for d in spy["date"] if d <= want]
    return max(days) if days else want


def z_lines(hist: dict[str, pd.DataFrame], day: date) -> dict[str, list]:
    out = {}
    for s in Z_SYMS:
        h = hist.get(s)
        if h is None or h.empty:
            continue
        iv = h.set_index("date")["iv30"].astype(float).dropna()
        iv = iv[iv.index <= day]
        mu = iv.rolling(X.TWO_YEARS, min_periods=X.MIN_Z_OBS).mean().shift(1)
        sd = iv.rolling(X.TWO_YEARS, min_periods=X.MIN_Z_OBS).std().shift(1)
        z = ((iv - mu) / sd).rolling(3, min_periods=1).mean().dropna().tail(X.YEAR)
        if len(z):
            out[s] = list(zip(z.index, z.astype(float), strict=False))
    return out


def us_lines(hist: dict[str, pd.DataFrame], day: date) -> dict:
    frames = {s: hist[s].set_index("date") for s in ("SPY", "IWM", "QQQ") if s in hist and len(hist[s])}
    if "SPY" not in frames:
        return {}
    dates = [d for d in frames["SPY"].index if d <= day][-X.YEAR:]

    def col(s: str, c: str) -> list[float | None]:
        f = frames.get(s)
        return [(_f(f.at[d, c]) * 100 if f is not None and d in f.index and _f(f.at[d, c]) is not None else None)
                for d in dates]

    out = {"dates": dates, **{s: col(s, "iv30") for s in ("SPY", "IWM", "QQQ")},
           **{f"{s}_skew": col(s, "skew25") for s in ("SPY", "IWM", "QQQ")}}
    for s in ("IWM", "QQQ"):
        out[f"{s}_SPY"] = [a - b if a is not None and b is not None else None for a, b in zip(out[s], out["SPY"],
                                                                                              strict=False)]
    return out


def vix_block(vix: pd.DataFrame, spy: pd.DataFrame | None, day: date) -> tuple[dict, dict]:
    v = vix[vix["date"] <= day].copy()
    if v.empty:
        return {}, {}
    v = v.set_index("date")
    vs = v["vix"].astype(float)
    rv_vix = X.vol_of(vs.dropna())
    tail = v.tail(X.YEAR)
    dates = list(tail.index)
    beta = pd.Series(dtype=float)
    if spy is not None and len(spy):
        px = pd.Series(spy["close"].astype(float).to_numpy(), index=list(spy["date"]))
        beta = X.spot_vol_beta(vs.dropna(), px).tail(X.YEAR)
    blk = {"dates": dates, "vix": [_f(x) for x in tail["vix"]], "vvix": [_f(x) for x in tail["vvix"]],
           "rv_vix": [_f(rv_vix.get(d)) for d in dates],
           "term": [(_f(a) - _f(b)) if _f(a) is not None and _f(b) is not None else None
                    for a, b in zip(tail["vix"], tail["vix6m"], strict=False)],
           "beta_dates": list(beta.index), "beta": [float(x) for x in beta]}
    last = v.iloc[-1]
    hist = vs.dropna()
    g = {"vix": _f(last["vix"]), "vvix": _f(last["vvix"]), "move": _f(v["move"].dropna().iloc[-1])
         if v["move"].notna().any() else None,
         "vix_pct": X.pct(hist.iloc[:-1].tail(X.YEAR).tolist(), _f(last["vix"])),
         "vix_1w": (_f(last["vix"]) - float(hist.iloc[-6])) if len(hist) > 6 and _f(last["vix"]) is not None else None}
    row = {c: _f(last[c]) for c in ("vix", "vxn", "rvx")}
    row["move"] = g["move"]
    return blk, {**g, "_row": row}


def collect(session, day: date) -> dict:  # noqa: ANN001
    since = day - timedelta(days=800)
    syms = list(X.SYMBOLS)
    bars = D.load_bars(session, syms, since, day)
    day = session_day(bars, day)
    hist = D.load_iv_hist(session, syms, since, day)
    liq = D.load_liquidity(session, syms, day)
    rows, us = {}, {"skew_now": {}, "skew_wk": {}, "term_now": {}, "term_wk": {}}
    for s in syms:
        ts_now = D.chain_ts(session, s, day)
        ts_wk = D.chain_ts(session, s, day - timedelta(days=7))
        cur = wk = None
        if ts_now is not None and ts_now.replace(tzinfo=None).date() >= day - timedelta(days=3):
            ch, spot = D.load_chain(session, s, ts_now)
            cur = X.curve(ch, spot, ts_now.replace(tzinfo=None).date())
        if ts_wk is not None and ts_wk != ts_now:
            ch, spot = D.load_chain(session, s, ts_wk)
            wk = X.curve(ch, spot, ts_wk.replace(tzinfo=None).date())
        rows[s] = R.name_read(s, day, bars.get(s), hist.get(s), cur, wk, liq.get(s))
        if s in ("SPY", "IWM"):
            for key, c in (("now", cur), ("wk", wk)):
                if c:
                    us[f"skew_{key}"][s] = {k: (v * 100 if v is not None else None) for k, v in c["skew"].items()}
                    us[f"term_{key}"][s] = {k: (v * 100 if v is not None else None) for k, v in c["term"].items()}
    vix_blk, g = vix_block(D.load_vix(session, since, day), bars.get("SPY"), day)
    vix_row = g.pop("_row", {})
    us["iv_lines"] = us_lines(hist, day)
    spy, iwm, qqq = rows["SPY"], rows["IWM"], rows["QQQ"]
    g.update(spy_skew=spy.get("skew25"), spy_ratio=spy.get("skew_ratio"), iwm_skew=iwm.get("skew25"),
             iwm_ratio=iwm.get("skew_ratio"),
             iwm_spy=(iwm["iv"] - spy["iv"]) * 100 if iwm.get("iv") and spy.get("iv") else None,
             qqq_spy=(qqq["iv"] - spy["iv"]) * 100 if qqq.get("iv") and spy.get("iv") else None,
             ief_bp=rows["IEF"].get("bp"), ief_rv_bp=rows["IEF"].get("rv_bp"),
             tlt_bp=rows["TLT"].get("bp"), tlt_rv_bp=rows["TLT"].get("rv_bp"))
    rets = X.returns(bars)
    labels = [lab for s, lab in X.CORR_SET]
    corr = {"labels": labels, "syms": [s for s, _ in X.CORR_SET], "matrix": X.corr_matrix(rets, [s for s, _ in X.CORR_SET])}
    roll = []
    for a, b, title in X.ROLL_PAIRS:
        rc = X.rolling_corr(rets, a, b).tail(X.YEAR)
        roll.append((title, list(zip(rc.index, rc.astype(float), strict=False))))
    marks = R.cross_checks(rows, vix_row)
    verdict, tone, lines = R.bottom_line(rows, g)
    ordered = [rows[s] for s in syms]
    return {"day": day, "rows": rows, "ordered": ordered, "gauges": g, "vix": vix_blk, "us": us,
            "zs": z_lines(hist, day), "corr": corr, "roll": roll, "marks": marks, "verdict": verdict, "tone": tone,
            "lines": lines, "hist_short": sum(1 for r in ordered if r["hist_n"] < 200)}


def own_iv_history(session, start: date, end: date, syms=X.SYMBOLS) -> list[dict]:  # noqa: ANN001
    """The board's own 1-month ATM IV (and 6M-1M term) for every stored closing chain in [start, end]."""
    out = []
    for s in syms:
        for ts in D.closing_runs(session, s, start, end):
            ch, spot = D.load_chain(session, s, ts)
            day = ts.replace(tzinfo=None).date()
            c = X.curve(ch, spot, day)
            t30, t182 = c["term"].get(30), c["term"].get(182)
            out.append({"symbol": s, "date": day, "xv_iv30": t30,
                        "xv_term": (t182 - t30) * 100 if t30 is not None and t182 is not None else None})
    return out


def backfill(session, start: date, end: date) -> int:  # noqa: ANN001
    from trading_intel.timeutils import eastern_now

    rows = own_iv_history(session, start, end)
    n = D.write_own_iv(session, rows, eastern_now().replace(microsecond=0, tzinfo=None))
    log.info("cross_asset_vol.backfill", start=str(start), end=str(end), rows=n)
    return n


def market_json(d: dict) -> dict:
    """The market-level read (not per name - those are compass_daily xv_*): gauges, correlation matrix, ✱ checks."""
    return {"date": d["day"].isoformat(), "verdict": d["verdict"], "lines": d["lines"],
            "gauges": d["gauges"], "corr": d["corr"], "marks": d["marks"],
            "signals": {r["sym"]: r["signal"] for r in d["ordered"] if r.get("signal")}}


def _etf_tiles(session, day: date) -> None:  # noqa: ANN001
    """2026-12-14: our own 30-day IV for IBIT / SMH / XLF / XLE / HYG / FXI -> cockpit VIX tab tiles (etf_vol.json)."""
    from trading_intel.vol import etf_vol_tiles as E

    try:
        hist = D.load_iv_hist(session, [s for s, _ in E.ETFS], day - timedelta(days=400), day)
        p = E.write(E.rows_from(hist), day)
        log.info("cross_asset_vol.etf_tiles", path=str(p))
    except Exception as exc:  # noqa: BLE001 - the tiles must never stop the board
        log.warning("cross_asset_vol.etf_tiles_failed", error=str(exc)[:200])


def build(session, day: date, *, write: bool = True, out: Path | None = None) -> tuple[Path, dict]:  # noqa: ANN001
    from trading_intel.report_pages.cross_asset_vol import render
    from trading_intel.timeutils import eastern_now

    d = collect(session, day)
    now = eastern_now().replace(microsecond=0, tzinfo=None)
    d["built"] = now.strftime("%Y-%m-%d %H:%M ET")
    if write:
        n = D.write_compass(session, d["day"], {s: R.compass_cols(r) for s, r in d["rows"].items()}, now)
        log.info("cross_asset_vol.compass", rows=n)
        jp = ROOT / "reports" / "cross_asset_vol.json"
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(market_json(d), default=str, indent=1), encoding="utf-8")
        _etf_tiles(session, d["day"])
    path = out or ROOT / "reports" / f"cross_asset_vol_{d['day']:%Y%m%d}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(d), encoding="utf-8")
    return path, d


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import eastern_today

    ap = argparse.ArgumentParser(prog="cross_asset_vol_report")
    ap.add_argument("--date", default="")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--backfill", nargs=2, metavar=("FROM", "TO"),
                    help="one-time: the board's own IV from every stored closing chain in the range, then exit")
    a = ap.parse_args(argv)
    st = get_settings()
    day = date.fromisoformat(a.date) if a.date else eastern_today()
    if a.backfill:
        with make_session_factory(st)() as session:
            n = backfill(session, date.fromisoformat(a.backfill[0]), date.fromisoformat(a.backfill[1]))
        print(f"cross asset vol back-fill: {n} rows")
        return 0
    with make_session_factory(st)() as session:
        path, d = build(session, day, write=not a.no_write, out=Path(a.out) if a.out else None)
    log.info("cross_asset_vol.done", day=str(d["day"]), path=str(path), names=len(d["rows"]),
             signals=sum(1 for r in d["ordered"] if r.get("signal")))
    print(f"cross asset vol: {path}")
    if not a.no_push:
        from trading_intel.clients.telegram import TelegramClient

        ok = TelegramClient(st).send_document(str(path), caption=f"Cross-asset vol {d['day']:%m/%d} - {d['verdict']}")
        print("telegram_sent=", ok)
    return 0


if __name__ == "__main__":
    sys.exit(main())
