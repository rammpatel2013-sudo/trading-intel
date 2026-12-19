"""Absorption at an auction level - live ES / NQ alert (2026-12-18, auction-theory version).

Mithil 12/17: "we need to see alert or live action"; then "that's not the way it's supposed to be ... Dog tail twitter
has lots of auction theory"; 12/18 "build this". This replaces the 12/17 gamma-wall version: the 0DTE wall follows
price and jumps around all day (TTWD's own test: walls break 74-88% of the time), the old rule had no "effort against
normal" check and no auction context.

THE PATTERN (at a low; a high is the mirror)
  WHERE      a value-area level from the 08:10 auction read (``auction_read.json`` ladder, on the future): a past
             day's, this week's, last week's or the 3-week value high / value low / POC. The extreme must sit within
             ``near`` of it. Replay 12/11-12/18 (22 alerts with every ladder level): value levels went their way 6 of
             11 (ES 5 of 7); option walls 0 of 5; old cash highs / lows and the overnight range 1 of 6 -> value only.
  EFFORT     the last 5 minutes traded >= ``vol_x`` x the normal 5-minute volume for that time of day (bars_15m, last
             20 sessions), and the side hitting the level did >= ``min_share`` of the volume in the ``ext_rows`` price
             rows at the extreme (sellers at a low, buyers at a high).
  NO RESULT  the 5-minute range is <= ``range_x`` x its normal (today's finished 5-minute ranges once there are 6,
             else the 15-minute history).
  TURN       the last 2 minutes flip to the other side (net bought after the low) and price is back ``turn`` (2 rows)
             off the extreme, with the extreme made in the last 4 minutes -> ALERT, once per level per side per day.
  WRONG IF   two finished 5-minute closes beyond the level by ``fail`` -> FAILED note.
Buy / sell comes from the Schwab 1-second feed (rough: each second's lumped volume goes to the side its last trade sat
on; no true footprint). Cash session only (09:30-16:00 ET). Pure Python except ``record``. Only ``strategies/``
modules write to ``signals`` (CLAUDE.md rule 4) - signal_type ``wall_absorption`` (kept so history stays in one place).
2026-12-18 night: hitting-side share 60% -> 55% (Mithil). Replay 12/11-12/18: ES 7 alerts / 5 won -> 9 / 6
(added 12/14 12:16 won +31/-0.75, 12/16 12:47 lost; 12/16 14:03 now 13:57), NQ 5 / 1 -> 6 / 2 (added 12/14 12:01 won).
The 12/18 09:34 low at the 12/17 POC still does not fire: a fast drop and V-turn (range 1.6x normal), not a stall.
Side names: "low" = absorption at a low (bullish), "high" = at a high (bearish).
Record: project doc claude/absorption-put-wall-20261217.md.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

SIGNAL_TYPE = "wall_absorption"
RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)
WIN_S, TURN_S, EXT_MAX_AGE_S = 300, 120, 240
LEVEL_KINDS = ("value",)


@dataclass(frozen=True)
class Params:
    row: float          # price row (ES 1 pt, NQ 5 pts)
    near: float         # the extreme sits within this of the level
    fail: float         # a 5-minute close this far beyond the level counts against it
    vol_x: float = 1.5  # 5-minute volume vs normal for the time of day
    min_share: float = 0.55   # 2026-12-18 Mithil 'yes' (was 0.60): replay 12/11-12/18 ES 9 alerts 6 won, NQ 6 / 2
    ext_rows: int = 2
    range_x: float = 1.2
    turn_rows: int = 2

    @property
    def turn(self) -> float:
        return self.row * self.turn_rows


PARAMS: dict[str, Params] = {"ES": Params(row=1.0, near=2.0, fail=1.0), "NQ": Params(row=5.0, near=10.0, fail=5.0)}


def _mod(t: datetime | time) -> int:
    return t.hour * 60 + t.minute


def normal_5m(bars15: Sequence[Mapping], today: date, sessions: int = 20) -> dict[str, dict[int, float]]:
    """From 15-minute bars: per 15-min slot (minute of day), the median 5-minute volume and range over the last
    ``sessions`` days before today. Range is scaled by 1/sqrt(3) (a third of the time)."""
    by_day: dict[date, list[Mapping]] = {}
    for b in bars15:
        d = b["ts"].date()
        if d < today and RTH_OPEN <= b["ts"].time() < RTH_CLOSE:
            by_day.setdefault(d, []).append(b)
    days = sorted(by_day)[-sessions:]
    vol: dict[int, list[float]] = {}
    rng: dict[int, list[float]] = {}
    for d in days:
        for b in by_day[d]:
            k = _mod(b["ts"])
            vol.setdefault(k, []).append(float(b.get("volume") or 0.0) / 3.0)
            if b.get("high") is not None and b.get("low") is not None:
                rng.setdefault(k, []).append((float(b["high"]) - float(b["low"])) / 3 ** 0.5)
    return {"vol": {k: statistics.median(v) for k, v in vol.items() if len(v) >= 5},
            "rng": {k: statistics.median(v) for k, v in rng.items() if len(v) >= 5},
            "days": len(days)}


def levels_from_read(read: Mapping, symbol: str, today: date) -> list[dict]:
    """Today's auction levels on the future from ``auction_read.json``. A read from another day gives none."""
    if str(read.get("built") or "")[:10] != today.isoformat():
        return []
    m = ((read.get("markets") or {}).get(symbol)) or {}
    out: list[dict] = []
    near = PARAMS[symbol].near
    for e in sorted(m.get("ladder") or [], key=lambda e: -(e.get("fut") or 0)):
        kind, lab = e.get("kind"), str(e.get("label") or "")
        if e.get("fut") is None or kind not in LEVEL_KINDS:
            continue
        if out and abs(out[-1]["fut"] - float(e["fut"])) <= near:      # close levels count as one zone
            if len(out[-1]["label"]) < 60:
                out[-1]["label"] += "; " + lab
            continue
        out.append({"fut": float(e["fut"]), "cash": e.get("cash"), "label": lab, "kind": kind})
    return out


@dataclass
class _Watch:
    info: dict = field(default_factory=dict)


class Detector:
    """One symbol. ``step`` every few seconds with today's 1-second rows (sorted, growing list) and today's levels."""

    def __init__(self, symbol: str, params: Params | None = None, normal: Mapping | None = None) -> None:
        self.symbol = symbol
        self.p = params or PARAMS[symbol]
        self.normal = normal or {"vol": {}, "rng": {}}
        self.events: list[dict] = []
        self.seen: list[tuple[str, float]] = []     # (side, level) alerted today - restart safe via signals
        self.watch: dict[str, _Watch] = {"low": _Watch(), "high": _Watch()}
        self.blocks: dict[datetime, list[float]] = {}  # 5-min block start -> [high, low, close]
        self._j = 0
        self.open: list[dict] = []                   # confirmed events still being checked for failure

    # ── 5-minute blocks (for today's normal range and the failure closes) ───────────────────────────────
    def _feed_blocks(self, rows: Sequence[Mapping]) -> None:
        if self._j > len(rows):
            self._j = 0
        for r in rows[self._j:]:
            px = r.get("last")
            if px is None or not (RTH_OPEN <= r["ts"].time() < RTH_CLOSE):
                continue
            k = r["ts"].replace(minute=r["ts"].minute - r["ts"].minute % 5, second=0, microsecond=0)
            b = self.blocks.get(k)
            if b is None:
                self.blocks[k] = [px, px, px]
            else:
                b[0], b[1], b[2] = max(b[0], px), min(b[1], px), px
        self._j = len(rows)

    def _finished(self, now: datetime) -> list[tuple[datetime, list[float]]]:
        cur = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
        return [(k, v) for k, v in sorted(self.blocks.items()) if k < cur]

    def _norm(self, now: datetime) -> tuple[float | None, float | None]:
        slot = _mod(now - timedelta(seconds=WIN_S // 2))
        slot -= slot % 15
        vol = (self.normal.get("vol") or {}).get(slot)
        fin = self._finished(now)
        if len(fin) >= 6:
            rng = statistics.median(v[0] - v[1] for _, v in fin)
        else:
            rng = (self.normal.get("rng") or {}).get(slot)
        return vol, rng

    # ── main ────────────────────────────────────────────────────────────────────────────────────────────
    def step(self, rows: Sequence[Mapping], now: datetime, levels: Sequence[Mapping]) -> list[dict]:
        """Returns NEW events (confirmed / failed) - each one is an alert."""
        self._feed_blocks(rows)
        if not (RTH_OPEN <= now.time() < RTH_CLOSE):
            return []
        out = self._failures(now)
        start = now - timedelta(seconds=WIN_S)
        win = [r for r in rows[-(WIN_S + 60):] if start < r["ts"] <= now and r.get("last") is not None]
        if len(win) < 60 or not levels:
            for w in self.watch.values():
                w.info = {}
            return self._keep(out)
        vol_n, rng_n = self._norm(now)
        for side in ("low", "high"):
            ev = self._side(side, win, now, levels, vol_n, rng_n)
            if ev:
                out.append(ev)
        return self._keep(out)

    def _keep(self, evs: list[dict]) -> list[dict]:
        self.events.extend(evs)
        return evs

    def _side(self, side: str, win: Sequence[Mapping], now: datetime, levels: Sequence[Mapping],
              vol_n: float | None, rng_n: float | None) -> dict | None:
        p, low = self.p, side == "low"
        sgn = 1.0 if low else -1.0
        pxs = [r["last"] for r in win]
        ext = min(pxs) if low else max(pxs)
        t_ext = next(r["ts"] for r in reversed(win) if r["last"] == ext)
        lv = min(levels, key=lambda l: abs(l["fut"] - ext))
        w = self.watch[side]
        if abs(lv["fut"] - ext) > p.near:
            w.info = {}
            return None
        vol5 = sum(r.get("vol") or 0 for r in win)
        rng5 = max(pxs) - min(pxs)
        band = [r for r in win if r["ts"] <= t_ext and sgn * (r["last"] - ext) <= p.row * p.ext_rows - 1e-9]   # into the extreme
        buy = sum(r.get("buy_vol") or 0 for r in band)
        sell = sum(r.get("sell_vol") or 0 for r in band)
        hit, lift = (sell, buy) if low else (buy, sell)
        share = hit / (hit + lift) if hit + lift else 0.0
        vol_x = vol5 / vol_n if vol_n else None
        range_x = rng5 / rng_n if rng_n else None
        effort = vol_x is not None and vol_x >= p.vol_x and share >= p.min_share
        no_result = range_x is not None and range_x <= p.range_x
        w.info = {"state": "armed" if effort and no_result else "near", "side": side, "wall": round(lv["fut"], 2),
                  "label": lv["label"], "book": lv["kind"], "ext": ext, "vol_x": vol_x and round(vol_x, 2),
                  "share": round(share, 2), "range_x": range_x and round(range_x, 2)}
        if not (effort and no_result):
            return None
        last2 = [r for r in win if r["ts"] > now - timedelta(seconds=TURN_S)]
        net2 = sum((r.get("buy_vol") or 0) - (r.get("sell_vol") or 0) for r in last2)
        px = win[-1]["last"]
        fresh = (now - t_ext).total_seconds() <= EXT_MAX_AGE_S and t_ext <= now - timedelta(seconds=20)
        if not (fresh and sgn * net2 > 0 and sgn * (px - ext) >= p.turn):
            return None
        if any(sd == side and abs(sw - lv["fut"]) <= p.near for sd, sw in self.seen):
            return None
        self.seen.append((side, lv["fut"]))
        ev = {"kind": "confirmed", "symbol": self.symbol, "side": side, "wall": round(lv["fut"], 2),
              "idx": lv.get("cash"), "label": lv["label"], "book": lv["kind"], "ext": ext, "t_ext": t_ext,
              "net": round(hit - lift), "share": round(share, 2), "vol_x": round(vol_x, 2), "range_x": round(range_x, 2),
              "px": px, "ts": now, "invalid": round(lv["fut"] - p.fail if low else lv["fut"] + p.fail, 2)}
        self.open.append(ev)
        w.info = dict(w.info, state="confirmed", since=now.strftime("%H:%M:%S"))
        return ev

    def _failures(self, now: datetime) -> list[dict]:
        out = []
        fin = self._finished(now)
        for ev in list(self.open):
            low = ev["side"] == "low"
            closes = [v[2] for k, v in fin if k >= ev["ts"]]
            beyond = [(c < ev["invalid"]) if low else (c > ev["invalid"]) for c in closes]
            if len(beyond) >= 2 and beyond[-1] and beyond[-2]:
                self.open.remove(ev)
                out.append(dict(ev, kind="failed", ts=now, px=closes[-1]))
            elif (now - ev["ts"]).total_seconds() > 3600:
                self.open.remove(ev)
        return out

    def status(self) -> dict:
        """Page block: what each side is doing now + today's events."""
        return {"watch": [dict(w.info) for w in self.watch.values() if w.info],
                "events": [jsonable(e) for e in self.events]}


# ── output helpers ─────────────────────────────────────────────────────────────────────────────────────────
def jsonable(ev: Mapping) -> dict:
    return {k: (v.strftime("%H:%M:%S") if isinstance(v, datetime) else v) for k, v in ev.items()}


def _n(x: float | None, d: int = 2) -> str:
    return "–" if x is None else f"{x:,.{d}f}"


def alert_text(ev: Mapping, idx_name: str) -> str:
    """Plain-words Telegram message (HTML)."""
    sym, low = ev["symbol"], ev["side"] == "low"
    t = ev["ts"].strftime("%H:%M") if isinstance(ev["ts"], datetime) else str(ev["ts"])[:5]
    where = f"{_n(ev['wall'])} ({ev.get('label') or 'level'}"
    where += f", {idx_name} {_n(ev.get('idx'), 0)})" if ev.get("idx") is not None else ")"
    if ev["kind"] == "failed":
        return (f"❌ <b>{sym} absorption FAILED</b> {t} ET\nTwo 5-minute closes {'below' if low else 'above'} "
                f"{where}, last {_n(ev['px'])}. The level is not holding - the move can carry on.")
    who, what = ("Sellers", "sold") if low else ("Buyers", "bought")
    return (f"{'🟢' if low else '🔴'} <b>{sym} absorption at {where}</b> {t} ET\n"
            f"{who} pushed hard: 5-min volume {ev['vol_x']:.1f}x normal, {round(ev['share'] * 100)}% {what} at the "
            f"{'low' if low else 'high'} {_n(ev['ext'])}, but price barely moved ({ev['range_x']:.1f}x a normal range). "
            f"Now the other side is in control and price is back to {_n(ev['px'])} -> those {who.lower()} are trapped.\n"
            f"Wrong if two 5-min closes {'below' if low else 'above'} {_n(ev['invalid'])}.")


def signal_row(ev: Mapping) -> dict[str, Any]:
    return {"ts": ev["ts"], "symbol": ev["symbol"], "signal_type": SIGNAL_TYPE, "confidence": None,
            "payload": jsonable(ev)}


def record(session: Any, ev: Mapping) -> None:
    """Write one event to ``signals`` (caller commits)."""
    from trading_intel.memory.models import Signal

    session.add(Signal(**signal_row(ev)))


def seen_from_rows(rows: Sequence[Mapping]) -> list[tuple[str, float]]:
    """Today's confirmed events from ``signals`` payloads -> Detector.seen (no repeat alert after a restart)."""
    return [(pl["side"], float(pl["wall"])) for pl in rows
            if pl.get("kind") == "confirmed" and pl.get("wall") is not None and pl.get("side")]


INDEX = {"ES": "SPX", "NQ": "NDX"}
TELEGRAM_SYMS = ("ES",)   # 12/18 replay: ES 5 of 7 alerts went their way, NQ 1 of 5 -> NQ shown + saved, no message
