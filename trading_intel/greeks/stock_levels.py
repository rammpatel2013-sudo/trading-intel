"""One stock's option levels over the next 21 days: call wall, put wall, gamma flip, vanna flip (2026-12-21).

Mithil 12/21 19:22: "create a gamma girl style card showing call wall put wall gamma Vanna flip. DTE selected: total
21 days. It might be 2-3 or more based on options data". Every number comes from the house definitions
(greeks/defs.py, wall_def.py); this file only picks the contracts and adds them up. Pure, no I/O.

    expiries   every one settling within 21 calendar days; none in that window -> the nearest one (said on the card)
    weight     D5 "activity" = prior-close OI + today's volume (a proxy, not observed dealer positions)
    sign       calls +, puts - (an assumption about who holds what)
    walls      D7 wall_def: biggest call pile at or above the price, biggest put pile at or below
    flips      D6 flip_scan, gamma and vanna: the crossing nearest the price inside 3 expected moves; None = no flip
    gamma now  D5 GEX at the current price, $ per 1% move
Descriptor only (rule 4).
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

import numpy as np

from trading_intel.greeks import defs as D
from trading_intel.greeks import wall_def as W

DTE_MAX = 21


@dataclass
class Leg:
    expiry: date
    strike: float
    cp: str            # "C" / "P"
    iv: float
    oi: float
    volume: float


@dataclass
class Levels:
    spot: float
    asof: datetime
    expiries: list[date] = field(default_factory=list)
    fallback: bool = False              # no expiry inside 21 days: the nearest one is used
    call_wall: float | None = None
    put_wall: float | None = None
    gamma_flip: float | None = None
    vanna_flip: float | None = None
    gex: float = 0.0                    # $ per 1% move at the current price (calls +, puts -)
    em: float = 0.0                     # one expected move to the last expiry
    step: float = 1.0
    by_strike: dict[float, float] = field(default_factory=dict)   # net $ gamma per 1% move at each strike
    contracts: int = 0
    front: date | None = None           # the next expiry
    front_move: float = 0.0             # its at-the-money straddle, about 0.8 x price x IV x sqrt(time): the priced-in move


def pick_expiries(expiries: Iterable[date], asof: datetime, dte_max: int = DTE_MAX) -> tuple[list[date], bool]:
    live = sorted({e for e in expiries if D.years_to_settlement(e, asof) is not None})
    inside = [e for e in live if (e - asof.date()).days <= dte_max]
    return (inside, False) if inside or not live else (live[:1], True)


def levels(legs: Iterable[Leg], spot: float, asof: datetime, rate: D.RateCurve | None = None,
           dte_max: int = DTE_MAX) -> Levels | None:
    legs = [x for x in legs if x.strike > 0 and 0 < (x.iv or 0) < 5 and ((x.oi or 0) + (x.volume or 0)) > 0]
    if not legs or not spot or spot <= 0:
        return None
    exps, fb = pick_expiries((x.expiry for x in legs), asof, dte_max)
    legs = [x for x in legs if x.expiry in exps]
    if not legs:
        return None
    rate = rate or D.LAST_RESORT
    K = np.array([x.strike for x in legs])
    T = np.array([D.years_to_settlement(x.expiry, asof) for x in legs], float)
    iv = np.array([x.iv for x in legs])
    cp = [x.cp for x in legs]
    oi, vol = np.array([x.oi or 0 for x in legs], float), np.array([x.volume or 0 for x in legs], float)
    r = np.array([D.rate_for(t, rate) for t in T])
    F = spot * np.exp(r * T)
    w = D.weight(oi, vol)
    g = D.greeks(spot, K, T, iv, F, r, cp)["gamma"]
    dollar = D.side_sign(cp) * np.nan_to_num(g) * w * D.DEFAULT_MULTIPLIER * spot * spot * 0.01
    out = Levels(spot=spot, asof=asof, expiries=exps, fallback=fb, contracts=int(w.sum()))
    for k, v in zip(K, dollar, strict=True):
        out.by_strike[float(k)] = out.by_strike.get(float(k), 0.0) + float(v)
    out.gex = float(dollar.sum())
    wl = W.walls_from_rows([W.Raw(x.expiry, x.strike, x.cp, float(gg * x.oi) if np.isfinite(gg) else 0.0, x.oi, x.volume,
                                  float(gg) if np.isfinite(gg) else 0.0) for x, gg in zip(legs, g, strict=True)], spot=spot)
    out.call_wall, out.put_wall = wl["call_wall"], wl["put_wall"]
    ks = np.unique(K)
    out.step = max(float(np.median(np.diff(ks))) if len(ks) > 2 else spot * 0.01, spot * 0.0005)
    near = (np.abs(K / spot - 1) <= 0.03) & (np.array([x.expiry for x in legs]) == exps[0])
    atm = float(np.median(iv[near])) if near.any() else float(np.median(iv))
    out.front, out.front_move = exps[0], 0.8 * spot * atm * math.sqrt(max(D.years_to_settlement(exps[0], asof) or 0.0, 0.0))
    out.em = D.expected_move(spot, atm, max(D.trading_sessions_between(asof, exps[-1]), 0.25))
    book = D.Book.build(K, T, iv, cp, w, F, r, spot)
    for kind in ("gamma", "vanna"):
        res = D.flip_scan(book, out.step, out.em, kind, reach=0.5)
        setattr(out, f"{kind}_flip", float(res.official.price) if res.official else None)
    return out


def legs_from_chain(df) -> list[Leg]:  # noqa: ANN001 - the CVForge chain frame (clients/cvforge.chain)
    out = []
    for e, k, kind, iv, oi, v in zip(df["expiration"], df["strike"], df["opt_kind"], df["iv"], df["oi"], df["volume"], strict=True):
        try:
            exp = e if isinstance(e, date) else date.fromisoformat(str(e)[:10])
        except ValueError:
            continue
        f = lambda x: 0.0 if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)  # noqa: E731
        out.append(Leg(exp, f(k), "C" if str(kind).upper().startswith("C") else "P", f(iv), f(oi), f(v)))
    return out
