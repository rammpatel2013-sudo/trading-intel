"""ETF implied-vol tiles for the cockpit VIX tab (2026-12-14, cockpit clean-up Part C, Mithil: "we might add few more
etf. ibit etf for bitcoin ??" -> "all").

Cboe publishes no vol index for these funds, so the tiles use our own 30-day implied vol (compass_daily xv_iv30 /
iv30, the cross-asset board's loader). Nightly with the cross-asset vol report (no new task); written to
etf_vol.json in the cockpit data folder and shown under VIX > Curve & markets > Volatility across markets, group "ETF (our IV)".
Same row shape as the volx board rows so the page draws them with the same card. Descriptor only.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

ETFS: tuple[tuple[str, str], ...] = (
    ("IBIT", "Bitcoin (IBIT)"), ("SMH", "Semiconductors"), ("XLF", "Financials"), ("XLE", "Energy"),
    ("HYG", "High-yield credit"), ("FXI", "China large caps"),
)
OUT = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data" / "etf_vol.json"


def _pct(vals: list[float], v: float) -> float | None:
    return round(100.0 * sum(1 for x in vals if x <= v) / len(vals), 0) if len(vals) >= 60 else None


def rows_from(hist: dict) -> list[dict]:
    """hist = {sym: DataFrame(date, iv30, ...)} (cross_asset_data.load_iv_hist). IV in vol points."""
    out = []
    for sym, name in ETFS:
        h = hist.get(sym)
        if h is None or h.empty:
            continue
        s = [(d, float(v)) for d, v in zip(h["date"], h["iv30"], strict=False) if v == v and v is not None]
        if len(s) < 2:
            continue
        scale = 100.0 if s[-1][1] < 3 else 1.0   # fractions -> vol points
        ser = [(d, v * scale) for d, v in s]
        v = ser[-1][1]

        def back(n: int, ser: list = ser, v: float = v) -> float | None:
            return round(v - ser[-1 - n][1], 2) if len(ser) > n else None

        yr = [x for _, x in ser[-252:]]
        out.append({"s": sym, "name": name, "grp": "ETF (our IV)", "v": round(v, 2), "src": "close",
                    "d1": back(1), "d5": back(5), "d21": back(21), "pct": _pct(yr, v),
                    "spark": [round(x, 2) for _, x in ser[-60:]], "asof": str(ser[-1][0])})
    return out


def write(rows: list[dict], day: date, path: Path = OUT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"asof": day.isoformat(), "rows": rows,
                               "note": "our own 30-day implied vol (no Cboe index for these funds), nightly"},
                              separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    return path
