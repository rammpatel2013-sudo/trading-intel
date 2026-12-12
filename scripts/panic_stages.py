#!/usr/bin/env python3
"""panic_stages.py - created 2026-12-11. Panic stage ladder for the Risk page (called by scripts/fuse_tab.py).

Mithil's sequence for a big move (2026-12-11), measured with the Fuse's own Cboe closes:
  1 Calm       stocks quiet and not moving together
  2 Fragile    stocks wild but cancelling out (VIXEQ/VIX >= 2.5 and VIXEQ in the top 40% of its year)
  3 Spreading  near-term correlation jumps over 3-month (COR1M > COR3M and VIXEQ/VIX <= 2.0 or COR1M +8 in 5 days)
  4 Broad      3-month correlation catches up (COR3M 3+ points over where it stood just before the episode)
  5 Fading     COR1M back under COR3M, COR1M at or under 80% of the episode peak, VIX at or under 85% of its peak
Stages flip back and forth; Spreading again after Fading = re-ignite. An episode ends 20 sessions after the last
Spreading day once Fading, or after 40. Test 2014-06 -> 2026-12-10: project doc claude/panic-stage-ladder-test-20261211.md
(Broad = most lower lows ahead; Fading held 5 sessions re-ignites far less than day 1; Fragile rarely comes first).
Pure function, no network, no DB. Descriptor only (CLAUDE.md rule 4) - not a trade signal.
"""
from __future__ import annotations

import statistics as st

NAMES = {1: "Calm", 2: "Fragile", 3: "Spreading", 4: "Broad", 5: "Fading"}
PLAIN = {
    1: "Stocks are quiet and not moving together. Nothing to watch.",
    2: "Single stocks are swinging hard but cancelling each other out, so the index looks calm. Rarely the first step of a real drop.",
    3: "Stocks are starting to move as one: near-term correlation jumped above 3-month. Panic is spreading into the index.",
    4: "The move is broad: 3-month correlation caught up. Most lower lows came from here. Not the time to buy the dip.",
    5: "Panic is easing: correlation and VIX are well off their peaks. Trust it after 5 sessions in a row.",
}
H = 20            # sessions ahead for the record
HOLD = 5          # Fading sessions in a row before it is trusted
BAND = 60         # sessions shown in the colour band


def _pct_rank(a: list, i: int, w: int = 252) -> float:
    h = a[max(0, i - w):i + 1]
    return sum(x <= a[i] for x in h) / len(h)


def label(X: dict) -> tuple[list, list]:
    """Stage per day + episode state per day (None outside an episode)."""
    c1, c3, eq, vx = X["COR1M"], X["COR3M"], X["VIXEQ"], X["VIX"]
    n = len(c1)
    lab, eps = [1] * n, [None] * n
    ep, last3 = None, -999
    for i in range(n):
        ratio = eq[i] / vx[i]
        ch1 = c1[i] - c1[i - 5] if i >= 5 else 0.0
        spreading = c1[i] > c3[i] and (ratio <= 2.0 or ch1 >= 8)
        if spreading:
            if ep is None:
                ep = {"start": i, "c3_0": c3[max(0, i - 5)], "pk1": c1[i], "pkv": vx[i], "stage": 3}
            last3 = i
        if ep is not None:
            ep["pk1"], ep["pkv"] = max(ep["pk1"], c1[i]), max(ep["pkv"], vx[i])
            fading = c1[i] <= c3[i] and c1[i] <= 0.8 * ep["pk1"] and vx[i] <= 0.85 * ep["pkv"]
            broad = c3[i] >= ep["c3_0"] + 3 and not fading
            if fading:
                ep["stage"] = 5
            elif spreading and ep["stage"] < 4 and not broad:
                ep["stage"] = 3
            elif broad and ep["stage"] < 5:
                ep["stage"] = 4
            elif spreading and ep["stage"] == 5:
                ep["stage"] = 3          # re-ignite
            lab[i] = ep["stage"]
            eps[i] = dict(ep)
            if (i - last3 >= 20 and ep["stage"] == 5) or i - last3 >= 40:
                ep = None
        else:
            lab[i] = 2 if (ratio >= 2.5 and _pct_rank(eq, i) >= 0.6) else 1
    return lab, eps


def _record(idx: list, spx: list, vx: list) -> dict | None:
    n, rows = len(spx), []
    for i in idx:
        if i + H >= n:
            continue
        seg = spx[i + 1:i + H + 1]
        rows.append((min(seg) < min(spx[max(0, i - 20):i + 1]),
                     max(vx[i + 1:i + H + 1]) > max(vx[max(0, i - 10):i + 1]),
                     spx[i + H] / spx[i] - 1))
    if len(rows) < 5:
        return None
    k = len(rows)
    return {"days": k, "lower_low": round(100 * sum(r[0] for r in rows) / k),
            "vix_high": round(100 * sum(r[1] for r in rows) / k),
            "ret20": round(100 * st.median(r[2] for r in rows), 1)}


def _chk(text: str, on: bool, now: str, need: str) -> dict:
    return {"text": text, "on": bool(on), "now": now, "need": need}


def build(dates: list, X: dict) -> dict:
    c1, c3, eq, vx, spx = X["COR1M"], X["COR3M"], X["VIXEQ"], X["VIX"], X["SPX"]
    n = len(dates)
    if n < 300:
        return {}
    lab, eps = label(X)
    last = n - 1
    s = lab[last]
    run = 1
    while run < n and lab[last - run] == s:
        run += 1
    stats = {k: _record([i for i in range(n) if lab[i] == k], spx, vx) for k in NAMES}
    first_broad = _record([i for i in range(1, n) if lab[i] == 4 and lab[i - 1] != 4], spx, vx)
    f1 = [i for i in range(1, n) if lab[i] == 5 and lab[i - 1] != 5]
    fh = [i for i in range(HOLD, n) if all(lab[k] == 5 for k in range(i - HOLD + 1, i + 1)) and lab[i - HOLD] != 5]
    reign = lambda xs: round(100 * sum(any(lab[k] == 3 for k in range(i + 1, min(n, i + H + 1))) for i in xs) / len(xs)) if xs else None  # noqa: E731
    ep = eps[last] or {}
    ratio = eq[last] / vx[last]
    ch1 = c1[last] - c1[last - 5]
    pk1, pkv = ep.get("pk1"), ep.get("pkv")
    c3_0 = ep.get("c3_0")
    vx10 = max(vx[max(0, last - 10):last])
    held = run if s == 5 else 0
    worse = [
        _chk("Near-term correlation above 3-month", c1[last] > c3[last], f"{c1[last]:.1f} vs {c3[last]:.1f}", "COR1M over COR3M"),
        _chk("Correlation jumped this week", ch1 >= 8, f"{ch1:+.1f} in 5 days", "+8 or more"),
        _chk("Index fear catching up to stock fear", ratio <= 2.0, f"VIXEQ/VIX {ratio:.2f}", "2.00 or less"),
        _chk("3-month correlation catching up (Broad)", c3_0 is not None and c3[last] >= c3_0 + 3,
             f"COR3M {c3[last]:.1f}", f"{c3_0 + 3:.1f} or more" if c3_0 is not None else "starts with an episode"),
        _chk("VIX at a new 10-day high", vx[last] > vx10, f"VIX {vx[last]:.1f}", f"over {vx10:.1f}"),
    ]
    better = [
        _chk("Near-term correlation back under 3-month", c1[last] <= c3[last], f"{c1[last]:.1f} vs {c3[last]:.1f}", "COR1M at or under COR3M"),
        _chk("Correlation well off its peak", pk1 is not None and c1[last] <= 0.8 * pk1, f"COR1M {c1[last]:.1f}",
             f"{0.8 * pk1:.1f} or less (80% of {pk1:.1f})" if pk1 else "starts with an episode"),
        _chk("VIX well off its peak", pkv is not None and vx[last] <= 0.85 * pkv, f"VIX {vx[last]:.1f}",
             f"{0.85 * pkv:.1f} or less (85% of {pkv:.1f})" if pkv else "starts with an episode"),
        _chk(f"Fading held {HOLD} sessions in a row", held >= HOLD, f"{held} of {HOLD}", f"{HOLD} in a row"),
    ]
    lo = max(0, n - BAND)
    return {
        "asof": dates[last], "stage": s, "name": NAMES[s], "plain": PLAIN[s], "days_in": run, "held": held, "hold": HOLD,
        "in_episode": bool(eps[last]), "episode_start": dates[ep["start"]] if ep else None,
        "names": NAMES, "plains": PLAIN, "stats": stats, "first_broad": first_broad,
        "reignite_day1": reign(f1), "reignite_held": reign(fh),
        "worse": worse, "better": better,
        "band": {"date": dates[lo:], "stage": lab[lo:], "spx": [round(v, 2) for v in spx[lo:]]},
    }
