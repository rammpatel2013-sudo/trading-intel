"""VOL BOARD — spot / skew30 / ATM fixed-strike vol + realized skew + CM term structure.

Ports the cvforge browser board into a Telegram-deliverable trading-intel report.
Three panels:
  1. SPOT - SKEW30 - FIXED STRIKE VOL  (one contract, re-marked day by day)
  2. REALIZED SKEW                     (implied vs realized slope, R2, lambda)
  3. TERM STRUCTURE                    (CM IV30..IV360, live vs trailing quartiles)

PHONE RULE: rendered ENTIRELY server-side - every element is a static HTML/SVG
string, NO <script>, NO CDN - so it opens in Telegram's in-app viewer. The
browser app it replaces drew its charts client-side, which is exactly why it
never rendered on mobile.

Descriptor / research only - nothing here writes to ``signals`` (rule 4).

Run:
    python scripts/vol_board_report.py TLT            # build + push
    python scripts/vol_board_report.py TLT --no-push
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
from pathlib import Path

import numpy as np
import structlog

from trading_intel.vol import vol_board_data as D
from trading_intel.vol.vol_board import (
    MIN_R2, TENORS, classify, implied_skew, quartiles, realized_skew, skew_lambda,
)

log = structlog.get_logger(__name__)

def collect(symbol: str, *, settings=None, days: int = 400, session=None) -> dict:  # noqa: ANN001
    """Everything the board shows, as plain data (2026-12-04: split from the page so the page is report_pages)."""
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings

    st = settings or get_settings()
    client = CVForgeClient(st)
    ref = dt.date.today()
    sym = symbol.upper()

    spot, rows = D.fetch_chain(client, sym)
    cur = D.current_curve(rows, spot, ref)
    hist = D.build_history(client, sym, rows, spot, ref, days=days, max_exp=8, per_exp=3)
    exp, strike, fs = "", 0.0, {}
    cands = []
    for tgt in (30, 45, 21):
        cands += D.focus_candidates(rows, spot, ref, target_dte=tgt, n=4)
    for cand_exp, cand_k in dict.fromkeys(cands):
        series = D.fixed_strike_series(client, sym, cand_exp, cand_k, ref, days=60)
        if len(series) > len(fs):
            exp, strike, fs = cand_exp, cand_k, series
        if len(fs) >= 15:
            break

    if session is not None:
        sk = D.fetch_skew30(session, sym, days=60)
    else:
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(st)() as s:
            sk = D.fetch_skew30(s, sym, days=60)

    dates = sorted(set(fs) & set(hist.index)) if not hist.empty else sorted(fs)
    dates = dates[-30:] if dates else sorted(fs)[-30:]
    fs_iv = [fs[d] for d in dates]
    sp = [float(hist.loc[d, "spot"]) if (not hist.empty and d in hist.index) else math.nan for d in dates]
    s0 = next((v for v in sp if math.isfinite(v)), math.nan)
    spot_cum = [((v / s0 - 1) * 100 if math.isfinite(v) and math.isfinite(s0) else None) for v in sp]
    skew_line = [sk.get(d) for d in dates]

    im, im_r2 = implied_skew(rows, spot)
    rs = rs_r2 = lam = None
    hist_pts: list[tuple[float, float, int]] = []
    if not hist.empty and 30 in hist.columns:
        h = hist.dropna(subset=[30]).tail(63)
        if len(h) > 5:
            sv = h["spot"].to_numpy(dtype=float)
            iv = h[30].to_numpy(dtype=float)
            ret = np.diff(sv) / sv[:-1] * 100.0
            rs, rs_r2 = realized_skew(ret, np.diff(iv))
            lam = skew_lambda(rs, im)
            m = len(h)
            for i, (_d, r_) in enumerate(h.iterrows()):
                hist_pts.append((float(r_["spot"]), float(r_[30]), 0 if i >= m - 21 else (1 if i >= m - 42 else 2)))
    smile = D.otm_smile(rows, spot, exp)
    qs = {t: (quartiles(hist[t].to_numpy(dtype=float)) if (not hist.empty and t in hist.columns) else None)
          for t in TENORS}
    read = classify(lam, cur, qs, r2=rs_r2)
    span = f"{hist.index.min()} → {hist.index.max()}" if not hist.empty else "n/a"
    return {"symbol": sym, "spot": float(spot), "ref": ref.isoformat(), "exp": exp, "strike": float(strike or 0),
            "dates": [str(d) for d in dates], "fs_iv": [float(v) for v in fs_iv], "spot_cum": spot_cum,
            "skew30": [None if v is None or not math.isfinite(v) else float(v) for v in skew_line],
            "smile": [(float(a), float(b)) for a, b in smile], "hist_pts": hist_pts,
            "implied": im, "implied_r2": im_r2, "realized": rs, "realized_r2": rs_r2, "lam": lam, "min_r2": MIN_R2,
            "cur": {int(k): (None if v is None else float(v)) for k, v in cur.items()},
            "qs": {int(k): v for k, v in qs.items()}, "tenors": list(TENORS),
            "headline": read.headline, "narrative": read.narrative, "span": span}


def build(symbol: str, *, out_path: str | None = None, settings=None, days: int = 400) -> str:  # noqa: ANN001
    from trading_intel.report_pages.vol_board import render

    data = collect(symbol, settings=settings, days=days)
    out = Path(out_path) if out_path else (Path(__file__).resolve().parents[1] / "reports") / \
        f"{data['symbol']}_vol_board_{data['ref']}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding="utf-8")
    return str(out)


def main() -> None:
    structlog.configure(processors=[structlog.processors.add_log_level,
                                    structlog.processors.TimeStamper(fmt="iso"),
                                    structlog.processors.JSONRenderer()])
    ap = argparse.ArgumentParser(description="Build the vol board report.")
    ap.add_argument("symbol", nargs="?", default="SPY")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--days", type=int, default=400)
    a = ap.parse_args()
    from trading_intel.config import get_settings

    st = get_settings()
    path = build(a.symbol, out_path=a.out, settings=st, days=a.days)
    print(f"vol board: {path}")
    if not a.no_push:
        from trading_intel.clients.telegram import TelegramClient

        print("telegram_sent=", TelegramClient(st).send_document(
            path, caption=f"{a.symbol.upper()} Vol Board - spot/skew30/fixed-strike vol, realized skew, CM term"))


if __name__ == "__main__":
    main()
