"""SPX vol regime & skew monitor in the standard look (2026-12-04). Data = scripts/vol_regime_report._collect."""

from __future__ import annotations

from datetime import date
from typing import Any

from trading_intel import report_style as rs

_WIN = 20


def _weekday(iso: str) -> bool:
    try:
        return date.fromisoformat(iso[:10]).weekday() < 5
    except (ValueError, TypeError):
        return True


def _series(rows: list[dict[str, Any]], dkey: str, vkey: str, scale: float = 1.0) -> tuple[list[str], list[float]]:
    out = [(str(r[dkey])[5:10].replace("-", "/"), float(r[vkey]) * scale) for r in rows
           if r.get(dkey) is not None and r.get(vkey) is not None and _weekday(str(r[dkey]))][-_WIN:]
    return [d for d, _ in out], [v for _, v in out]


def _latest(rows: list[dict[str, Any]], key: str) -> Any:
    return next((r[key] for r in reversed(rows) if r.get(key) is not None), None)


def _pchip(p: float | None) -> tuple[str, str] | None:
    if p is None:
        return None
    return (f"{p * 100:.0f}th pct", "r" if p >= 0.85 else "g" if p <= 0.15 else "n")


def render(data: dict[str, Any]) -> str:
    skew, vixr, iv_rows, iv_latest = data["skew"], data["vix"], data["iv_rows"], data["iv_latest"]
    asof = str((skew[-1].get("date") if skew else "") or (vixr[-1].get("date") if vixr else ""))[:10]
    p_rr, p_sdex = _latest(skew, "spx_rr_pctile_252d"), _latest(skew, "sdex_pctile_252d")
    p_cor, p_dspx = _latest(skew, "cor1m_pctile_252d"), _latest(skew, "dspx_pctile_252d")
    vix_x, vix = _series(vixr, "date", "vix")
    _, vrp = _series(vixr, "date", "vrp")
    _, cor1 = _series(skew, "date", "cor1m")
    if p_rr is not None and p_rr >= 0.8:
        title, tone = f"Puts expensive - skew {p_rr * 100:.0f}th percentile", "r"
    elif p_rr is not None and p_rr <= 0.2:
        title, tone = f"Puts cheap - skew {p_rr * 100:.0f}th percentile", "g"
    else:
        title, tone = "Skew in its normal range", "n"
    vrp_now = vrp[-1] if vrp else None
    pill = (("Options cheap vs realized moves", "r") if vrp_now is not None and vrp_now < 0
            else ("Options priced above realized moves", "g") if vrp_now is not None else None)
    tiles = [(f"{p_rr * 100:.0f}th" if p_rr is not None else "–", "SPX 25Δ skew pct (1y)"),
             (rs.num(vix[-1] if vix else None, 1), "VIX"), (rs.num(vrp_now, 1, True), "vol risk premium"),
             (rs.num(cor1[-1] if cor1 else None, 1), "implied corr 1M")]
    hero = rs.hero(f"SPX vol regime · {asof} close · {('puts rich' if tone == 'r' else 'puts cheap' if tone == 'g' else 'skew normal')}",
                   title, tiles, pill)

    def cell(title_: str, rows: list[dict[str, Any]], dkey: str, vkey: str, c: str, fmt: str, *, scale: float = 1.0,
             pct: float | None = None, second: str | None = None) -> str:
        xs, ys = _series(rows, dkey, vkey, scale)
        ys2 = _series(rows, dkey, second)[1] if second else None
        return rs.mini(title_, ys, c, fmt.format(ys[-1]) if ys else "–", _pchip(pct), ys2,
                       [xs[0], xs[-1]] if xs else ())

    spx_iv = [r for r in iv_rows if r.get("symbol") == "SPX"]
    grid = rs.minis([
        cell("SPX 25Δ RR (iv_tenor)", spx_iv, "ts", "rr_25d", "r", "{:.1f} pt", scale=100.0),
        cell("SPX 25Δ RR (index)", skew, "date", "spx_rr_25d_30d", "r", "{:.1f}", scale=100.0, pct=p_rr),
        cell("CBOE SKEW", skew, "date", "cboe_skew", "r", "{:.0f}"),
        cell("SDEX", skew, "date", "sdex", "r", "{:.1f}", pct=p_sdex),
        cell("VIX", vixr, "date", "vix", "a", "{:.1f}"),
        cell("Vol risk premium", vixr, "date", "vrp", "a", "{:+.1f}"),
        cell("VVIX / VIX", skew, "date", "vvix_vix_ratio", "p", "{:.2f}"),
        cell("Tail-hedge score", skew, "date", "vix_tail_hedging_score", "p", "{:.2f}"),
        cell("Implied corr 1M (dash 3M)", skew, "date", "cor1m", "g", "{:.1f}", pct=p_cor, second="cor3m"),
        cell("DSPX dispersion", skew, "date", "dspx", "g", "{:.1f}", pct=p_dspx)])
    secs = [rs.section(f"Trends · last {_WIN} sessions", "Read the slope first. Dot = today; arrow = start → end.",
                       grid)]
    xa = []
    for r in sorted(iv_latest, key=lambda x: {"SPX": 0, "SPY": 1, "QQQ": 2}.get(x.get("symbol"), 9)):
        p25, p15, rr = r.get("iv_put_25d"), r.get("iv_put_15d"), r.get("rr_25d")
        conv = (p15 / p25) if p25 and p15 else None
        xa.append((str(r.get("symbol")), (rr or 0) * 100, "r", f"{(rr or 0) * 100:.1f} pt · deep puts {rs.num(conv, 2)}×"))
    if xa:
        secs.append(rs.section("Skew by index", "25Δ risk reversal (vol pts). Deep puts = 15Δ ÷ 25Δ put IV (>1 = bid).",
                               rs.hbars(xa, lab_w=44)))
    vl = vixr[-1] if vixr else {}
    curve = [(lab, vl.get(k), "b") for lab, k in (("9D", "vix9d"), ("1M", "vix"), ("3M", "vix3m"), ("6M", "vix6m"))
             if isinstance(vl.get(k), (int, float))]
    if curve:
        secs.append(rs.section("VIX term structure", "Rising left to right = calm (contango).", rs.columns(curve)))
    kv = rs.kv([("VVIX", f"<b>{rs.num(_latest(skew, 'vvix'), 1)}</b> vol of vol"),
                ("VVIX / VIX", f"<b>{rs.num(_latest(skew, 'vvix_vix_ratio'), 2)}</b> demand for convexity"),
                ("Corr 1M / 3M", f"<b>{rs.num(_latest(skew, 'cor1m'), 1)} / {rs.num(_latest(skew, 'cor3m'), 1)}</b>"),
                ("DSPX", f"<b>{rs.num(_latest(skew, 'dspx'), 1)}</b> dispersion"),
                ("Tail hedge", f"<b>{rs.num(_latest(skew, 'vix_tail_hedging_score'), 2)}</b> re-hedging pressure")])
    gaps = rs.rows([("•", "n", "10Δ put convexity", "iv_tenor has 15/25Δ only"),
                    ("•", "n", "RTY 1M IV and RTY − SPX", "no IWM / RUT in iv_tenor"),
                    ("•", "n", "Skew / term to 1 year", "iv_tenor tops at 3M")])
    secs.append(rs.section("More", "", rs.details("Latest values", f'<div class="card">{kv}</div>')
                           + rs.details("Data gaps vs the CBOE post", gaps)))
    foot = ("Sources: get_index_skew, get_iv_tenor (SPX / QQQ / SPY 30d), get_vix. Percentiles over 252 sessions. "
            "The two 25Δ RR measures can disagree; both are shown. Descriptor, not a signal.")
    return rs.page(f"SPX vol regime {asof}", hero, secs, foot)
