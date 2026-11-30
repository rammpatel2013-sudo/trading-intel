"""Spot-vol regime label (2026-11-25, monday1 #23, McElligott gap G5).

Charlie McElligott reads every session through the joint move of price, implied vol and skew:

* spot up / vol down            -> normal carry rally (vol sellers in charge)
* spot up / vol up              -> upside chase: calls bid, dealers short upside gamma - rallies overshoot, then
                                   snap (worst into an OpEx gamma release)
* spot down / vol up, skew up   -> hedged sell-off: puts bid; several sessions in a row = vol-control and CTA
                                   de-risking regime
* spot down / vol up, skew flat -> vol catching up without a put bid - de-grossing more than hedging
* spot down / vol down, skew down -> "controlled demolition" (2022): beta sold for cash, hedges unwound - a slow
                                   bleed that only ends in a crash UP once positioning is light
* spot down / vol down, skew up -> orderly dip, hedges added cheaply

Inputs are banked daily closes (quotes_daily SPX, vix_data VIX, index_skew_daily 25-delta put/call IV ratio,
else the 25-delta risk reversal). Pure label + a reader; computed on read, nothing stored. Descriptor (rule 4).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

SPOT_EPS = 0.001   # |SPX move| under 0.1% = flat
VOL_EPS = 0.25     # |VIX change| under 0.25 pt = flat
SKEW_EPS = 1e-9

READS: dict[tuple[str, str, str], tuple[str, str]] = {
    ("up", "down", "*"): ("carry rally", "normal: price up, fear down - vol sellers in charge"),
    ("up", "up", "*"): ("upside chase", "price and fear up together: calls are being chased and dealers are short "
                                         "upside - rallies can overshoot then snap, worst into an option expiry"),
    ("down", "up", "up"): ("hedged sell-off", "puts bid as price falls; several days in a row = forced de-risking "
                                              "by vol-control and trend funds"),
    ("down", "up", "down"): ("de-grossing", "fear rising without a put bid - investors cutting positions more than "
                                            "hedging"),
    ("down", "down", "down"): ("controlled demolition", "price and fear falling together and hedges coming off - "
                                                         "selling stock for cash (2022 pattern); slow bleed"),
    ("down", "down", "up"): ("orderly dip", "price down, fear calm, hedges added cheaply"),
}


def _dir(x: float | None, eps: float) -> str:
    if x is None:
        return "?"
    return "up" if x > eps else "down" if x < -eps else "flat"


def label(spot_ret: float | None, d_vix: float | None, d_skew: float | None) -> dict[str, Any]:
    s, v, k = _dir(spot_ret, SPOT_EPS), _dir(d_vix, VOL_EPS), _dir(d_skew, SKEW_EPS)
    key = next((kk for kk in ((s, v, k), (s, v, "*")) if kk in READS), None)
    name, read = READS[key] if key else ("mixed", "price or vol flat - no clear regime")
    return {"spot": s, "vol": v, "skew": k, "name": name, "read": read}


def series_labels(dates: Sequence[date], spx: Sequence[float | None], vix: Sequence[float | None],
                  skew: Sequence[float | None]) -> list[dict[str, Any]]:
    """Day-by-day labels for aligned series (oldest first)."""
    out = []
    for i in range(1, len(dates)):
        r = (spx[i] / spx[i - 1] - 1.0) if spx[i] and spx[i - 1] else None
        dv = (vix[i] - vix[i - 1]) if vix[i] is not None and vix[i - 1] is not None else None
        dk = (skew[i] - skew[i - 1]) if skew[i] is not None and skew[i - 1] is not None else None
        out.append({"date": dates[i], "spx_ret": r, "d_vix": dv, "d_skew": dk, **label(r, dv, dk)})
    return out


def streak(labels: Sequence[dict[str, Any]]) -> int:
    """How many sessions in a row the latest label has held."""
    if not labels:
        return 0
    n, last = 0, labels[-1]["name"]
    for row in reversed(labels):
        if row["name"] != last:
            break
        n += 1
    return n


def read_regime(session: Any, days: int = 30) -> dict[str, Any]:  # noqa: ANN401
    """Latest label + 1-day / 3-day reads + streak, from the banked closes (no vendor call)."""
    from sqlalchemy import select

    from trading_intel.memory.models import IndexSkewDaily, QuoteDaily, VixData

    spx = dict(session.execute(select(QuoteDaily.date, QuoteDaily.close).where(QuoteDaily.symbol == "SPX")
                               .order_by(QuoteDaily.date.desc()).limit(days)).all())
    vix = dict(session.execute(select(VixData.date, VixData.vix).where(VixData.vix.isnot(None))
                               .order_by(VixData.date.desc()).limit(days)).all())
    sk_rows = session.execute(select(IndexSkewDaily.date, IndexSkewDaily.spx_skew_ratio_30d,
                                     IndexSkewDaily.spx_rr_25d_30d).order_by(IndexSkewDaily.date.desc())
                              .limit(days)).all()
    skew = {d: (ratio if ratio is not None else rr) for d, ratio, rr in sk_rows}
    ds = sorted(set(spx) & set(vix))
    if len(ds) < 2:
        return {"found": False, "reason": "need two sessions with both an SPX close and a VIX close"}
    labs = series_labels(ds, [spx[d] for d in ds], [vix[d] for d in ds], [skew.get(d) for d in ds])
    three = None
    if len(ds) >= 4:
        a, b = ds[-4], ds[-1]
        r3 = spx[b] / spx[a] - 1.0
        dk3 = (skew[b] - skew[a]) if skew.get(a) is not None and skew.get(b) is not None else None
        three = {"from": a, "to": b, "spx_ret": r3, "d_vix": vix[b] - vix[a], "d_skew": dk3,
                 **label(r3, vix[b] - vix[a], dk3)}
    return {"found": True, "asof": ds[-1], "today": labs[-1], "three_day": three, "streak": streak(labs),
            "history": labs[-10:], "skew_source": "25d put/call IV ratio (else 25d risk reversal)"}
