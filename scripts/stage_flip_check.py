#!/usr/bin/env python
"""stage_flip_check.py - 2026-12-22, Claude for Mithil. One-time check before stages go on 20-minute charts:
how often does the one stage rule flip on 20-minute bars, and what did price do after a flip?

    run_script.sh stage_flip_check            150 stocks ($20M+ a day, drawn at random), ~3 months, ~10 minutes

20-minute bars are built from FMP 5-minute bars (regular hours). Writes data/charts/stage_check.json. No database.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parent), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
DATA = HERE / "cvxmap" / "data" / "charts"
BARS_A_DAY = 20


def to20(rows: Sequence[dict]) -> dict[tuple[str, int], list[float]]:
    """5-minute rows (any order) -> {(day, slot 0-19): [high, close, volume]}, 9:30 to 16:00 only."""
    out: dict[tuple[str, int], list[float]] = {}
    for r in sorted(rows, key=lambda x: x["date"]):
        m = int(r["date"][11:13]) * 60 + int(r["date"][14:16]) - 570
        if not 0 <= m < 390 or not r.get("close"):
            continue
        b = out.setdefault((r["date"][:10], m // 20), [0.0, 0.0, 0.0])
        b[0], b[1], b[2] = max(b[0], float(r.get("high") or r["close"])), float(r["close"]), b[2] + float(r.get("volume") or 0)
    return out


def measure(c: np.ndarray, stage: np.ndarray, horizons: Sequence[int] = (3, 20, 60)) -> dict:
    """Flips a day, how fast a new Stage 2 is lost, and the move after it against the average stock of the sample."""
    ok = stage > 0
    was, now = ok[:-1] & ok[1:], stage[1:] != stage[:-1]
    out: dict = {"flips_per_stock_per_day": round(float((was & now).sum() / max(1, ok.sum()) * BARS_A_DAY), 2)}
    new = {s: was & now & (stage[1:] == s) for s in (2, 4)}
    ii, jj = np.nonzero(new[2])
    held = [next((k for k in range(1, 14) if stage[i + 1 + k, j] != 2), 99) for i, j in zip(ii, jj, strict=True)
            if i + 14 < len(stage)]
    out["new_stage2"] = len(ii)
    out["lost_within_5_bars_pct"] = round(100 * float(np.mean(np.array(held) <= 5)), 0) if held else None
    out["lost_within_13_bars_pct"] = round(100 * float(np.mean(np.array(held) <= 13)), 0) if held else None
    for k in horizons:
        f = np.full(c.shape, np.nan)
        with np.errstate(all="ignore"):
            f[:-k] = np.clip(c[k:] / c[:-k] - 1, -0.4, 0.4)
        f[~ok] = np.nan
        cnt = np.isfinite(f).sum(axis=1)
        x = f - (np.nansum(f, axis=1) / np.maximum(cnt, 1))[:, None]
        for s, e in new.items():
            v = x[1:][e]
            v = v[np.isfinite(v)]
            out[f"stage{s}_after_{k}_bars_pct"] = [round(100 * float(v.mean()), 3), len(v)] if len(v) else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--stocks", type=int, default=150)
    ap.add_argument("--days", type=int, default=90)
    a = ap.parse_args()
    from stock_feed import RateLimiter

    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.scans import stages as ST

    ix = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
    pool = [s for k, s in enumerate(ix["s"][:ix["stocks"]]) if (ix["t"]["dv"][k] or 0) >= 20 and (ix["t"]["px"][k] or 0) >= 5]
    syms = ["SPY", *sorted(random.Random(20261222).sample(pool, min(a.stocks, len(pool))))]
    end = date.fromisoformat(ix["day"])
    cv, lim = CVForgeClient(get_settings(), timeout=30), RateLimiter(120)

    def one(sym: str) -> tuple[str, dict]:
        got: dict = {}
        for k in range(0, a.days, 15):
            hi = end - timedelta(days=k)
            try:
                lim.wait()
                got.update(to20(cv.fmp("historical-chart/5min", {
                    "symbol": sym, "from": str(hi - timedelta(days=14)), "to": str(hi)}) or []))
            except Exception as exc:  # noqa: BLE001 - a gap, counted below
                print(f"flip_check {sym} {hi} {type(exc).__name__}", flush=True)
        return sym, got

    with ThreadPoolExecutor(4) as ex:
        res = dict(ex.map(one, syms))
    keys = sorted(res["SPY"])
    out: dict = {"day": ix["day"], "stocks": len(syms) - 1, "bars": len(keys), "days": len({d for d, _ in keys})}
    if len(keys) > 200:
        g = np.full((3, len(keys), len(syms)), np.nan)
        for j, s in enumerate(syms):
            for i, k in enumerate(keys):
                if k in res[s]:
                    g[:, i, j] = res[s][k]
        r = ST.run(g[0], g[1], g[2], g[1][:, 0])
        out.update(measure(g[1][:, 1:], r["stage"][:, 1:]))
    else:
        out["error"] = "the vendor sent too few 5-minute bars"
    (DATA / "stage_check.json").write_text(json.dumps(out), encoding="utf-8")
    print("flip_check.done", json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
