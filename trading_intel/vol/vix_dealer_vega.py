"""VIX-options dealer vega (2026-12-13): how much the VIX option dealers lose if VIX option vol rises 1 point.

Why (Mithil 12/13, from CrossVol Research 12/13 + our own check): funds buy VIX calls as crash insurance, so the
dealers who make markets in VIX options end up SHORT VIX calls. On a VIX spike they lose money and have to buy vol
back, which feeds the spike. The bigger their short, the more fuel a spike has. On the two real index lows we can
see (11/05 and 11/20) the dealers' short was at its biggest ON the low day and then shrank 28-37% within 1-2
sessions as VIX fell, and SPX rebounded ("fuel spent"). Two events are an observation, not a test, so the turn
alert below is a DRAFT: shown on the page as armed / fired / quiet, never sent anywhere until it is tested
(project doc claude/vix-dealer-vega-history-check-20261213.md).

ONE calculation, two callers:
  * scripts/cvxmap/vix_map.py (cvxmap-wide, every minute, live forwards from the collector's VIX pull) -> the live
    number, written to data/vix_dvega_live.json by wide_feed.py.
  * this module's build() (nightly, after the EOD VIX chain is stored in vix_options_chain by the vix_options job)
    -> the day-by-day history, data/vix_dvega.json.
Both call dealer_vega() on the same expiry shape:
  exps = [{"e": "YYYY-MM-DD", "F": forward, "T": years, "rows": [(K, call OI, put OI, call vol, put vol,
           call IV, put IV, ...), ...]}]   (the shape vix_map.expiries() already builds; extra row fields ignored)

MATHS (pure, unit-tested in tests/vol/test_vix_dealer_vega.py)
  Black-76 vega from the house greeks (trading_intel.greeks.defs.greeks, D4) with spot = forward, r = 0, calendar T
  to the expiry-morning settlement:  vega = F phi(d1) sqrt(T)  per 1.00 of vol.
  Per contract per 1 vol point: vega x 0.01 x 100 (multiplier). Each contract uses its own IV (call IV for calls,
  put IV for puts; the other side when one is missing).
  Dealer side (same default as the VIX map): dealers SHORT VIX calls, LONG VIX puts.
      dealer net = sum(put OI x put vega) - sum(call OI x call vega)   ($ per 1 vol point, < 0 = dealers short)
  Open interest only (start-of-day positions); today's volume is not added.
  Nightly forward: the stored chain has no prices, so each expiry's forward comes from the stored deltas (Black-76
  inverted per contract, median of contracts with 0.2 <= |delta| <= 0.8). Live forwards come from put-call parity
  (vixdash.forward). Checked 12/11: nightly net -$7.0M vs CVForge's own per-contract vega -$6.9M vs CrossVol -$6.7M.

DRAFT turn rule (display only, untested):
  spike day  = the dealers' short is the biggest of the last 60 sessions AND VIX (or, when vix_data is missing a day,
               the front forward) is at 25+ or 20%+ above its 5-session low.
  fired      = within the next 2 sessions the short shrank 25%+ from the spike day AND the front forward is 10%+
               off its spike-day level (the front forward is always in the chain, so a vix_data hole cannot block it).
  armed      = a spike day in the last 2 sessions, not fired yet.
  quiet      = otherwise.

Broken days: a stored day whose front forward sits 35%+ away from that day's VIX is skipped (2026-11-04: front
forward 27.0 with VIX 16.6) and listed in "skipped".

History coverage: the stored chain only carries the monthly books and the high-strike hedge calls from 2026-10-26
(before that: 4 weeklies, strikes to ~29), so the history starts there (HISTORY_FROM).

Run once by hand / from a ship bat (reads the DB, writes the file, nothing else):
    python -m trading_intel.vol.vix_dealer_vega
"""

from __future__ import annotations

import json
import math
import os
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import NormalDist, median
from typing import Any

import numpy as np
import structlog

from trading_intel.greeks import defs

from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

MULT = 100.0
SIGN_DEALER = (
    -1.0,
    1.0,
)  # (calls, puts): dealers short VIX calls, long VIX puts (= the VIX map default)
HISTORY_FROM = date(2026, 10, 26)  # first stored day with the monthly books + high strikes
LOOKBACK = 60  # sessions for "biggest short"
SPIKE_VIX = 25.0
SPIKE_UP = 0.20  # 20% above the 5-session low
RELEASE_SHRINK = 0.25
RELEASE_OFF_HIGH = 0.10
RELEASE_SESSIONS = 2
BAD_GAP = 0.35  # a stored day whose front forward is 35%+ away from VIX is a broken pull (11/04)
OUT_NAME = "vix_dvega.json"
LIVE_NAME = "vix_dvega_live.json"
COCKPIT_DATA = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data"
_N = NormalDist()


# ---------------------------------------------------------------- pure maths
def b76_vega(f: float, k: float, t: float, s: float) -> float:
    """Black-76 vega, r = 0, per 1.00 of vol (same for a call and a put) - the house greeks (defs.greeks, D4) with
    spot = forward, so the carry factor is 1."""
    if not (f > 0 and k > 0 and t > 0 and s > 0):
        return 0.0
    return float(defs.greeks(f, k, t, s, f, 0.0, "C")["vega"])


def _iv(x: object) -> float:
    """IV as a fraction (accepts 0.85 or 85.0); 0 when missing."""
    try:
        v = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if v != v or v <= 0:
        return 0.0
    return v / 100.0 if v > 3.0 else v


def _num(x: object) -> float:
    try:
        v = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return v if v == v else 0.0


def dealer_vega(exps: list[dict], sign: tuple[float, float] = SIGN_DEALER) -> dict:
    """Dealer vega in $ per 1 vol point: total, calls, puts and per expiry.
    exps rows: (K, call OI, put OI, call vol, put vol, call IV, put IV, ...). Open interest only.
    calls / puts are the customers' side sizes (always >= 0); net applies the dealer sign."""
    sc, sp = sign
    tot_c = tot_p = 0.0
    by: list[dict] = []
    for e in exps:
        f, t = _num(e.get("F")), _num(e.get("T"))
        if not (f > 0 and t > 0):
            continue
        rows = e.get("rows") or []
        if not rows:
            continue
        k = np.array([_num(r[0]) for r in rows])
        coi = np.array([_num(r[1]) for r in rows])
        poi = np.array([_num(r[2]) for r in rows])
        civ = np.array([_iv(r[5]) for r in rows])
        piv = np.array([_iv(r[6]) for r in rows])
        cs = np.where(civ > 0, civ, piv)            # each contract's own IV, the other side when missing
        ps = np.where(piv > 0, piv, civ)
        unit = 0.01 * MULT                          # per 1 vol point, x 100 multiplier
        vc = np.nan_to_num(defs.greeks(f, k, t, cs, f, 0.0, "C")["vega"])
        vp = np.nan_to_num(defs.greeks(f, k, t, ps, f, 0.0, "C")["vega"])
        c_sum = float(np.sum(np.where(coi > 0, coi, 0.0) * vc)) * unit
        p_sum = float(np.sum(np.where(poi > 0, poi, 0.0) * vp)) * unit
        tot_c += c_sum
        tot_p += p_sum
        by.append(
            {
                "e": e.get("e"),
                "T_days": round(t * 365.0, 1),
                "F": round(f, 3),
                "calls": round(c_sum),
                "puts": round(p_sum),
                "net": round(sc * c_sum + sp * p_sum),
            }
        )
    return {
        "net": round(sc * tot_c + sp * tot_p),
        "calls": round(tot_c),
        "puts": round(tot_p),
        "by_exp": by,
    }


def forward_from_deltas(rows: list[tuple], t: float) -> float | None:
    """Expiry forward from stored Black-76 deltas: rows = [(K, kind 'c'/'p', delta, iv)].
    Each contract with 0.2 <= |delta| <= 0.8 gives F = K exp(d1 s sqrtT - s^2 T / 2); the median is kept.
    """
    if not t > 0:
        return None
    fs: list[float] = []
    for k, kind, d, iv in rows:
        k, d, s = _num(k), _num(d), _iv(iv)
        if not (k > 0 and s > 0):
            continue
        p = d if str(kind).lower().startswith("c") else d + 1.0
        if not 0.2 <= abs(d) <= 0.8 or not 0.0 < p < 1.0:
            continue
        d1 = _N.inv_cdf(p)
        fs.append(k * math.exp(d1 * s * math.sqrt(t) - 0.5 * s * s * t))
    return float(median(fs)) if fs else None


def years_to_settle(exp: date, asof: datetime) -> float:
    """Calendar years to the expiry-morning settlement (09:30 ET) - the VIX map's clock (vixdash.years_to_soq)."""
    soq = datetime(exp.year, exp.month, exp.day, 9, 30)
    return (soq - asof).total_seconds() / 60.0 / 525600.0


def exps_from_chain(day: date, rows: list[tuple]) -> list[dict]:
    """Stored chain rows of one day [(expiration, strike, kind, delta, iv, oi)] -> the shared exps shape.
    The clock runs from that day's 16:00 close."""
    asof = datetime(day.year, day.month, day.day, 16, 0)
    by: dict[date, dict[float, list]] = defaultdict(dict)
    raw: dict[date, list[tuple]] = defaultdict(list)
    for ex, k, kind, d, iv, oi in rows:
        k = _num(k)
        cell = by[ex].setdefault(k, [0.0, 0.0, 0.0, 0.0])  # call OI, put OI, call IV, put IV
        if str(kind).lower().startswith("c"):
            cell[0], cell[2] = _num(oi), _iv(iv)
        else:
            cell[1], cell[3] = _num(oi), _iv(iv)
        raw[ex].append((k, kind, d, iv))
    out: list[dict] = []
    for ex in sorted(by):
        t = years_to_settle(ex, asof)
        f = forward_from_deltas(raw[ex], t)
        if f is None or not t > 0:
            continue
        rws = [(k, v[0], v[1], 0.0, 0.0, v[2], v[3]) for k, v in sorted(by[ex].items())]
        out.append({"e": ex.isoformat(), "F": f, "T": t, "rows": rws})
    return out


def turn_states(series: list[dict]) -> list[dict]:
    """series oldest first: [{"d", "net", "vix" (or None), "fF"}]. Adds "spike" / "fired" / "state" per day
    (the DRAFT rule in the module notes). Pure."""
    out = [dict(x) for x in series]
    spike_i: int | None = None
    for i, x in enumerate(out):
        x["spike"] = False
        x["fired"] = False
        short = -(x.get("net") or 0.0)
        win = out[max(0, i - LOOKBACK + 1) : i + 1]
        top = max(-(y.get("net") or 0.0) for y in win)
        lvl = x.get("vix") if x.get("vix") else x.get("fF")
        lows = [
            (y.get("vix") or y.get("fF"))
            for y in out[max(0, i - 4) : i + 1]
            if (y.get("vix") or y.get("fF"))
        ]
        hot = bool(lvl) and (lvl >= SPIKE_VIX or (lows and lvl >= (1.0 + SPIKE_UP) * min(lows)))
        if short > 0 and short >= top and hot:
            x["spike"] = True
            spike_i = i
        elif spike_i is not None and 0 < i - spike_i <= RELEASE_SESSIONS:
            s0 = out[spike_i]
            s_short = -(s0.get("net") or 0.0)
            f0, f1 = s0.get("fF"), x.get("fF")
            if (
                s_short > 0
                and short <= (1.0 - RELEASE_SHRINK) * s_short
                and f0
                and f1
                and f1 <= (1.0 - RELEASE_OFF_HIGH) * f0
            ):
                x["fired"] = True
                spike_i = None
        elif spike_i is not None and i - spike_i > RELEASE_SESSIONS:
            spike_i = None
        x["state"] = "fired" if x["fired"] else ("armed" if spike_i is not None else "quiet")
    return out


# ---------------------------------------------------------------- IO (nightly build)
def load_days(session: Any, since: date = HISTORY_FROM) -> dict[date, list[tuple]]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import VixOptionsChain as C

    q = select(C.ts, C.expiration, C.strike, C.opt_kind, C.delta, C.iv, C.oi).where(C.ts >= since)
    days: dict[date, list[tuple]] = defaultdict(list)
    for ts, ex, k, kind, d, iv, oi in session.execute(q).all():
        if ts.weekday() >= 5:  # weekend rows are Friday copies
            continue
        days[ts].append((ex, k, kind, d, iv, oi))
    return days


def load_vix(session: Any, since: date = HISTORY_FROM) -> dict[date, float]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import VixData

    rows = session.execute(select(VixData.date, VixData.vix).where(VixData.date >= since)).all()
    return {d: float(v) for d, v in rows if v is not None}


def build(session: Any, since: date = HISTORY_FROM) -> dict:  # noqa: ANN401
    days = load_days(session, since)
    vix = load_vix(session, since)
    series: list[dict] = []
    skipped: list[str] = []
    last_by: list[dict] = []
    for d in sorted(days):
        ex = exps_from_chain(d, days[d])
        if not ex:
            continue
        v = vix.get(d)
        if (
            v and abs(ex[0]["F"] / v - 1.0) > BAD_GAP
        ):  # 2026-11-04: front forward 27.0 with VIX 16.6
            skipped.append(d.isoformat())
            continue
        dv = dealer_vega(ex)
        series.append(
            {
                "d": d.isoformat(),
                "net": dv["net"],
                "calls": dv["calls"],
                "puts": dv["puts"],
                "vix": vix.get(d),
                "fF": round(ex[0]["F"], 2),
                "fe": ex[0]["e"],
            }
        )
        last_by = dv["by_exp"]
    series = turn_states(series)
    shorts = [-(x["net"] or 0) for x in series[-LOOKBACK:]]
    last = series[-1] if series else None
    return {
        "v": 1,
        "asof": last["d"] if last else None,
        "built": eastern_now().isoformat(timespec="seconds"),
        "units": "$ per 1 vol point of VIX options (x 100 multiplier); net < 0 = dealers short vega",
        "sign": "dealers short VIX calls, long VIX puts; open interest only",
        "from": since.isoformat(),
        "lookback": LOOKBACK,
        "max60_short": max(shorts) if shorts else None,
        "by_exp": last_by,
        "series": series,
        "skipped": skipped,
        "state": last["state"] if last else "quiet",
        "rule": "DRAFT, untested: spike day = dealers' short is the biggest in 60 sessions with VIX 25+ (or 20%+ "
        "over its 5-day low); fired = within 2 sessions the short shrank 25%+ and the front VIX future is "
        "10%+ off its spike-day level",
    }


def write_json(obj: dict, data_dir: Path = COCKPIT_DATA, name: str = OUT_NAME) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    out = data_dir / name
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    os.replace(tmp, out)
    return out


def run(session: Any, data_dir: Path = COCKPIT_DATA) -> dict:  # noqa: ANN401
    obj = build(session)
    path = write_json(obj, data_dir)
    log.info(
        "vix_dvega.written",
        path=str(path),
        days=len(obj["series"]),
        state=obj["state"],
        net=(obj["series"][-1]["net"] if obj["series"] else None),
    )
    return obj


def main() -> None:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    session_factory = make_session_factory(get_settings())
    with session_factory() as session:
        obj = run(session)
    last = obj["series"][-1] if obj["series"] else {}
    print(
        f"vix_dvega.json: {len(obj['series'])} days, last {last.get('d')} net {last.get('net')} state {obj['state']}"
    )


if __name__ == "__main__":
    main()
