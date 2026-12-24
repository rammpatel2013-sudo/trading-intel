"""Daily-brief tape pillar: price board, bottom checklist, washout /6, follow-through day,
VIX-shock base rate and a posture line (2026-11-13 overnight; brief item 5, backlog #39 #41 #89,
Tao T1/T4/T5, Mithil's "Is it a bottom?" sheet).

Reads banked rows only (quotes_daily, vix_data, breadth_snapshots, the EOD option book via
get_profile) - no vendor calls. Every item that needs data we don't collect says "no data"
instead of guessing. 2026-11-22 (monday1 #6): NYSE+Nasdaq common-stock breadth (exchange_breadth job ->
breadth_snapshots source nyse_nasdaq) turns on the spike / super-spike / new-lows items and the up-volume
share; the Cboe equity put/call ratio (cboe_putcall job -> flow_snapshots CBOE_EQUITY) replaces the manual
AAII item and the washout's retail item; the CNBC item reads banked Google-News headlines (news_flags job ->
documents source cnbc_turmoil). $DANC (manual, no source) was removed. Descriptive regime context only (rule 4).
"""
from __future__ import annotations

from datetime import date
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.market import bottom_math as bmx
from trading_intel.market import exchange_breadth as xb
from trading_intel.memory.models import BreadthSnapshot, Document, FlowSnapshot, QuoteDaily, VixData

log = structlog.get_logger(__name__)
BOARD = ("SPX", "SPY", "QQQ", "IWM", "RSP", "SMH", "DIA")


def _bars(session: Session, sym: str, n: int = 400) -> list[QuoteDaily]:
    rows = session.execute(select(QuoteDaily).where(QuoteDaily.symbol == sym)
                           .order_by(QuoteDaily.date.desc()).limit(n)).scalars().all()
    return list(reversed(rows))


def price_board(session: Session) -> list[dict[str, Any]]:
    """#39: each index/ETF vs its 10 / 21 / 50 / 200-day averages."""
    from trading_intel.market.prices import finished_session

    want = finished_session()
    out = []
    for sym in BOARD:
        b = _bars(session, sym, 260)
        if len(b) < 22:
            continue
        if b[-1].date < want:       # 2026-12-23: a row a day behind the others is left out, not shown as the last close
            log.warning("brief_tape.board_late", symbol=sym, newest=str(b[-1].date), want=str(want))
            continue
        c = [float(x.close) for x in b]
        row = {"symbol": sym, "close": c[-1], "chg": 100 * (c[-1] / c[-2] - 1),
               "off_high": 100 * (c[-1] / max(c) - 1), "as_of": b[-1].date.isoformat()}
        for n in (10, 21, 50, 200):
            row[f"above_{n}"] = (c[-1] > sum(c[-n:]) / n) if len(c) >= n else None
        out.append(row)
    return out


def _vix(session: Session, n: int = 400) -> list[VixData]:
    rows = session.execute(select(VixData).where(VixData.vix.isnot(None))
                           .order_by(VixData.date.desc()).limit(n)).scalars().all()
    return list(reversed(rows))


def _breadth(session: Session, n: int = 15) -> list[BreadthSnapshot]:
    rows = session.execute(select(BreadthSnapshot).where(BreadthSnapshot.source == "fmp_sp500")
                           .order_by(BreadthSnapshot.ts.desc()).limit(n)).scalars().all()
    return list(reversed(rows))


def _xbreadth(session: Session, n: int = 15) -> list[BreadthSnapshot]:
    """NYSE+Nasdaq common-stock breadth (exchange_breadth job), oldest first."""
    rows = session.execute(select(BreadthSnapshot).where(BreadthSnapshot.source == "nyse_nasdaq")
                           .order_by(BreadthSnapshot.ts.desc()).limit(n)).scalars().all()
    return list(reversed(rows))


def _equity_pc(session: Session, n: int = 260) -> list[tuple[date, float]]:
    """Cboe equity put/call ratio by session, oldest first (cboe_putcall job)."""
    rows = session.execute(select(FlowSnapshot.ts, FlowSnapshot.put_call_ratio)
                           .where(FlowSnapshot.symbol == "CBOE_EQUITY", FlowSnapshot.source == "cboe_pc")
                           .order_by(FlowSnapshot.ts.desc()).limit(n)).all()
    return [(t.date(), float(v)) for t, v in reversed(rows) if v is not None]


def pc_fear(pc: list[tuple[date, float]]) -> dict[str, Any]:
    """Crowd fear from the equity put/call ratio: 5-day average in the top 10% of its past year
    (or any day >= 0.80 in the last 10 sessions when the year is not banked yet)."""
    if not pc:
        return {"ok": None}
    vals = [v for _, v in pc]
    avg5 = sum(vals[-5:]) / len(vals[-5:])
    out: dict[str, Any] = {"ok": None, "avg5": avg5, "last": vals[-1], "last_day": pc[-1][0],
                           "max10": max(vals[-10:])}
    if len(vals) >= 120:
        avgs = [sum(vals[i - 4:i + 1]) / 5 for i in range(4, len(vals))]
        rank = sum(a < avg5 for a in avgs) / len(avgs)
        out.update(rank=rank, ok=rank >= 0.90)
    else:
        out["ok"] = out["max10"] >= 0.80
    return out


def _box(item: str, ok: bool | None, detail: str) -> dict[str, Any]:
    return {"item": item, "state": "no data" if ok is None else ("yes" if ok else "no"), "detail": detail}


def _up_share(b: BreadthSnapshot) -> float | None:
    """Up-volume share when banked (from 11/13 on), else the advancing-issues share."""
    if b.up_volume and b.down_volume is not None and (b.up_volume + b.down_volume):
        return b.up_volume / (b.up_volume + b.down_volume)
    if b.advancers is not None and b.decliners is not None and (b.advancers + b.decliners):
        return b.advancers / (b.advancers + b.decliners)
    return None


def tape_context(session: Session) -> dict[str, Any]:
    """Everything the tape pillar shows. Each part fails soft (logged, left out)."""
    ctx: dict[str, Any] = {}
    spx, spy = _bars(session, "SPX"), _bars(session, "SPY")
    vix = _vix(session)
    br = _breadth(session)
    c = [float(x.close) for x in spx]
    vc = [float(v.vix) for v in vix]
    boxes: list[dict[str, Any]] = []
    try:
        osc = [o for o in bmx.vix_osc(vc)[-5:] if o is not None]
        peak = max(osc) if osc else None
        boxes.append(_box("VIX 1/10 oscillator in buy range", None if peak is None else peak >= 20,
                          f"peak {peak:+.0f}% vs 10-day avg in the last 5 sessions" if peak is not None else ""))
        if len(vc) >= 6:
            v = vix[-1]
            settle = vc[-1] <= 0.85 * max(vc[-6:]) and (v.vix9d or 0) <= (v.vix or 0) <= (v.vix3m or 99)
            boxes.append(_box("VIX settling / falling", settle,
                              f"VIX {vc[-1]:.1f} vs 5-day high {max(vc[-6:]):.1f}; 9D {v.vix9d or 0:.1f} / 3M {v.vix3m or 0:.1f}"))
        wk = bmx.elder(bmx.weekly([(x.date, float(x.close)) for x in spx]))
        boxes.append(_box("Weekly Elder at least blue", None if wk is None else wk != "red", f"weekly {wk}"))
        dy = bmx.elder(c)
        boxes.append(_box("Daily Elder not red", None if dy is None else dy != "red", f"daily {dy}"))
        h = bmx.macd(c)[2] if len(c) >= 40 else []
        boxes.append(_box("Daily MACD histogram rising", (h[-1] > h[-2]) if h else None,
                          f"{h[-2]:+.1f} -> {h[-1]:+.1f}" if h else ""))
        xr = _xbreadth(session)[-10:]
        spx_by = {x.date: float(x.close) for x in spx}
        sp = xb.spike_reads([b.ts for b in xr], [b.new_lows for b in xr], [b.n_constituents for b in xr], spx_by)
        ctx["spike"] = sp
        if not xr:
            boxes.append(_box("Spike signal bounce", None, "NYSE+Nasdaq breadth not banked yet (exchange_breadth job)"))
        elif sp.get("spike_day"):
            boxes.append(_box("Spike signal bounce", sp["bounce"],
                              f"spike {sp['spike_lows']} new lows on {sp['spike_day']:%m/%d}; now {sp['latest_lows']}"
                              + (" - bounced" if sp["bounce"] else " - no bounce yet")))
        else:
            boxes.append(_box("Spike signal bounce", False,
                              f"no new-low spike in 10 sessions (peak {sp.get('peak_lows')} of ~{xr[-1].n_constituents} stocks)"))
        if xr:
            lows = xr[-1].new_lows
            boxes.append(_box("New lows < 500", lows < 500,
                              f"NYSE+Nasdaq stocks: {lows} new 52-week lows on {xr[-1].ts:%m/%d}"
                              + (f" (peak {sp['peak_lows']} on {sp['peak_day']:%m/%d})" if sp.get("peak_day") else "")))
        else:
            boxes.append(_box("New lows < 500", None, "NYSE+Nasdaq breadth not banked yet"))
        p = bmx.ppo(c) if len(c) >= 30 else []
        boxes.append(_box("SPX 12/26 PPO turning up", (p[-1] > p[-2]) if p else None,
                          f"{p[-2]:+.2f} -> {p[-1]:+.2f}" if p else ""))
        src_br = xr if xr else br
        shares = [(b.ts, _up_share(b)) for b in src_br[-10:]]
        best = max((s for s in shares if s[1] is not None), key=lambda s: s[1], default=None)
        boxes.append(_box("80%+ up day (last 10 sessions)", None if best is None else best[1] >= 0.80,
                          (f"best {best[1]:.0%} up volume on {best[0]:%m/%d}"
                           + (" (NYSE+Nasdaq)" if xr else " (S&P 500)")) if best else ""))
        pcf = pc_fear(_equity_pc(session))
        ctx["put_call"] = pcf
        boxes.append(_box("Crowd buying puts (Cboe equity put/call)", pcf["ok"],
                          (f"5-day avg {pcf['avg5']:.2f}" + (f", higher than {pcf['rank']:.0%} of the past year"
                                                             if pcf.get("rank") is not None else "")
                           + f"; last {pcf['last']:.2f} on {pcf['last_day']:%m/%d}") if pcf.get("avg5") else
                          "put/call not banked yet (cboe_putcall job)"))
        ftd = bmx.follow_through(c[-40:], [float(x.volume) for x in spy[-40:]] if len(spy) >= 40 else [None] * 40)
        ctx["ftd"] = ftd
        boxes.append(_box("Rally attempt", ftd["state"] in ("rally attempt", "follow-through"),
                          f"day {ftd.get('attempt_day')}" if ftd.get("attempt_day") else ftd["state"]))
        fd = ftd.get("ftd_idx")
        boxes.append(_box("Follow-through day", fd is not None,
                          (f"{spx[-40:][fd].date:%m/%d}; gave back {ftd['ftd_gave_back']:.0%} since"
                           if fd is not None and ftd.get("ftd_gave_back") is not None else "")))
        since = spx[-10].date if len(spx) >= 10 else (spx[0].date if spx else date.min)
        tv = [d for d in session.execute(select(Document).where(Document.source == "cnbc_turmoil")
                                         .order_by(Document.ingested_at.desc()).limit(10)).scalars().all()
              if d.ingested_at and d.ingested_at.date() >= since]
        boxes.append(_box("CNBC 'Markets in Turmoil' (bonus)", bool(tv),
                          f"aired / reported {tv[0].ingested_at:%m/%d}" if tv else "not aired in the last 10 sessions"))
        if not xr:
            boxes.append(_box("Super spike buy signal", None, "NYSE+Nasdaq breadth not banked yet"))
        elif sp.get("super_day"):
            boxes.append(_box("Super spike buy signal", sp["super_bounce"],
                              f"super spike {sp['super_lows']} new lows on {sp['super_day']:%m/%d}"
                              + (" - bounced" if sp["super_bounce"] else " - no bounce yet")))
        else:
            boxes.append(_box("Super spike buy signal", False,
                              "no super spike (1,000+ or 20%+ of stocks at new lows) in 10 sessions"))
    except Exception:  # noqa: BLE001 - the brief must render without this pillar
        log.warning("brief_tape.checklist_failed", exc_info=True)
    ctx["checklist"] = boxes
    ctx["checked"] = sum(b["state"] == "yes" for b in boxes)
    ctx["checkable"] = sum(b["state"] != "no data" for b in boxes)
    try:
        if len(spx) >= 2 and br:
            last = spx[-1]
            ctx["washout"] = bmx.washout(
                spy_vol=[float(x.volume) for x in spy[-30:]], up_share=[_up_share(b) for b in br],
                spx_lows=[float(x.low) for x in spx[-15:]], vix_closes=vc[-15:],
                open_=float(last.open), low=float(last.low), close=float(last.close),
                prev_close=float(spx[-2].close), pct50=[b.pct_above_50 for b in br])
            pcv = (ctx.get("put_call") or {}).get("max10")
            if pcv is not None:
                w = ctx["washout"]
                w["items"]["retail capitulation"] = 1.0 if pcv >= 1.0 else (0.5 if pcv >= 0.80 else 0.0)
                w["score"] = sum(v for v in w["items"].values() if v is not None)
    except Exception:  # noqa: BLE001
        log.warning("brief_tape.washout_failed", exc_info=True)
    try:
        # all banked history, not the 400-row window the checklist uses (more +30% VIX days to score)
        by_d = {x.date: float(x.close) for x in _bars(session, "SPX", 9000)}
        pairs = [(v.date, float(v.vix), by_d[v.date]) for v in _vix(session, 9000) if v.date in by_d]
        if pairs:
            ctx["shock"] = bmx.shock_base_rate([p[0] for p in pairs], [p[1] for p in pairs], [p[2] for p in pairs])
    except Exception:  # noqa: BLE001
        log.warning("brief_tape.shock_failed", exc_info=True)
    try:
        ctx["board"] = price_board(session)
    except Exception:  # noqa: BLE001
        log.warning("brief_tape.board_failed", exc_info=True)
    if br:
        b = br[-1]
        ctx["stockbee"] = {k: getattr(b, k) for k in ("up4", "down4", "up25q", "down25q", "pct_above_40",
                                                      "setups_base", "setups_pullback", "pct_above_50",
                                                      "new_highs", "new_lows")}
        ctx["stockbee"]["up_share"] = _up_share(b)
        ctx["stockbee"]["as_of"] = b.ts.isoformat()
    ctx["posture"] = posture(ctx)
    return ctx


def posture(ctx: dict[str, Any]) -> dict[str, Any]:
    """#41 one line: press / selective / stand aside, with the reasons that set it."""
    pts, why = 0, []
    board = {r["symbol"]: r for r in ctx.get("board") or []}
    s = board.get("SPX") or board.get("SPY")
    if s:
        if s.get("above_21") and s.get("above_50"):
            pts += 1; why.append("SPX above its 21 and 50-day")
        elif s.get("above_21") is False and s.get("above_50") is False:
            pts -= 1; why.append("SPX below its 21 and 50-day")
    sb = ctx.get("stockbee") or {}
    if sb.get("up4") is not None and sb.get("down4") is not None:
        if sb["up4"] > 2 * max(sb["down4"], 1):
            pts += 1; why.append(f"{sb['up4']} names up 4%+ vs {sb['down4']} down")
        elif sb["down4"] > 2 * max(sb["up4"], 1):
            pts -= 1; why.append(f"{sb['down4']} names down 4%+ vs {sb['up4']} up")
    ftd = ctx.get("ftd") or {}
    if ftd.get("state") == "follow-through" and (ftd.get("ftd_gave_back") or 0) < 1:
        pts += 1; why.append("follow-through day holding")
    if sb.get("pct_above_50") is not None and sb["pct_above_50"] < 30:
        pts -= 1; why.append(f"only {sb['pct_above_50']}% above their 50-day")
    word = "press" if pts >= 2 else ("stand aside" if pts <= -1 else "selective")
    return {"word": word, "score": pts, "why": why}


def full_book_regime(session: Session, symbol: str = "SPX") -> dict[str, Any] | None:
    """Tao T1: regime from the FULL EOD book (all expiries), not the front-3 snapshot."""
    try:
        from trading_intel.mcp.profile_tool import get_profile

        p = get_profile(session, symbol)
        g = ((p.get("profiles") or {}).get("gamma") or {})
        ref = (p.get("profiles") or {}).get("spot_ref") or []
        vals = g.get("all") or []
        if not p.get("found") or not vals or not ref:
            return None
        spot = p["spot"]
        i = min(range(len(ref)), key=lambda k: abs(ref[k] - spot))
        net = vals[i]
        return {"as_of": p.get("as_of"), "spot": spot, "net_gamma": net, "flip": g.get("flip"),
                "label": "long gamma" if net > 0 else "short gamma"}
    except Exception:  # noqa: BLE001
        log.warning("brief_tape.full_book_failed", exc_info=True)
        return None
