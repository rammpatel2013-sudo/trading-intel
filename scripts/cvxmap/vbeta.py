"""Live intraday VIX beta for the VIX tab (2026-11-22, monday1 #6). Stdlib only; used by volx.py.

VIX beta = % VIX move per 1% SPX move, sign flipped so the normal case (SPX down, VIX up) is
positive - the same convention as fuse_tab.py F8. Normal (2025-26 daily) ~6.8 for VIX, ~3.9 for
VVIX; on 10/16/26 the 12:30-13:30 slope was ~51 (VVIX ~47): hedgers paying up for any vol, the
over-reaction that F8 counts.
Day beta = since the prior close (comparable with the daily F8 number); window beta = least-squares
slope of the %-from-open lines over the last N minutes. Quotes are ~15 min delayed: read the shape,
not the minute.
"""

import itertools


def _f(x: object) -> float:
    try:
        return float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


BETA_NORMAL = {"VIX": 6.8, "VVIX": 3.9}
BETA_WINDOWS = (30, 60)
BETA_MIN_SPX_MOVE = 0.15  # % SPX move needed before a beta is shown (tiny moves give silly ratios)


def _ols_beta(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 5:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    v = sum((x - mx) ** 2 for x in xs)
    return -sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / v if v > 0 else None


def normal_beta(hist: dict, sym: str, n: int = 250) -> float | None:
    """Least-squares daily beta of sym vs SPX, last n shared closes (SPX down, sym up = +)."""
    a = dict(hist.get("SPX") or [])
    b = dict(hist.get(sym) or [])
    ds = sorted(set(a) & set(b))[-(n + 1) :]
    xs, ys = [], []
    for d0, d1 in itertools.pairwise(ds):
        if a[d0] > 0 and b[d0] > 0:
            xs.append((a[d1] / a[d0] - 1) * 100)
            ys.append((b[d1] / b[d0] - 1) * 100)
    nb = _ols_beta(xs, ys) if len(xs) >= 60 else None
    return round(nb, 2) if nb is not None and nb > 0 else None


def _blevel(beta: float | None, normal: float) -> str:
    if beta is None:
        return "quiet"
    if beta < 0:
        return "same way"  # SPX and VIX moving the same direction (spot up, vol up / both down)
    r = beta / normal
    return (
        "extreme"
        if r >= 3
        else "hot" if r >= 2 else "firm" if r >= 1.3 else "normal" if r >= 0.5 else "soft"
    )


def vix_beta(intra: dict, q: dict, hist: dict | None = None) -> dict | None:
    """The live VIX-beta block for volx.json (display only)."""
    t = intra.get("t") or []
    spx = intra.get("SPX") or []
    if not t or not spx:
        return None
    out: dict = {"t": [], "spx": [], "normal": {}, "now": {}, "win": {}, "roll30": {}}
    base = {}
    for s in ("SPX", "VIX", "VVIX"):
        col = intra.get(s) or []
        base[s] = next((v for v in col if v), None)
    if not base["SPX"]:
        return None
    pct: dict[str, list] = {"SPX": [], "VIX": [], "VVIX": []}
    for i, tt in enumerate(t):
        sp = spx[i] if i < len(spx) else None
        if not sp:
            continue
        out["t"].append(tt)
        for s in pct:
            col = intra.get(s) or []
            v = col[i] if i < len(col) else None
            pct[s].append(round((v / base[s] - 1) * 100, 3) if v and base[s] else None)
    out["spx"] = pct["SPX"]
    out["vix"], out["vvix"] = pct["VIX"], pct["VVIX"]
    for s in ("VIX", "VVIX"):
        nb = normal_beta(hist or {}, s) if hist else None
        norm = nb or BETA_NORMAL[s]
        out["normal"][s] = {"v": norm, "src": "last 250 closes" if nb else "fixed 2025-26"}
        # day so far vs the prior close
        qs, qx = (q.get("SPX") or {}), (q.get(s) or {})
        sp_now, sp_prev = _f(qs.get("v")), _f(qs.get("prev"))
        x_now, x_prev = _f(qx.get("v")), _f(qx.get("prev"))
        day = None
        if sp_now and sp_prev and x_now and x_prev:
            ds = (sp_now / sp_prev - 1) * 100
            dx = (x_now / x_prev - 1) * 100
            out["now"][s] = {"spx_pct": round(ds, 2), "pct": round(dx, 2)}
            if abs(ds) >= BETA_MIN_SPX_MOVE:
                day = round(-dx / ds, 1)
            out["now"][s]["beta"] = day
            out["now"][s]["level"] = _blevel(day, norm)
        # window slopes of the %-from-open lines
        w_out = {}
        for w in BETA_WINDOWS:
            xs, ys = [], []
            for a, b in list(zip(pct["SPX"], pct[s], strict=True))[-w:]:
                if a is not None and b is not None:
                    xs.append(a)
                    ys.append(b)
            rng = (max(xs) - min(xs)) if xs else 0.0
            bw = _ols_beta(xs, ys) if rng >= BETA_MIN_SPX_MOVE else None
            w_out[str(w)] = {
                "beta": round(bw, 1) if bw is not None else None,
                "spx_range": round(rng, 2),
                "level": _blevel(bw, norm),
                "n": len(xs),
            }
        out["win"][s] = w_out
        # rolling 30-minute slope per minute (for the line under the chart)
        roll = []
        for i in range(len(pct["SPX"])):
            xs, ys = [], []
            for a, b in zip(
                pct["SPX"][max(0, i - 29) : i + 1], pct[s][max(0, i - 29) : i + 1], strict=True
            ):
                if a is not None and b is not None:
                    xs.append(a)
                    ys.append(b)
            rng = (max(xs) - min(xs)) if xs else 0.0
            bw = _ols_beta(xs, ys) if rng >= BETA_MIN_SPX_MOVE else None
            roll.append(round(bw, 1) if bw is not None else None)
        out["roll30"][s] = roll
    vals = [(v, out["t"][i]) for i, v in enumerate(out["roll30"]["VIX"]) if v is not None]
    out["peak30"] = {"beta": max(vals)[0], "t": max(vals)[1]} if vals else None
    sp, vx = pct["SPX"][-1], pct["VIX"][-1]
    out["spot_up_vol_up"] = bool(sp is not None and vx is not None and sp > 0.1 and vx > 1.0)
    return out
