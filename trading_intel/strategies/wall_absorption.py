"""Absorption at a gamma wall - live ES / NQ alert (2026-12-17).

Mithil 12/17 (graphic "Absorption at a GEX Put Wall", NQ): "we dont need to test, this is proven, we need to see alert
or live action to make sure we recognized that".

THE PATTERN (put wall; the call wall is the mirror)
  WHERE    price comes down to a put wall - 0DTE or Week book (biggest put gamma, the Auction tab's line, moved onto ES / NQ by the
           live future - index gap) that ALREADY stood there when the low printed (a wall that jumps under an old
           low does not count). Bids often step in a few points ABOVE the wall, so the low may sit up to
           ``zone`` above it, or poke ``pierce`` through it.
  WHAT     sellers hit the bid hard at the lows (net sold >= ``min_net`` contracts and >= ``min_share`` of the volume
           inside ``band`` of the low, over the last ``window_s``) and price stalls there (``stall_s`` seconds of
           trading inside that band) - effort, no result.
  HOLD     no new low for ``hold_s`` seconds.
  CONFIRM  price trades back ``reclaim`` above the low (and above the selling) = the sellers are trapped -> ALERT.
           Only at the moment of the turn: price must have been within ``reclaim`` of the low in the last ``fresh_s``
           seconds (2026-12-17 replay: without it, an old low sliding out of the window gave a late alert 18 pts up).
  INVALID  after a confirm, a trade ``fail`` beyond the wall (price accepts below it) -> FAILED note.
Call wall: buyers lift the offer at the highs, highs hold, price drops back ``reclaim`` = buyers trapped.

Buy / sell comes from the Schwab 1-second feed (market/es_tape.SecondBook): rough, each second's lumped volume goes to
the side its last trade sat on. Cash session only (09:30-16:00 ET). Pure Python (no I/O) except ``record``.
Only ``strategies/`` modules write to ``signals`` (CLAUDE.md rule 4) - signal_type ``wall_absorption``.
Record: project doc claude/absorption-put-wall-20261217.md (rules, replay, limits).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

SIGNAL_TYPE = "wall_absorption"
RTH_OPEN, RTH_CLOSE = time(9, 30), time(16, 0)


@dataclass(frozen=True)
class Params:
    zone: float        # the extreme may sit this far on the near side of the wall (bids / offers front-run it)
    pierce: float      # ... or poke this far through it and still count as held
    band: float        # price band at the extreme where the stacked selling / buying is counted
    reclaim: float     # move back from the extreme that confirms
    min_net: float     # contracts net sold (put wall) / bought (call wall) inside the band
    min_share: float   # that side's share of the band's volume
    stall_s: int       # seconds of trading inside the band (price stalls there)
    hold_s: int        # the extreme must stand this long with no new extreme
    fail: float        # after a confirm: a trade this far through the wall = failed
    window_s: int = 900
    cooldown_s: int = 1800
    fresh_s: int = 60      # the turn must be happening now: price was within ``reclaim`` of the extreme this recently


# 2026-12-17: set so it fires rarely - replay of 12/11-12/17 (5 cash sessions) gave 8 alerts (ES 7, NQ 1).
PARAMS: dict[str, Params] = {
    "ES": Params(zone=5.0, pierce=1.5, band=1.5, reclaim=4.0, min_net=2000, min_share=0.65, stall_s=60, hold_s=120,
                 fail=3.0),
    "NQ": Params(zone=20.0, pierce=6.0, band=6.0, reclaim=15.0, min_net=450, min_share=0.60, stall_s=60, hold_s=120,
                 fail=12.0),
}


@dataclass
class _Side:
    state: str = "idle"                 # idle / armed / confirmed
    wall: float | None = None
    ev: dict | None = None              # the confirmed event (while confirmed)
    failed: bool = False
    info: dict = field(default_factory=dict)


class Detector:
    """One symbol. Call ``step`` every few seconds with today's 1-second rows (sorted, growing list) and the walls."""

    def __init__(self, symbol: str, params: Params | None = None) -> None:
        self.symbol = symbol
        self.p = params or PARAMS[symbol]
        self.sides: dict[tuple[str, str], _Side] = {}
        self.hist: dict[tuple[str, str], list[tuple[datetime, float]]] = {}   # where each wall stood, minute by minute
        self.events: list[dict] = []
        self.seen: list[tuple[str, float]] = []   # (side, wall) confirmed today - one alert per wall, restart safety
        self._i0 = 0

    # ── window ──────────────────────────────────────────────────────────────────────────────────────────
    def _window(self, rows: Sequence[Mapping], now: datetime) -> list[Mapping]:
        start = now - timedelta(seconds=self.p.window_s)
        if self._i0 > len(rows):
            self._i0 = 0
        i = self._i0
        while i < len(rows) and rows[i]["ts"] <= start:
            i += 1
        self._i0 = i
        return [r for r in rows[i:] if r["ts"] <= now and r.get("last") is not None]

    def _measure(self, side: str, win: Sequence[Mapping]) -> dict:
        p, put = self.p, side == "put"
        pxs = [r["last"] for r in win]
        ext = min(pxs) if put else max(pxs)
        t_ext = next(r["ts"] for r in win if r["last"] == ext)
        band = [r for r in win if (r["last"] <= ext + p.band if put else r["last"] >= ext - p.band)]
        buy = sum(r.get("buy_vol") or 0 for r in band)
        sell = sum(r.get("sell_vol") or 0 for r in band)
        hit, lift = (sell, buy) if put else (buy, sell)
        t_end = win[-1]["ts"] - timedelta(seconds=p.fresh_s)
        sgn = 1.0 if put else -1.0
        near_ext = any(sgn * (r["last"] - ext) < p.reclaim for r in win if r["ts"] >= t_end)
        return {"ext": ext, "t_ext": t_ext, "fresh": near_ext, "net": hit - lift, "share": hit / (hit + lift) if hit + lift else 0.0,
                "stall_s": sum(1 for r in band if (r.get("vol") or 0) > 0), "px": win[-1]["last"]}

    def _in_zone(self, side: str, ext: float, wall: float) -> bool:
        p = self.p
        if side == "put":
            return wall - p.pierce <= ext <= wall + p.zone
        return wall - p.zone <= ext <= wall + p.pierce

    def _wall_at(self, key: tuple[str, str], t: datetime) -> float | None:
        h = self.hist.get(key) or []
        at = [w for ts, w in h if ts <= t]
        return at[-1] if at else None

    # ── main ────────────────────────────────────────────────────────────────────────────────────────────
    def step(self, rows: Sequence[Mapping], now: datetime, walls: Sequence[Mapping]) -> list[dict]:
        """walls: [{"side": "put" | "call", "book": "0DTE" | "Week", "fut": price on the future, "idx": strike}].
        Returns NEW events (confirmed / failed) - each one is an alert."""
        for w in walls:
            if w.get("fut") is None:
                continue
            key = (w["side"], w["book"])
            h = self.hist.setdefault(key, [])
            if not h or h[-1][1] != w["fut"] or (now - h[-1][0]).total_seconds() >= 60:
                h.append((now, float(w["fut"])))
                cut = now - timedelta(seconds=self.p.window_s + 120)
                while len(h) > 1 and h[1][0] <= cut:
                    h.pop(0)
        if not (RTH_OPEN <= now.time() < RTH_CLOSE):
            return []
        win = self._window(rows, now)
        if len(win) < 2:
            return []
        out = []
        by_key = {(w["side"], w["book"]): w for w in walls if w.get("fut") is not None}
        for key in sorted(set(by_key) | set(self.sides)):
            ev = self._side(key, win, now, by_key.get(key))
            if ev:
                self.events.append(ev)
                out.append(ev)
        return out

    def _side(self, key: tuple[str, str], win: Sequence[Mapping], now: datetime, wall: Mapping | None) -> dict | None:
        side, book = key
        p, put = self.p, side == "put"
        s = self.sides.setdefault(key, _Side())
        m = self._measure(side, win)
        sgn = 1.0 if put else -1.0                           # +1: back UP from a low; -1: back DOWN from a high
        if s.state == "confirmed":
            ev = s.ev or {}
            gone = (now - ev["ts"]).total_seconds() >= p.cooldown_s
            through = (m["px"] <= ev["wall"] - p.fail) if put else (m["px"] >= ev["wall"] + p.fail)
            if through and not s.failed:
                s.failed = True
                s.info = {"state": "failed", "wall": ev["wall"], "since": now.strftime("%H:%M:%S")}
                return dict(ev, kind="failed", ts=now, px=m["px"])
            if gone:
                self.sides[key] = _Side()
            return None
        if not wall:
            self.sides[key] = _Side()
            return None
        w = float(wall["fut"])
        w_then = self._wall_at(key, m["t_ext"])              # the wall must already have stood there at the extreme
        heavy = m["net"] >= p.min_net and m["share"] >= p.min_share and m["stall_s"] >= p.stall_s
        held = (now - m["t_ext"]).total_seconds() >= p.hold_s
        near = self._in_zone(side, m["ext"], w)
        ok = near and w_then is not None and self._in_zone(side, m["ext"], w_then) and heavy and held
        back = sgn * (m["px"] - m["ext"])
        s.info = {"state": s.state, "book": book, "wall": round(w, 2), "idx": wall.get("idx"), "ext": m["ext"],
                  "net": round(m["net"]), "share": round(m["share"], 2), "stall_s": m["stall_s"], "near": near}
        if not ok:
            s.state = "idle"
            s.info["state"] = "idle"
            return None
        if back >= p.reclaim and back >= p.band and m["fresh"]:
            if any(sd == side and abs(sw - w) <= p.zone for sd, sw in self.seen):
                return None
            self.seen.append((side, w))
            ev = {"kind": "confirmed", "symbol": self.symbol, "side": side, "wall": round(w, 2),
                  "idx": wall.get("idx"), "book": book, "ext": m["ext"],
                  "t_ext": m["t_ext"], "net": round(m["net"]), "share": round(m["share"], 2),
                  "stall_s": m["stall_s"], "px": m["px"], "ts": now,
                  "invalid": round(w - p.fail if put else w + p.fail, 2)}
            s.state, s.ev, s.failed = "confirmed", ev, False
            s.info = {"state": "confirmed", "book": book, "wall": round(w, 2), "since": now.strftime("%H:%M:%S")}
            return ev
        if s.state != "armed":
            s.state = "armed"
            s.info["since"] = now.strftime("%H:%M:%S")
        s.info["state"] = "armed"
        return None

    def status(self) -> dict:
        """Page block: what each side / book is doing now + today's events."""
        return {"watch": [dict(v.info, side=k[0], book=k[1]) for k, v in sorted(self.sides.items()) if v.info],
                "events": [jsonable(e) for e in self.events]}


# ── output helpers ─────────────────────────────────────────────────────────────────────────────────────────
def jsonable(ev: Mapping) -> dict:
    return {k: (v.strftime("%H:%M:%S") if isinstance(v, datetime) else v) for k, v in ev.items()}


def _n(x: float | None, d: int = 2) -> str:
    return "–" if x is None else f"{x:,.{d}f}"


def alert_text(ev: Mapping, idx_name: str) -> str:
    """Plain-words Telegram message (HTML)."""
    sym, put = ev["symbol"], ev["side"] == "put"
    t = ev["ts"].strftime("%H:%M") if isinstance(ev["ts"], datetime) else str(ev["ts"])[:5]
    wall = f"{'put' if put else 'call'} wall {_n(ev['wall'])} ({idx_name} {_n(ev.get('idx'), 0)})"
    if ev["kind"] == "failed":
        return (f"❌ <b>{sym} absorption FAILED</b> {t} ET\nPrice traded {_n(ev['px'])}, through the {wall}. "
                f"The {'buyers' if put else 'sellers'} who stepped in are now losing - "
                f"the wall is not holding, the move can speed up.")
    who, what = ("Sellers", "sold") if put else ("Buyers", "bought")
    turn = "up" if put else "down"
    hold = "low" if put else "high"
    return (f"{'🟢' if put else '🔴'} <b>{sym} absorption at the {wall}</b> {t} ET\n"
            f"{who} hit it hard: ~{ev['net']:,} contracts net {what} at the {hold}s "
            f"({round(ev['share'] * 100)}% of the volume there), but the {hold} {_n(ev['ext'])} held. "
            f"Price is back {turn} to {_n(ev['px'])} -> those {who.lower()} are trapped.\n"
            f"Wrong if price trades {_n(ev['invalid'])} ({'below' if put else 'above'} the wall).")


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


# ── walls from the Auction tab's own feed (es_stream) ──────────────────────────────────────────────────────
INDEX = {"ES": "SPX", "NQ": "NDX"}
MAX_AGE_S = {"SPX": 600, "NDX": 300}     # older option levels are not used


def walls_from_opt(symbol: str, opt: Mapping, basis: Mapping, now: datetime) -> list[dict]:
    """The Auction tab's walls (``es_live.json`` "opt": 0DTE + Week books) moved onto the future by the live basis.
    Stale levels (SPX map > 10 min old, NDX quotes > 5 min old) give no walls -> no alert."""
    idx = INDEX[symbol]
    o, b = opt.get(idx) or {}, basis.get(symbol)
    if not o.get("found") or b is None:
        return []
    if idx == "NDX":
        if o.get("age_s") is None or o["age_s"] > MAX_AGE_S["NDX"]:
            return []
    else:
        try:
            age = (now - datetime.fromisoformat(str(o.get("asof"))[:19].replace("T", " "))).total_seconds()
        except ValueError:
            return []
        if age > MAX_AGE_S["SPX"]:
            return []
    out = []
    for key, book in (("zero", "0DTE"), ("week", "Week")):
        bk = o.get(key) or {}
        for side in ("put", "call"):
            k = bk.get(side + "_wall")
            if k is not None:
                out.append({"side": side, "book": book, "idx": k, "fut": round(float(k) + float(b), 2)})
    return out
