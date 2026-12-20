"""fuel - created 2026-12-20. Live "vanna fuel" read for the cockpit Fuel tab + the Read tab strip.

Mithil 12/19-12/20: "I am after vanna zero continues to climb and at one point it stop and stay
there for rest of day or reverse". Replays of Thu 12/17 (up) and Tue 12/15 (down) approved 01:09
("add this as a new fuel tab on both cockpits"; strip with clock + the two headings on top of the
Read tab). Display only, ON TEST: no alert, no signal row (CLAUDE.md rule 4) - the rally-top side
has not passed a test (project doc claude/vanna-zero-stall-test-20261220.md).

Inputs (all already collected, no vendor call here):
  price + 0DTE vanna zero  sd_live's own 0DTE book (house defs.flip_scan, the test page's line)
  vol fuel                 book30_live.json legs (every SPX expiry to 31 days, IV + OI, every
                           minute): ES dealers traded from the same-strike IV change since the
                           09:45 book = the hedge-split vol bucket (vs_reads.split, vol_mix) on
                           the naive book (vanna_book.books), sized to VolSignals
                           (labels.VANNA_VS_SCALE). + = dealers bought.
  calls above / puts below tas_crowd_minute, SPXW same-day expiry: % of contracts bought since
                           the open, calls above the minute's spot / puts below it (normal ~47%).
  vanna ending             share of the 1-31 day naive vanna that expires by the monthly expiry.
  bottom watch             last BOTTOM_WATCH signals row (nightly job) - state + headline.

Mode follows the line: vanna zero ABOVE price = "up" page (Climb / Reversal risk), BELOW = "down"
page (Drop / Bounce chance). Cut-offs are the 12/20 first draft (30 min, 8 / 20 pts, 150 ES,
0.3 share points) - on test.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from trading_intel.positions import labels as LB  # noqa: N812
from trading_intel.positions import vanna_book as VB  # noqa: N812
from trading_intel.positions import vs_reads as V  # noqa: N812

SCALE = LB.VANNA_VS_SCALE
POINT_MIN = 5  # one stored point every 5 minutes
BASE_AT = dt.time(9, 45)  # the vol-fuel base book (first pass at or after 09:45)
LOOK = 6  # points back = 30 minutes
FUEL_STEP = 150.0  # ES: a 30-minute change smaller than this = flat
GAP_WIDE, GAP_TIGHT = 20.0, 8.0
LINE_MOVE, LINE_FLAT = 10.0, 5.0
SHARE_NORMAL = 47.0  # % of 0DTE calls-above / puts-below bought, 11/16-12/18 average
SHARE_TURN = 0.3  # share points in 30 minutes that count as a turn
STATUS = "on test - no alerts yet"


# ── book30 legs -> positions + IVs (the house hedge-split pieces)
def _root(leg: dict) -> str:
    return "SPX" if leg.get("fam") == "AM" else "SPXW"


def book_rows(legs: list[dict], day: dt.date) -> list[dict]:
    """sd_live legs (book30) -> pos_book-style rows (root, expiry, strike, cp, oi) for expiries
    after today."""
    out = []
    for g in legs:
        e = g.get("e")
        if not isinstance(e, dt.date) or e <= day:
            continue
        for cp in ("C", "P"):
            oi = g.get(f"{cp.lower()}OI")
            if oi:
                out.append(
                    {
                        "root": _root(g),
                        "expiry": e,
                        "strike": float(g["k"]),
                        "cp": cp,
                        "oi": float(oi),
                    }
                )
    return out


def ivs(legs: list[dict], day: dt.date) -> dict[tuple, float]:
    out = {}
    for g in legs:
        e = g.get("e")
        if not isinstance(e, dt.date) or e <= day:
            continue
        for cp in ("C", "P"):
            v = g.get(f"{cp.lower()}IV")
            try:
                v = float(v) if v is not None else None
            except (TypeError, ValueError):
                v = None
            if v and 0.01 < v < 3.0:
                out[(_root(g), e, float(g["k"]), cp)] = v
    return out


def vol_fuel(legs_now: list[dict], iv_base: dict, spot: float, day: dt.date) -> float | None:
    """ES dealers traded since the base book from the same-strike IV change alone (hedge-split vol
    bucket), VS-sized."""
    if not iv_base or not spot:
        return None
    pos = VB.books(book_rows(legs_now, day))["naive"]
    if not pos:
        return None
    mix = V.vol_mix(iv_base, ivs(legs_now, day), day)
    raw = V.dealer_es(pos, mix, spot, day) - V.dealer_es(pos, iv_base, spot, day)
    return round(raw * SCALE)


def vanna_ending(legs: list[dict], spot: float, day: dt.date) -> dict[str, Any] | None:
    """Share of the 1-31 day naive vanna (ES per vol point) that expires by the monthly expiry."""
    from trading_intel.greeks import defs as D  # noqa: N812

    rows = book_rows(legs, day)
    iv = ivs(legs, day)
    if not rows or not iv or not spot:
        return None
    pos = VB.books(rows)["naive"]
    by_exp: dict[dt.date, float] = {}
    for key, p in pos.items():
        if key not in iv:
            continue
        one = {key: p}
        by_exp[key[1]] = by_exp.get(key[1], 0.0) + abs(
            VB.es_per_vol_pt(one, {key: iv[key]}, spot, day)
        )
    tot = sum(by_exp.values())
    if not tot:
        return None
    m = D.monthly_expiry(day)
    if m <= day:
        m = D.monthly_expiry(day + dt.timedelta(days=7))
    share = sum(v for e, v in by_exp.items() if e <= m) / tot
    return {"by": m.isoformat(), "share": round(100 * share)}


# ── DB reads (cheap, every 5 minutes)
def crowd_shares(session: Any, day: dt.date) -> dict[str, float | None]:  # noqa: ANN401
    """% of SPXW same-day calls above spot / puts below spot that were bought, since the open."""
    from sqlalchemy import text

    q = text(
        "SELECT "
        "sum(CASE WHEN cp='C' AND strike>spot THEN buy_contracts ELSE 0 END), "
        "sum(CASE WHEN cp='C' AND strike>spot THEN sell_contracts ELSE 0 END), "
        "sum(CASE WHEN cp='P' AND strike<spot THEN buy_contracts ELSE 0 END), "
        "sum(CASE WHEN cp='P' AND strike<spot THEN sell_contracts ELSE 0 END) "
        "FROM tas_crowd_minute WHERE root='SPXW' AND trade_date=:d AND expiry=:d"
    )
    cb, cs, pb, ps = (float(x or 0) for x in session.execute(q, {"d": day}).one())
    return {
        "ca": round(100 * cb / (cb + cs), 1) if cb + cs else None,
        "pb": round(100 * pb / (pb + ps), 1) if pb + ps else None,
    }


def bottom_watch(session: Any) -> dict[str, Any] | None:  # noqa: ANN401
    from sqlalchemy import text

    r = session.execute(
        text(
            "SELECT ts, payload FROM signals WHERE signal_type='BOTTOM_WATCH' "
            "ORDER BY ts DESC LIMIT 1"
        )
    ).first()
    if not r or not r[1]:
        return None
    p = r[1]
    return {
        "day": str(p.get("day") or r[0])[:10],
        "state": p.get("state"),
        "headline": p.get("headline"),
        "below_200d": p.get("below_200d"),
    }


# ── the read
def _back(points: list[dict], i: int, key: str) -> float | None:
    j = max(0, i - LOOK)
    while j < i and points[j].get(key) is None:
        j += 1
    return points[j].get(key)


def judge(points: list[dict], i: int) -> dict[str, Any]:
    """Point i -> mode, the two verdicts and a colour per tile. Colours are for the swing read:
    green = good for
    the move the page is about (up page: climb still going / no reversal; down page: drop ending /
    bounce likely)."""
    p = points[i]
    px, vz = p.get("px"), p.get("vz")
    if px is None or vz is None:
        return {"mode": None}
    up = vz >= px
    sgn = 1.0 if up else -1.0
    f_now, f_then = p.get("fuel"), _back(points, i, "fuel")
    fs = None if f_now is None or f_then is None else f_now - f_then
    gap = sgn * (vz - px)  # how far the line is ahead of price, in the page's direction
    vz_then = _back(points, i, "vz")
    line = (
        0.0 if vz_then is None else sgn * (vz - vz_then)
    )  # how far the line moved in that direction in 30 min
    # fuel: up page wants dealers still buying (+); down page wants them still selling (-)
    if fs is None:
        f = 1
    else:
        f = 2 if sgn * fs > FUEL_STEP else (0 if sgn * fs < -FUEL_STEP else 1)
    g = (
        2
        if (gap > GAP_WIDE and line > LINE_MOVE)
        else (0 if (gap < GAP_TIGHT and line < LINE_FLAT) else 1)
    )
    move = f + g
    ca, pb = p.get("ca"), p.get("pb")
    pb_then = _back(points, i, "pb")
    pdel = None if pb is None or pb_then is None else pb - pb_then
    calls_ok = ca is not None and ca >= SHARE_NORMAL
    if up:
        state = "Climbing" if move >= 3 else ("Slowing" if move >= 1 else "Stalled")
        puts_bid = pdel is not None and pdel > SHARE_TURN
        calls_sold = ca is not None and ca < SHARE_NORMAL
        risk = (
            "High"
            if (puts_bid and calls_sold)
            else ("Medium" if (puts_bid or calls_sold) else "Low")
        )
        heads = ("Climb", state, "Reversal risk", risk)
        c1 = {"Climbing": "g", "Slowing": "a", "Stalled": "r"}[state]
        c2 = {"Low": "g", "Medium": "a", "High": "r"}[risk]
        t_puts = "r" if puts_bid else "g"
    else:
        state = "Falling" if move >= 3 else ("Slowing" if move >= 1 else "Stalled")
        fade = pdel is not None and pdel < -SHARE_TURN
        chance = "High" if (fade and calls_ok) else ("Medium" if (fade or calls_ok) else "Low")
        heads = ("Drop", state, "Bounce chance", chance)
        c1 = {"Falling": "r", "Slowing": "a", "Stalled": "g"}[state]
        c2 = {"High": "g", "Medium": "a", "Low": "r"}[chance]
        t_puts = "g" if fade else ("r" if pdel is not None and pdel > SHARE_TURN else "a")
    t_fuel = {2: "g", 1: "a", 0: "r"}[f] if up else {2: "r", 1: "a", 0: "g"}[f]
    t_gap = {2: "g", 1: "a", 0: "r"}[g] if up else {2: "r", 1: "a", 0: "g"}[g]
    t_calls = "g" if calls_ok else ("r" if ca is not None else "a")
    return {
        "mode": "up" if up else "down",
        "h1": heads[0],
        "v1": heads[1],
        "h2": heads[2],
        "v2": heads[3],
        "c1": c1,
        "c2": c2,
        "fuel_30m": fs,
        "gap": round(gap, 1),
        "line_30m": round(line, 1),
        "puts_30m": None if pdel is None else round(pdel, 1),
        "tiles": {"fuel": t_fuel, "calls": t_calls, "gap": t_gap, "puts": t_puts},
    }


def headline(j: dict, p: dict) -> str:
    """One plain sentence under the two verdicts."""
    if not j.get("mode"):
        return "Waiting for the first 0DTE vanna zero of the day."
    if j["mode"] == "up":
        a = (
            "vol is still falling, dealers still buying"
            if j["tiles"]["fuel"] == "g"
            else "no new vol fuel in the last 30 minutes"
        )
        b = (
            "price is close to the vanna zero and the line is flat"
            if j["tiles"]["gap"] == "r"
            else "the line is still ahead of price"
            if j["tiles"]["gap"] == "g"
            else "price is catching the line"
        )
        c = {
            "Low": "calls still bought, puts still sold - a stall here, not a drop",
            "Medium": "one warning sign: watch for a turn",
            "High": "puts bought and calls sold - risk of a turn back down",
        }[j["v2"]]
    else:
        a = (
            "vol rose in the last 30 minutes, dealers selling - the drop has fuel"
            if j["tiles"]["fuel"] == "r"
            else "no new vol fuel for the drop in the last 30 minutes"
        )
        b = (
            "price is close to the vanna zero and the line is flat"
            if j["tiles"]["gap"] == "g"
            else "the line is still falling ahead of price"
            if j["tiles"]["gap"] == "r"
            else "price is coming down to the line"
        )
        c = {
            "High": "fear fading and calls bought - bounce likely",
            "Medium": "one bounce sign so far",
            "Low": "no bounce buyers yet",
        }[j["v2"]]
    return f"{a[0].upper()}{a[1:]}; {b}; {c}."


class FuelTrack:
    """Today's 5-minute points + the 09:45 IV base. ``to_json`` is what data/fuel.json carries
    (restart-safe:
    ``load`` takes today's file back)."""

    def __init__(self) -> None:
        self.day: dt.date | None = None
        self.points: list[dict] = []
        self.base: dict[tuple, float] = {}
        self.base_at: str | None = None
        self.extra: dict[str, Any] = {}

    def reset(self, day: dt.date) -> None:
        if self.day != day:
            self.day, self.points, self.base, self.base_at, self.extra = day, [], {}, None, {}

    def load(self, d: dict | None, day: dt.date) -> None:
        if not d or d.get("day") != day.isoformat():
            return
        self.day = day
        self.points = list(d.get("points") or [])
        self.base_at = d.get("base_at")
        self.base = {
            (r[0], dt.date.fromisoformat(r[1]), float(r[2]), r[3]): float(r[4])
            for r in d.get("_base") or []
        }

    def due(self, now: dt.datetime) -> bool:
        if now.minute % POINT_MIN:
            return False
        t = now.strftime("%H:%M")
        return not self.points or self.points[-1]["t"] != t

    def add(
        self,
        now: dt.datetime,
        spot: float | None,
        vz: float | None,
        legs30: list[dict],
        shares: dict | None,
    ) -> dict:
        day = now.date()
        if not self.base and now.time() >= BASE_AT and legs30:
            self.base, self.base_at = ivs(legs30, day), now.strftime("%H:%M")
        fuel = vol_fuel(legs30, self.base, spot, day) if (self.base and spot) else None
        pt = {
            "t": now.strftime("%H:%M"),
            "px": None if spot is None else round(float(spot), 1),
            "vz": None if vz is None else round(float(vz), 1),
            "fuel": fuel,
            "ca": (shares or {}).get("ca"),
            "pb": (shares or {}).get("pb"),
        }
        self.points.append(pt)
        j = judge(self.points, len(self.points) - 1)
        pt["v"] = [j.get("c1"), j.get("c2")] if j.get("mode") else None
        return j

    def to_json(self, now: dt.datetime, extra: dict | None = None) -> dict:
        i = len(self.points) - 1
        while i > 0 and (self.points[i].get("vz") is None or self.points[i].get("px") is None):
            i -= 1  # the read = the last point with both price and line (16:00 has no line)
        j = judge(self.points, i) if i >= 0 else {"mode": None}
        p = self.points[i] if i >= 0 else {}
        return {
            "generated": now.isoformat(timespec="seconds"),
            "day": self.day.isoformat() if self.day else None,
            "status": STATUS,
            "base_at": self.base_at,
            "now": p,
            "read": j,
            "headline": headline(j, p),
            "normal_share": SHARE_NORMAL,
            "points": self.points,
            **(extra or {}),
            "_base": [[k[0], k[1].isoformat(), k[2], k[3], v] for k, v in self.base.items()],
        }
