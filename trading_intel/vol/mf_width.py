"""Model-free 0DTE width for the Density cone + its nightly score (2026-12-14, cockpit clean-up Part C, Mithil).

Width choices on Density: Straddle (default) · VIX · Model-free. Model-free = the VIX-style variance of today's
expiry from every quoted strike in the minute log (no Black-Scholes, no IV):
    var = 2 * sum( dK / K^2 * Q(K) ) / S  ... written in price terms below, minus (F/K0 - 1)^2
    F  = K* + C(K*) - P(K*) at the strike where |C - P| is smallest (put-call parity, rates ~0 for hours)
    K0 = the strike at or below F;  Q = put mid below K0, call mid above, their average at K0
sigma (fraction of price, to the close) = sqrt(var). The cockpit JS (denMfSig in cvx_cockpit.html) is a copy of
model_free_sigma; tests/test_mf_width.py pins both to the same numbers.
Caveat: the minute log holds ~41 strikes around price, so the far wings are cut off; the width is a floor.

Nightly score (end of the evening map_grade run, no new DSM task): for each session with a minute log, at 10:00,
11:00, 12:00, 13:00, 14:00 and 15:00 take both widths and the price, then z = (close - price) / (price * sigma).
A calibrated width has |z| <= 1 about 68% of the time and mean |z| about 0.80. Written to data/mf_width_score.json.
Descriptor only; the cone default stays Straddle until the record says otherwise.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog

log = structlog.get_logger(__name__)

COCKPIT_DATA = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data"
OUT_NAME = "mf_width_score.json"
CHECKS = ("10:00", "11:00", "12:00", "13:00", "14:00", "15:00")
STRADDLE_TO_SIGMA = 0.7979  # E|x| = sigma * sqrt(2/pi): ATM straddle ~ 0.7979 sigma


def model_free_sigma(k: Sequence[float], cm: Sequence[float], pm: Sequence[float]) -> float | None:
    """sqrt(model-free variance to expiry) as a fraction of the forward, or None when the strip is too thin."""
    pts = sorted((float(a), float(c or 0), float(p or 0)) for a, c, p in zip(k, cm, pm, strict=False) if a and a > 0)
    pts = [x for x in pts if x[1] > 0 or x[2] > 0]
    if len(pts) < 5:
        return None
    ks = min((x for x in pts if x[1] > 0 and x[2] > 0), key=lambda x: abs(x[1] - x[2]), default=None)
    if ks is None:
        return None
    f = ks[0] + ks[1] - ks[2]
    below = [x for x in pts if x[0] <= f]
    if not below:
        return None
    k0 = below[-1][0]
    tot = 0.0
    for i, (kk, c, p) in enumerate(pts):
        if i == 0:
            dk = pts[1][0] - kk
        elif i == len(pts) - 1:
            dk = kk - pts[i - 1][0]
        else:
            dk = (pts[i + 1][0] - pts[i - 1][0]) / 2.0
        q = p if kk < k0 else c if kk > k0 else (c + p) / 2.0
        tot += dk / (kk * kk) * q
    var = 2.0 * tot - (f / k0 - 1.0) ** 2
    return math.sqrt(var) if var > 0 else None


def straddle_sigma(k: Sequence[float], cm: Sequence[float], pm: Sequence[float], spot: float) -> float | None:
    """The cone's default width: ATM straddle / 0.7979 / price."""
    if not spot or not k:
        return None
    i = min(range(len(k)), key=lambda j: abs(k[j] - spot))
    s = (cm[i] or 0) + (pm[i] or 0)
    return s / STRADDLE_TO_SIGMA / spot if s > 0 else None


def score_minutes(rows: list[dict], close: float) -> list[dict]:
    """rows = one symbol's minute-log rows (t, x, k, cm, pm) in time order; one result per check time."""
    by_t = {str(r.get("t"))[:5]: r for r in rows}
    out = []
    for ct in CHECKS:
        r = by_t.get(ct) or next((by_t[t] for t in sorted(by_t) if t >= ct), None)
        if not r or not r.get("x"):
            continue
        s = float(r["x"])
        a, b = straddle_sigma(r["k"], r["cm"], r["pm"], s), model_free_sigma(r["k"], r["cm"], r["pm"])
        out.append({"t": ct, "spot": s, "sig_strad": a, "sig_mf": b,
                    "z_strad": None if not a else round((close - s) / (s * a), 3),
                    "z_mf": None if not b else round((close - s) / (s * b), 3)})
    return out


def summary(days: dict[str, list[dict]]) -> dict[str, Any]:
    def stat(key: str) -> dict[str, Any]:
        z = [abs(r[key]) for rows in days.values() for r in rows if r.get(key) is not None]
        if not z:
            return {"n": 0}
        return {"n": len(z), "within_1": round(100.0 * sum(v <= 1 for v in z) / len(z), 1),
                "mean_abs_z": round(sum(z) / len(z), 3)}
    return {"straddle": stat("z_strad"), "model_free": stat("z_mf"), "ideal": {"within_1": 68.3, "mean_abs_z": 0.798}}


def read_log(fp: Path, symbol: str = "SPX") -> tuple[list[dict], float | None]:
    """The day's minute rows for ``symbol`` and its last regular-session price (the close proxy at 16:00)."""
    rows = []
    with open(fp, encoding="utf-8") as fh:
        for line in fh:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if j.get("s") == symbol and "09:30" <= str(j.get("t"))[:5] <= "16:00" and j.get("k"):
                rows.append(j)
    rows.sort(key=lambda r: r["t"])
    last = [r for r in rows if str(r["t"])[:5] >= "15:59"]
    return rows, (float(last[-1]["x"]) if last else None)


def run(data_dir: Path = COCKPIT_DATA, symbol: str = "SPX", close_for: dict[str, float] | None = None) -> dict:
    """Score every minute log not scored yet (a day without a 15:59+ row waits). ``close_for`` = official closes
    by ISO day when known (else the log's last price). Re-runnable."""
    out_p = data_dir / OUT_NAME
    try:
        obj = json.loads(out_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        obj = {"days": {}}
    days = obj.get("days") or {}
    for fp in sorted(data_dir.glob("flow_*.ndjson")):
        d8 = fp.stem.split("_")[-1]
        if len(d8) != 8 or not d8.isdigit():
            continue
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"
        if iso in days:
            continue
        rows, last = read_log(fp, symbol)
        close = (close_for or {}).get(iso) or last
        if not rows or close is None:
            continue
        days[iso] = score_minutes(rows, close)
    obj = {"symbol": symbol, "checks": list(CHECKS), "days": dict(sorted(days.items())), "summary": summary(days),
           "rule": "z = (close - price) / (price * width); calibrated = 68% within 1, mean |z| 0.80"}
    tmp = out_p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out_p)
    log.info("mf_width.scored", days=len(days), summary=obj["summary"])
    return obj


if __name__ == "__main__":
    print(json.dumps(run()["summary"]))
