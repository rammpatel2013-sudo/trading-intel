"""Variance stack history for the cockpit VIX tab (2026-12-14, cockpit clean-up Part B, Mithil's ask).

How much of the stocks' own variance reaches the index, day by day:
    share = VIX^2 / VIXEQ^2          (VIXEQ = Cboe S&P 500 constituent vol index; the rest is dispersion, DSPX)
High share = correlation is carrying single-stock moves into the index (the market moves as one).

Lines on the chart (one value each, from the trailing year of the history itself, no fixed numbers):
    normal = median share of the last 252 sessions, stress = 90th percentile.
Zone per day: calm under normal, fragile normal..stress, stress at or over stress (line grey / amber / red).
Shade = sessions where COR1M sits 2+ points over COR3M (near-term correlation bid over the longer one).

Reads index_skew_daily (vixeq, dspx, cor1m, cor3m) and vix_data (VIX close, its one owner). Read only, no new table.
Writes var_stack.json into the cockpit data folder (a writer, not a reader). Built at the end of the evening index_skew job; manual refresh:
    bash scripts/nas/run_job.sh var_stack
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)

HISTORY_FROM = date(2021, 6, 1)
YEAR = 252
COR_GAP = 2.0  # COR1M this many points over COR3M = shaded
OUT_NAME = "var_stack.json"
COCKPIT_DATA = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data"


def _q(vals: list[float], p: float) -> float | None:
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def zone(share: float, normal: float | None, stress: float | None) -> str:
    if normal is None or stress is None:
        return "calm"
    if share >= stress:
        return "stress"
    if share >= normal:
        return "fragile"
    return "calm"


def build_from_rows(rows: list[tuple], vix: dict[date, float]) -> dict:
    """rows = (date, vixeq, dspx, cor1m, cor3m) sorted by date; vix = {date: VIX close}."""
    series: list[dict] = []
    for d, eq, ds, c1, c3 in rows:
        v = vix.get(d)
        if v is None or eq is None or eq <= 0:
            continue
        sh = 100.0 * (v * v) / (eq * eq)
        series.append(
            {
                "d": d.isoformat(),
                "vix": round(v, 2),
                "vixeq": round(eq, 2),
                "dspx": None if ds is None else round(ds, 2),
                "cor1m": None if c1 is None else round(c1, 2),
                "cor3m": None if c3 is None else round(c3, 2),
                "share": round(sh, 2),
                "gap": c1 is not None and c3 is not None and (c1 - c3) >= COR_GAP,
            }
        )
    last_year = [r["share"] for r in series[-YEAR:]]
    normal = _q(last_year, 0.5)
    stress = _q(last_year, 0.9)
    for r in series:
        r["zone"] = zone(r["share"], normal, stress)
    last = series[-1] if series else None
    return {
        "asof": last["d"] if last else None,
        "normal": None if normal is None else round(normal, 2),
        "stress": None if stress is None else round(stress, 2),
        "p75": None if not last_year else round(_q(last_year, 0.75), 2),
        "cor_gap": COR_GAP,
        "rule": "share = VIX^2 / VIXEQ^2; normal = 1-year median, stress = 1-year 90th percentile; "
        "shade = COR1M 2+ points over COR3M",
        "series": series,
    }


def build(session: Any, since: date = HISTORY_FROM) -> dict:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import IndexSkewDaily as S
    from trading_intel.memory.models import VixData

    rows = session.execute(
        select(S.date, S.vixeq, S.dspx, S.cor1m, S.cor3m).where(S.date >= since).order_by(S.date)
    ).all()
    vix = {
        d: float(v)
        for d, v in session.execute(select(VixData.date, VixData.vix).where(VixData.date >= since)).all()
        if v is not None
    }
    return build_from_rows([tuple(r) for r in rows], vix)


def write_json(obj: dict, data_dir: Path = COCKPIT_DATA, name: str = OUT_NAME) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    out = data_dir / name
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out)
    return out


def run(session: Any, data_dir: Path = COCKPIT_DATA) -> dict:  # noqa: ANN401
    obj = build(session)
    path = write_json(obj, data_dir)
    log.info("var_stack.written", path=str(path), days=len(obj["series"]), normal=obj["normal"], stress=obj["stress"])
    return obj


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    session_factory = make_session_factory(get_settings())
    with session_factory() as session:
        obj = run(session)
    last = obj["series"][-1] if obj["series"] else {}
    print(f"var_stack.json: {len(obj['series'])} days, last {last.get('d')} share {last.get('share')} zone {last.get('zone')}")


if __name__ == "__main__":
    main()
