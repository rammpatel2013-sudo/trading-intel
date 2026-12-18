"""ES / NQ futures tape from the Schwab stream (2026-12-10): buy / sell volume per second, volume profiles, value area.

Mithil 12/10: "we should have futures volume". Schwab sends one level-1 update about every second, with the trades of
that second lumped together (no per-trade tape - TIMESALE is refused). So:

* ``SecondBook`` turns the updates into one row per symbol per second (owner table ``futures_l1_1s``): the volume
  added (change in the day's total), split BUY / SELL by where the last price sat - at or above the ask = buyers
  lifted the offer, at or below the bid = sellers hit the bid, in between = the tick rule (up from the last trade =
  buy, down = sell, unchanged = same as before). This is a ROUGH split: a lumped second goes to one side.
* ``bar_profile`` spreads each 1-minute bar's volume evenly over its high-low range (the usual way to build a volume
  profile from bars); ``value_area`` = POC (busiest price) and the 70% band around it (VAL / VAH).
* ``build_live`` = the cockpit payload (es_live.json): price, bid / ask, overnight + cash-session profiles with
  VAH / POC / VAL and buy / sell at each price, CVD (running buy minus sell) and a 1-minute trail.

Descriptor only (CLAUDE.md rule 4): no alerts, nothing written to ``signals``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

STEP = {"ES": 1.0, "NQ": 5.0}          # profile bin size, index points
MAX_JUMP = 25_000                      # contracts in one update; more = contract switch / reset -> not counted
RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)
GLOBEX_OPEN = time(18, 0)              # the session starts 18:00 ET the calendar day before


@dataclass
class _Acc:
    vol: float = 0.0
    buy: float = 0.0
    sell: float = 0.0
    n: int = 0
    snap: dict = field(default_factory=dict)


class SecondBook:
    """Level-1 updates for ONE symbol -> one row per second."""

    def __init__(self, symbol: str, max_jump: float = MAX_JUMP) -> None:
        self.symbol = symbol
        self.max_jump = max_jump
        self.state: dict[str, float] = {}
        self.total: float | None = None
        self.trade_px: float | None = None     # last price at the previous volume change (tick rule)
        self.side = 0                          # +1 buy / -1 sell / 0 unknown (carried for unchanged prices)
        self._acc: dict[datetime, _Acc] = {}

    def classify(self, last: float | None) -> int:
        bid, ask = self.state.get("bid"), self.state.get("ask")
        if last is None:
            return 0
        if ask is not None and last >= ask:
            return 1
        if bid is not None and last <= bid:
            return -1
        if self.trade_px is not None and last != self.trade_px:
            return 1 if last > self.trade_px else -1
        return self.side

    def on_l1(self, fields: Mapping[str, float], second: datetime) -> None:
        for k, v in fields.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                self.state[k] = float(v)
        acc = self._acc.setdefault(second, _Acc())
        acc.n += 1
        tv = fields.get("total_volume")
        if isinstance(tv, (int, float)) and not isinstance(tv, bool):
            added = 0.0
            if self.total is not None:
                d = float(tv) - self.total
                added = d if 0 < d <= self.max_jump else 0.0
            self.total = float(tv)
            if added:
                last = self.state.get("last")
                s = self.classify(last)
                acc.vol += added
                if s > 0:
                    acc.buy += added
                elif s < 0:
                    acc.sell += added
                if s:
                    self.side = s
                self.trade_px = last
        acc.snap = {k: self.state.get(k) for k in ("last", "bid", "ask", "bid_size", "ask_size")}
        acc.snap["total_volume"] = self.total

    def flush(self, before: datetime | None = None) -> list[dict]:
        """Rows for every finished second (all of them when ``before`` is None); they leave the book."""
        done = sorted(s for s in self._acc if before is None or s < before)
        out = []
        for s in done:
            a = self._acc.pop(s)
            out.append({"symbol": self.symbol, "ts": s, "source": "schwab", **a.snap, "vol": a.vol,
                        "buy_vol": a.buy, "sell_vol": a.sell, "n_updates": a.n})
        return out


# ── profiles ─────────────────────────────────────────────────────────────────────────────────────────────
def _bin(px: float, step: float) -> float:
    return math.floor(px / step + 1e-9) * step


def bar_profile(bars: Iterable[Mapping], step: float) -> dict[float, float]:
    """Volume at price: each bar's volume spread evenly over the bins its high-low range touches."""
    prof: dict[float, float] = {}
    for b in bars:
        hi, lo, v = b.get("high"), b.get("low"), b.get("volume") or 0
        if hi is None or lo is None or not v:
            continue
        lo_b, hi_b = _bin(min(lo, hi), step), _bin(max(lo, hi), step)
        n = int(round((hi_b - lo_b) / step)) + 1
        for i in range(n):
            k = round(lo_b + i * step, 6)
            prof[k] = prof.get(k, 0.0) + v / n
    return prof


def side_profile(rows: Iterable[Mapping], step: float) -> tuple[dict[float, float], dict[float, float]]:
    """Buy and sell volume at the price each second's trades printed (``last``)."""
    buy: dict[float, float] = {}
    sell: dict[float, float] = {}
    for r in rows:
        px = r.get("last")
        if px is None:
            continue
        k = round(_bin(px, step), 6)
        if r.get("buy_vol"):
            buy[k] = buy.get(k, 0.0) + r["buy_vol"]
        if r.get("sell_vol"):
            sell[k] = sell.get(k, 0.0) + r["sell_vol"]
    return buy, sell


def value_area(prof: Mapping[float, float], step: float, pct: float = 0.70) -> tuple[float, float, float] | None:
    """(VAL, POC, VAH): POC = busiest bin; grow the band from it, adding the busier neighbour, to ``pct`` of volume.
    VAL is the low edge of the lowest bin in the band, VAH the high edge of the highest."""
    if not prof or sum(prof.values()) <= 0:
        return None
    ks = sorted(prof)
    lo_k, hi_k = ks[0], ks[-1]
    n = int(round((hi_k - lo_k) / step)) + 1
    grid = [prof.get(round(lo_k + i * step, 6), 0.0) for i in range(n)]
    p = max(range(n), key=lambda i: grid[i])
    tot, acc, lo, hi = sum(grid), grid[p], p, p
    while acc < pct * tot and (lo > 0 or hi < n - 1):
        up = grid[hi + 1] if hi < n - 1 else -1.0
        dn = grid[lo - 1] if lo > 0 else -1.0
        if up >= dn:
            hi += 1
            acc += up
        else:
            lo -= 1
            acc += dn
    return lo_k + lo * step, lo_k + p * step + step / 2, lo_k + (hi + 1) * step


def vwap(bars: Iterable[Mapping]) -> float | None:
    """Volume-weighted average of each bar's typical price (high + low + close) / 3."""
    num = den = 0.0
    for b in bars:
        v, h, lo, c = b.get("volume") or 0, b.get("high"), b.get("low"), b.get("close")
        if not v or h is None or lo is None or c is None:
            continue
        num += (h + lo + c) / 3.0 * v
        den += v
    return round(num / den, 2) if den > 0 else None


def opening_range(bars: Sequence[Mapping], start: datetime, minutes: int = 30) -> dict | None:
    """High / low of the first ``minutes`` of the cash session; ``done`` once that window has closed."""
    end = start + timedelta(minutes=minutes)
    xs = [b for b in bars if start <= b["ts"] < end]
    if not xs:
        return None
    return {"hi": max(b["high"] for b in xs), "lo": min(b["low"] for b in xs), "done": bars[-1]["ts"] >= end - timedelta(minutes=1)}


# ── sessions + payload ───────────────────────────────────────────────────────────────────────────────────
def session_start(day: date) -> datetime:
    """Globex open for ``day``'s session = 18:00 ET the calendar day before (Sunday 18:00 for Monday)."""
    return datetime.combine(day - timedelta(days=1), GLOBEX_OPEN)


def _pack(prof: Mapping[float, float], buy: Mapping[float, float], sell: Mapping[float, float], step: float) -> dict:
    keys = set(prof) | set(buy) | set(sell)
    if not keys:
        return {}
    lo, hi = min(keys), max(keys)
    n = int(round((hi - lo) / step)) + 1
    ks = [round(lo + i * step, 6) for i in range(n)]
    va = value_area(prof, step)
    return {"lo": lo, "step": step, "vol": [round(prof.get(k, 0.0)) for k in ks],
            "buy": [round(buy.get(k, 0.0)) for k in ks], "sell": [round(sell.get(k, 0.0)) for k in ks],
            "val": va[0] if va else None, "poc": va[1] if va else None, "vah": va[2] if va else None}


def build_symbol(symbol: str, bars: Sequence[Mapping], secs: Sequence[Mapping], now: datetime) -> dict:
    """Cockpit block for one symbol from today's 1-minute bars (whole session) and 1-second rows (since start-up)."""
    step = STEP.get(symbol, 1.0)
    day = now.date()
    s0, rth0, rth1 = session_start(day), datetime.combine(day, RTH_OPEN), datetime.combine(day, RTH_CLOSE)
    bars = sorted((b for b in bars if b.get("ts") and s0 <= b["ts"] < rth1 + timedelta(hours=1)), key=lambda b: b["ts"])
    secs = sorted((r for r in secs if r.get("ts") and r["ts"] >= s0), key=lambda r: r["ts"])
    on_bars = [b for b in bars if b["ts"] < rth0]
    rth_bars = [b for b in bars if rth0 <= b["ts"] < rth1]
    on_secs = [r for r in secs if r["ts"] < rth0]
    rth_secs = [r for r in secs if rth0 <= r["ts"] < rth1]
    last = next((r for r in reversed(secs) if r.get("last") is not None), None)
    px = (last or {}).get("last") or (bars[-1]["close"] if bars else None)
    # CVD + 1-minute trail (close from the bar, CVD at the end of that minute)
    cvd, cvd_rth, by_min = 0.0, 0.0, {}
    for r in secs:
        d = (r.get("buy_vol") or 0) - (r.get("sell_vol") or 0)
        cvd += d
        if rth0 <= r["ts"] < rth1:
            cvd_rth += d
        by_min[r["ts"].replace(second=0, microsecond=0)] = cvd
    trail, run = [], None
    for b in bars:
        run = by_min.get(b["ts"], run)
        trail.append([b["ts"].strftime("%H:%M"), b["close"], round(run) if run is not None else None, b.get("volume")])
    out = {
        "last": px, "bid": (last or {}).get("bid"), "ask": (last or {}).get("ask"),
        "day_vol": (last or {}).get("total_volume"),
        "onh": max((b["high"] for b in on_bars), default=None), "onl": min((b["low"] for b in on_bars), default=None),
        "on": _pack(bar_profile(on_bars, step), *side_profile(on_secs, step), step),
        "rth": _pack(bar_profile(rth_bars, step), *side_profile(rth_secs, step), step),
        "cvd": round(cvd), "cvd_rth": round(cvd_rth),
        # 2026-12-16 one-page read: cash-session VWAP (typical price x volume of the 1-min bars) + 30-min opening range
        "vwap_rth": vwap(rth_bars), "vwap_on": vwap(on_bars),
        "or30": opening_range(rth_bars, rth0, 30),
        "split_from": secs[0]["ts"].strftime("%H:%M") if secs else None,
        "trail": trail,
    }
    return out


def build_live(symbols: Mapping[str, tuple[Sequence[Mapping], Sequence[Mapping]]], now: datetime, status: str) -> dict:
    return {"asof": now.strftime("%Y-%m-%d %H:%M:%S"), "status": status,
            "note": ("Schwab: 1-min bars (whole session) + 1-second quotes. Buy / sell is ROUGH: each second's "
                     "lumped volume goes to the side its last price sat on (ask = buy, bid = sell)."),
            "symbols": {s: build_symbol(s, b, r, now) for s, (b, r) in symbols.items()}}
