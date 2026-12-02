"""Break tracker on one quote a minute (CVForge FMP ``quote``: price, dayHigh, dayLow, open, volume, previousClose).

Mithil 12/01: "we also going to need high of the day stock price to see if BO or breakdown working or not".
Per name and session (events fire once each unless noted; naive Eastern times):
  opening range   dayHigh / dayLow taken at 09:35 (OR5), 09:45 (OR15), 10:00 (OR30) - the quote's day range at
                  that minute IS the opening range
  or30_bo / or30_bd   price through the 30-minute opening range (from 10:00)
  pdh_bo / pdl_bd     price through yesterday's high / low
  hod / lod           a new day high / low after the old one stood >= BASE_MIN minutes (from 10:00) - repeats
  fail_bo / fail_bd   within FAIL_MIN of a long / short break, price back through its level by FAIL_PCT
relvol = day volume / (20-day average x share of the session gone, at least 15 minutes) - a pace, not a forecast.
Descriptors only (rule 4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

OPEN = time(9, 30)
BASE_MIN = 30
FAIL_MIN = 30
FAIL_PCT = 0.003
OR_MARKS = ((time(9, 35), "or5"), (time(9, 45), "or15"), (time(10, 0), "or30"))
LONG = {"or30_bo", "pdh_bo", "hod"}
SHORT = {"or30_bd", "pdl_bd", "lod"}


@dataclass
class NameState:
    symbol: str
    prev_high: float | None = None
    prev_low: float | None = None
    prev_close: float | None = None
    avg_vol20: float | None = None
    session_min: int = 390
    ranges: dict = field(default_factory=dict)       # or5 / or15 / or30 -> (hi, lo)
    hod: float | None = None
    hod_ts: datetime | None = None
    lod: float | None = None
    lod_ts: datetime | None = None
    fired: set = field(default_factory=set)
    breaks: list = field(default_factory=list)       # [(kind, side, level, ts)] open breaks for the fail check
    last: dict = field(default_factory=dict)


def _f(x) -> float | None:  # noqa: ANN001
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v > 0 else None


def relvol(st: NameState, volume: float | None, now: datetime) -> float | None:
    if not volume or not st.avg_vol20:
        return None
    mins = (now - datetime.combine(now.date(), OPEN)).total_seconds() / 60
    frac = min(1.0, max(15.0, mins) / st.session_min)
    return round(volume / (st.avg_vol20 * frac), 2)


def on_quote(st: NameState, q: dict, now: datetime) -> list[dict]:
    """Update ``st`` with one quote; return new events [{kind, side, price, level, relvol, detail}]."""
    px, hi, lo = _f(q.get("price")), _f(q.get("dayHigh")), _f(q.get("dayLow"))
    if px is None:
        return []
    rv = relvol(st, _f(q.get("volume")), now)
    st.last = {"price": px, "hi": hi, "lo": lo, "relvol": rv, "ts": now, "open": _f(q.get("open")),
               "prev_close": _f(q.get("previousClose"))}
    t = now.time()
    ev: list[dict] = []

    def fire(kind: str, side: int, level: float | None, detail: str = "", once: bool = True) -> None:
        if once and kind in st.fired:
            return
        st.fired.add(kind)
        e = {"kind": kind, "side": side, "price": px, "level": level, "relvol": rv,
             "detail": (detail + (f" vol x{rv:.1f}" if rv else "")).strip()}
        ev.append(e)
        if kind in LONG | SHORT and level:
            st.breaks.append((kind, side, level, now))

    for mark, name in OR_MARKS:
        if t >= mark and name not in st.ranges and hi and lo:
            st.ranges[name] = (hi, lo)
    if "or30" in st.ranges:
        h30, l30 = st.ranges["or30"]
        if px > h30:
            fire("or30_bo", 1, h30, f"above 30-min range {h30:g}")
        elif px < l30:
            fire("or30_bd", -1, l30, f"below 30-min range {l30:g}")
    if st.prev_high and px > st.prev_high:
        fire("pdh_bo", 1, st.prev_high, f"above yesterday's high {st.prev_high:g}")
    if st.prev_low and px < st.prev_low:
        fire("pdl_bd", -1, st.prev_low, f"below yesterday's low {st.prev_low:g}")
    # new high / low of day after a base
    if hi:
        if st.hod is None:
            st.hod, st.hod_ts = hi, now
        elif hi > st.hod:
            based = (now - st.hod_ts) >= timedelta(minutes=BASE_MIN)
            if based and t >= time(10, 0):
                fire("hod", 1, st.hod, f"new high of day after {int((now - st.hod_ts).total_seconds() // 60)} min",
                     once=False)
            st.hod, st.hod_ts = hi, now
    if lo:
        if st.lod is None:
            st.lod, st.lod_ts = lo, now
        elif lo < st.lod:
            based = (now - st.lod_ts) >= timedelta(minutes=BASE_MIN)
            if based and t >= time(10, 0):
                fire("lod", -1, st.lod, f"new low of day after {int((now - st.lod_ts).total_seconds() // 60)} min",
                     once=False)
            st.lod, st.lod_ts = lo, now
    # failed breaks
    keep = []
    for kind, side, level, ts in st.breaks:
        if now - ts > timedelta(minutes=FAIL_MIN):
            continue
        if side == 1 and px < level * (1 - FAIL_PCT):
            fire("fail_bo", -1, level, f"{kind} failed - back under {level:g}", once=False)
            continue
        if side == -1 and px > level * (1 + FAIL_PCT):
            fire("fail_bd", 1, level, f"{kind} failed - back over {level:g}", once=False)
            continue
        keep.append((kind, side, level, ts))
    st.breaks = keep
    return ev
