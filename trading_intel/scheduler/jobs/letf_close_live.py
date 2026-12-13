"""Leveraged-ETF close flow, live (2026-11-19) - NAS DSM Mon-Fri 11:58 ET: ``run_job.sh letf_close_live``.

[stated] 2026-11-19 18:52 "no testing, need to start doing something ... even its 5-10 min delay its still
imp and very close approximation". The job sleeps until 60 min before the session close (16:00, or 13:00 on
a half day), then every 2 minutes until 6 min after the close:

1. shares outstanding per fund: today's ``letf_shares_snapshots`` row, else one CVForge FMP call per fund
   (``shares-float``) written to that table first (first pass of the day only).
2. 1-minute bars for every registered leveraged + inverse fund and each group's underlying (indexes as SPX /
   NDX / RUT / DJI, the rest as their own ticker - etf_flows/close_flow.UNDERLYINGS) from FMP via CVForge ->
   ``bars_1m`` (source ``fmp``). 2026-11-25 (monday1 #21): all of Nomura's groups (semis, tech, Mag7 + other
   single stocks, Russell, Dow, financials, bitcoin, gold, silver, VIX ETPs) + a ``VOLCTL`` row (vol-control
   same-day re-size, model) + the net end-of-day imbalance (computed, not stored).
3. reads them back FROM THE DB and computes the forced rebalance (``etf_flows/close_flow.py``) ->
   ``letf_close_flow`` (one row per index per pass).
4. the page ``scripts/cvxmap/data/close_flow.html`` -> http://192.168.1.211:8899/close_flow.html
   (+ ``close_flow.json``) and ONE Telegram line at the first pass from 15 min before the close.

One database rule ([stated] 2026-11-18): vendor -> DB -> calc; the calc and the page read only the DB.
Manual: ``python -m trading_intel.scheduler.jobs.letf_close_live --once`` (one pass now, no wait).
2026-12-07 fund-size check (``etf_flows/share_check.py``): a fund whose share count makes it far bigger than its
own normal day of trading is not trusted (TSLL came in ~12x too big) -> FMP quote count, else the nearest banked
count that passes, else left out; the reason rides on the fund row (``size_check``), the page and the MCP tool.
``--redo FROM TO`` re-runs stored past passes from the DB with the check.
Descriptor only (rule 4). No AI (rule 7).
"""

from __future__ import annotations

import argparse
import json
import sys
import time as _time
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trading_intel.equity.store import upsert
from trading_intel.etf_flows import close_flow as cf
from trading_intel.etf_flows import close_flow_page as page
from trading_intel.etf_flows import share_check as sc
from trading_intel.flow import bank
from trading_intel.memory.models import LetfSharesSnapshot, QuoteDaily
from trading_intel.memory.models_close_flow import LetfCloseFlow
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
COCKPIT_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
PAGE = "close_flow.html"
JSON_OUT = "close_flow.json"
INTERVAL_S = 120
LEAD = timedelta(minutes=60)
TAIL = timedelta(minutes=6)
TG_FROM = timedelta(minutes=15)  # Telegram once, at the first pass from close - 15 min


# ── 1. shares ────────────────────────────────────────────────────────────
def latest_shares(session: Session, symbols: Sequence[str], day: date) -> dict[str, tuple[date, float]]:
    q = select(LetfSharesSnapshot.symbol, LetfSharesSnapshot.ts, LetfSharesSnapshot.shares_outstanding).where(
        LetfSharesSnapshot.symbol.in_(list(symbols)), LetfSharesSnapshot.ts <= day
    )
    out: dict[str, tuple[date, float]] = {}
    for sym, ts, sh in session.execute(q).all():
        if sh and (sym not in out or ts > out[sym][0]):
            out[sym] = (ts, float(sh))
    return out


def ensure_shares(session: Session, cvf, symbols: Sequence[str], day: date, settings) -> dict[str, float]:  # noqa: ANN001
    have = latest_shares(session, symbols, day)
    need = [s for s in symbols if have.get(s, (None,))[0] != day]
    if need and cvf is not None:
        from trading_intel.scheduler.jobs import letf_flows

        rows = letf_flows.build_rows(cvf, settings, as_of=day, symbols=need)
        if rows:
            letf_flows._ensure_tickers(session, {r["symbol"] for r in rows})
            letf_flows._upsert(session, rows)
            session.commit()
        have = latest_shares(session, symbols, day)
    return {s: v[1] for s, v in have.items()}


# ── 2. bars ──────────────────────────────────────────────────────────────
def pull_bars(session: Session, cvf, fmp_sym: str, our_sym: str, frm: date, to: date) -> int:  # noqa: ANN001
    raw = cvf.fmp("historical-chart/1min", {"symbol": fmp_sym, "from": frm.isoformat(), "to": to.isoformat()})
    rows = [r for r in bank.parse_fmp_1m(our_sym, raw) if frm <= r["ts"].date() <= to]
    return bank.save_bars_1m(session, rows) if rows else 0


def bar_at(session: Session, sym: str, day: date, before: time) -> tuple[float, datetime] | None:
    """Last 1-minute bar of ``day`` that starts before ``before`` -> (close, ts)."""
    lo = datetime.combine(day, time(0, 0))
    hi = datetime.combine(day, before)
    from trading_intel.market.prices import minute_bars   # 2026-12-13: house source order

    bb = minute_bars(session, sym, lo, hi)
    return (float(bb[-1]["close"]), bb[-1]["ts"]) if bb else None


def has_day(session: Session, sym: str, day: date) -> bool:
    return bar_at(session, sym, day, time(23, 59)) is not None


def official_close(session: Session, sym: str, day: date) -> float | None:
    r = session.execute(
        select(QuoteDaily.close).where(QuoteDaily.symbol == sym, QuoteDaily.date == day)
    ).first()
    return float(r[0]) if r and r[0] else None


# ── 2b. fund-size check (2026-12-07: TSLL banked at ~12x its real size) ──────────────────────────────
def normal_dollar_volume(session: Session, symbols: Sequence[str], day: date) -> dict[str, float | None]:
    """Median daily $ volume per fund over the full sessions of the last 21 calendar days before ``day``."""
    from trading_intel.market.prices import minute_bars   # 2026-12-13: one bar per minute (no double counting)

    agg: dict[tuple, list[float]] = {}
    for b in minute_bars(session, list(symbols), datetime.combine(day - timedelta(days=21), time(0)),
                         datetime.combine(day, time(0))):
        if b["volume"] is None or b["close"] is None:
            continue
        a = agg.setdefault((b["symbol"], b["ts"].date()), [0.0, 0])
        a[0] += float(b["close"]) * float(b["volume"])
        a[1] += 1
    per: dict[str, list[tuple[float, int]]] = {}
    for (sym, _), (usd, n) in sorted(agg.items()):
        per.setdefault(sym, []).append((usd, int(n)))
    return {s: sc.normal_dollar_volume(per.get(s, [])) for s in symbols}


_QUOTE_TRIED: set[tuple[str, date]] = set()  # one quote look-up per fund per day (passes run every 2 min)


def quote_shares(cvf, sym: str, day: date | None = None) -> float | None:  # noqa: ANN001
    """Second vendor field: FMP ``quote`` sharesOutstanding (via CVForge)."""
    if day is not None:
        if (sym, day) in _QUOTE_TRIED:
            return None
        _QUOTE_TRIED.add((sym, day))
    try:
        data = cvf.fmp("quote", {"symbol": sym})
    except Exception:  # noqa: BLE001 - a failed look-up just means no second opinion
        return None
    row = data[0] if isinstance(data, list) and data else None
    try:
        v = float((row or {}).get("sharesOutstanding") or 0)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def checked_shares(session: Session, cvf, metas, shares: dict[str, float], day: date,  # noqa: ANN001
                   prev_close: dict[str, float | None]) -> tuple[dict[str, float], dict[str, str]]:
    """Drop / replace share counts that make a fund far bigger than its own trading. Returns (shares, notes).

    Order: today's count passes -> keep. Fails -> FMP quote count (if it passes, banked as today's row,
    source ``cvforge_quote``) -> nearest banked count within 30 days that passes -> left out (missing)."""
    dvol = normal_dollar_volume(session, [m.symbol for m in metas], day)
    out = dict(shares)
    notes: dict[str, str] = {}
    for m in metas:
        sym, px = m.symbol, prev_close.get(m.symbol)
        ok, days = sc.check(out.get(sym), px, dvol.get(sym), m.verify)
        if ok:
            continue
        bad = sc.why(sym, float(out[sym]), float(px), float(days), m.verify)
        log.warning("letf_close_live.size_check_failed", symbol=sym, days=round(days or 0), day=str(day))
        alt = quote_shares(cvf, sym, day) if cvf is not None else None
        if alt and sc.check(alt, px, dvol.get(sym), m.verify)[0]:
            upsert(session, LetfSharesSnapshot, [{"symbol": sym, "ts": day, "shares_outstanding": int(alt),
                                                  "source": "cvforge_quote"}], ["symbol", "ts"])
            out[sym] = alt
            notes[sym] = bad + "; used the quote feed count instead"
            continue
        near = session.execute(
            select(LetfSharesSnapshot.ts, LetfSharesSnapshot.shares_outstanding).where(
                LetfSharesSnapshot.symbol == sym,
                LetfSharesSnapshot.ts >= day - timedelta(days=30), LetfSharesSnapshot.ts <= day + timedelta(days=30),
                LetfSharesSnapshot.ts != day)
        ).all()
        good = [(abs((ts - day).days), ts, float(n)) for ts, n in near
                if n and sc.check(float(n), px, dvol.get(sym), m.verify)[0]]
        if good:
            _, ts, n = min(good)
            out[sym] = n
            notes[sym] = bad + f"; used the count banked on {ts:%m/%d}"
        else:
            out.pop(sym, None)
            notes[sym] = bad + "; fund left out"
    return out, notes


# ── 3. one pass ──────────────────────────────────────────────────────────
def one_pass(session: Session, cvf, now: datetime, settings=None, *, pull: bool = True) -> dict:  # noqa: ANN001
    """One estimate at ``now``. ``pull=False`` (re-run of a past day): no bar pulls, the DB only - ``cvf`` is
    then used for nothing but the fund-size check's second share count."""
    day = now.date()
    prev = cf.prev_session(day, is_trading_session)
    close_t = cf.session_close(day)
    upto = min(now.time(), close_t)  # never read a bar from after the close
    groups = {g: cf.funds_for(g) for g in cf.GROUPS}
    fund_syms = [m.symbol for ms in groups.values() for m in ms]
    errors: list[str] = []

    shares = ensure_shares(session, cvf if pull else None, fund_syms, day, settings)

    unds = sorted({m.underlying for ms in groups.values() for m in ms} & set(cf.UNDERLYINGS))
    pulls = [(m.symbol, m.symbol) for m in (x for ms in groups.values() for x in ms)]
    pulls += [(cf.UNDERLYINGS[u][1], cf.UNDERLYINGS[u][0]) for u in unds]
    if cvf is not None and pull:
        for fmp_sym, sym in pulls:
            frm = day if has_day(session, sym, prev) else prev
            try:
                pull_bars(session, cvf, fmp_sym, sym, frm, day)
            except Exception as exc:  # noqa: BLE001 - one symbol never stops the pass
                errors.append(f"{sym}: {str(exc)[:80]}")
        session.commit()

    # everything below reads the DB only
    prev_close_t = cf.session_close(prev)

    def und_px(u: str) -> tuple[float | None, float | None, datetime | None]:
        sym = cf.UNDERLYINGS.get(u, (u, u))[0]
        ip = official_close(session, sym, prev) or (bar_at(session, sym, prev, prev_close_t) or (None,))[0]
        il = bar_at(session, sym, day, upto)
        return ip, (il[0] if il else None), (il[1] if il else None)

    # 2026-12-07: fund-size check before any $ is computed (TSLL came in ~12x too big on 12/04 + 12/07)
    all_metas = [m for ms in groups.values() for m in ms]
    pcs = {m.symbol: (bar_at(session, m.symbol, prev, prev_close_t) or (None,))[0] for m in all_metas}
    shares, size_notes = checked_shares(session, cvf, all_metas, shares, day, pcs)

    und = {u: und_px(u) for u in unds}
    und_ret = {u: (v[1] / v[0] - 1.0) if v[0] and v[1] else None for u, v in und.items()}
    out_groups = []
    for g, metas in groups.items():
        funds = []
        for m in metas:
            p = bar_at(session, m.symbol, prev, prev_close_t)
            last = bar_at(session, m.symbol, day, upto)
            funds.append(cf.FundIn(m.symbol, m.leverage, shares.get(m.symbol),
                                   p[0] if p else None, last[0] if last else None, last[1] if last else None,
                                   und_ret.get(m.underlying)))
        gu = cf.GROUPS[g]["unds"]
        ip, il, its = und.get(gu[0], (None, None, None)) if len(gu) == 1 else (None, None, None)
        res = cf.group_flow(g, funds, ip, il, now)
        res["index_ts"] = its.isoformat() if its else None
        for f in res["funds"]:
            if f["symbol"] in size_notes:
                f["size_check"] = size_notes[f["symbol"]]
        res["size_notes"] = [size_notes[m.symbol] for m in metas if m.symbol in size_notes]
        out_groups.append(res)

    # G3: the vol-control cohort's same-day re-size on SPX (target vol 10%, cap 1.5x, configured AUM)
    vc = None
    spx_now = und.get("SPX", (None, None, None))[1]
    if spx_now is not None:
        hist = [float(c) for (c,) in session.execute(
            select(QuoteDaily.close).where(QuoteDaily.symbol == "SPX", QuoteDaily.date <= prev)
            .order_by(QuoteDaily.date.desc()).limit(300)).all() if c][::-1]
        from trading_intel.flows.registry import cohort_for

        coh = cohort_for("vol_control")
        aum = float(getattr(settings, "VOL_CONTROL_AUM", None) or coh.aum_usd)
        vc = cf.vol_control_today(hist, spx_now, target_vol=coh.target_vol, w_max=coh.w_max, aum_usd=aum)

    rows = [
        {
            "grp": r["group"], "ts": now.replace(microsecond=0), "date": day,
            "index_prev": r["index_prev"], "index_last": r["index_last"], "index_ret": r["index_ret"],
            "rebalance_usd": r["rebalance_usd"], "futures": r["futures"], "per_1pct_usd": r["per_1pct_usd"],
            "aum_usd": r["aum_usd"], "direction": r["direction"], "strength": r["strength"],
            "n_funds": r["n_funds"], "n_index_fallback": r["n_index_fallback"], "n_missing": r["n_missing"],
            "funds": r["funds"], "source": "fmp_cvforge", "ingested_at": eastern_now(),
        }
        for r in out_groups
    ]
    if vc is not None:
        usd = vc["rebalance_usd"]
        rows.append({
            "grp": "VOLCTL", "ts": now.replace(microsecond=0), "date": day,
            "index_prev": vc["index_prev"], "index_last": vc["index_last"], "index_ret": vc["index_ret"],
            "rebalance_usd": usd, "futures": usd / (50.0 * vc["index_last"]), "per_1pct_usd": None,
            "aum_usd": vc["aum_usd"], "direction": "FLAT" if abs(usd) < cf.FLAT_USD else ("BUY" if usd > 0 else "SELL"),
            "strength": cf.strength(usd), "n_funds": None, "n_index_fallback": None, "n_missing": None,
            "funds": [{k: vc[k] for k in ("rv_prev", "rv_now", "w_prev", "w_now", "target_vol")}],
            "source": "model", "ingested_at": eastern_now(),
        })
    upsert(session, LetfCloseFlow, rows, ["grp", "ts"])
    net = cf.net_imbalance(out_groups, vc["rebalance_usd"] if vc else None)
    return {"day": day, "ts": now, "close": close_t, "groups": out_groups, "errors": errors,
            "vol_control": vc, "net": net, "size_notes": [v for _, v in sorted(size_notes.items())]}


def redo_day(session: Session, cvf, day: date, settings=None, folder: Path = COCKPIT_DATA) -> int:  # noqa: ANN001
    """Re-run every stored pass of a past day from the DB (2026-12-07 fund-size fix). Each pass replaces its
    own rows (same ts). Writes the page / json only when ``day`` is the newest day in the table."""
    stamps = [t for (t,) in session.execute(
        select(LetfCloseFlow.ts).where(LetfCloseFlow.date == day).distinct().order_by(LetfCloseFlow.ts)).all()]
    res = None
    for ts in stamps:
        res = one_pass(session, cvf, ts, settings, pull=False)
    newest = session.execute(select(func.max(LetfCloseFlow.date))).scalar()
    if res is not None and newest == day:
        write_outputs(session, res, folder)
    if res is not None:
        log.info("letf_close_live.redo", day=str(day), passes=len(stamps), notes=res["size_notes"],
                 net_usd_m=round(res["net"]["net_usd"] / 1e6) if res.get("net") else None)
    return len(stamps)


def history(session: Session, day: date) -> dict[str, list[tuple[datetime, float]]]:
    q = select(LetfCloseFlow.grp, LetfCloseFlow.ts, LetfCloseFlow.rebalance_usd).where(
        LetfCloseFlow.date == day).order_by(LetfCloseFlow.ts)
    out: dict[str, list] = {}
    for g, ts, usd in session.execute(q).all():
        if usd is not None:
            out.setdefault(g, []).append((ts, float(usd)))
    return out


def write_outputs(session: Session, res: dict, folder: Path = COCKPIT_DATA) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    html = page.render(res, history(session, res["day"]))
    (folder / PAGE).write_text(html, encoding="utf-8", newline="\n")
    slim = {
        "day": res["day"].isoformat(), "ts": res["ts"].isoformat(timespec="seconds"),
        "errors": res["errors"],
        "groups": [{k: v for k, v in g.items() if k != "funds"} for g in res["groups"]],
        # 2026-12-02: the cockpit Skew tab "Left to the close" tile reads the net (all equity LETF groups + vol control)
        "net": res.get("net"), "close": res["close"].strftime("%H:%M") if res.get("close") else None,
    }
    (folder / JSON_OUT).write_text(json.dumps(slim, default=str), encoding="utf-8", newline="\n")
    return folder / PAGE


def maybe_telegram(res: dict, settings, folder: Path = COCKPIT_DATA) -> bool:  # noqa: ANN001
    close_dt = datetime.combine(res["day"], res["close"])
    if res["ts"] < close_dt - TG_FROM or res["ts"] > close_dt + TAIL:
        return False
    mark = folder / f"close_flow_tg_{res['day']:%Y%m%d}.done"
    if mark.exists():
        return False
    from trading_intel.clients.telegram import TelegramClient

    net = res.get("net") or {}
    tail = ""
    if net:
        tail = (f"\nAll LETF groups {cf.fmt_usd(net['letf_usd'])} + vol control "
                f"{cf.fmt_usd(net.get('vol_control_usd'))} = net {net['direction']} {cf.fmt_usd(abs(net['net_usd']))}")
    text = cf.telegram_line(res["groups"], res["ts"]) + tail + "\nhttp://192.168.1.211:8899/close_flow.html"
    ok = TelegramClient(settings).send_message(text)
    if ok:
        mark.write_text(res["ts"].isoformat(), encoding="utf-8")
    return ok


def run(session: Session, cvf, settings, *, once: bool = False, now_fn=eastern_now, sleep=_time.sleep) -> int:  # noqa: ANN001
    now = now_fn()
    day = now.date()
    if not is_trading_session(day):
        log.info("letf_close_live.skip", reason="not a session", day=str(day))
        return 0
    close_dt = datetime.combine(day, cf.session_close(day))
    start, end = close_dt - LEAD, close_dt + TAIL
    if not once and now < start:
        log.info("letf_close_live.wait", until=start.isoformat())
        sleep((start - now).total_seconds())
    ok = fails = 0
    while True:
        now = now_fn()
        try:
            res = one_pass(session, cvf, now, settings)
            write_outputs(session, res)
            maybe_telegram(res, settings)
            ok += 1
            g = {r["group"]: (round(r["rebalance_usd"] / 1e6), r["direction"]) for r in res["groups"]}
            log.info("letf_close_live.pass", at=now.strftime("%H:%M"), usd_m=g, errors=res["errors"][:5])
        except Exception as exc:  # noqa: BLE001 - keep looping until the close
            session.rollback()
            fails += 1
            log.warning("letf_close_live.pass_failed", error=str(exc)[:200])
        if once or now_fn() >= end:
            break
        sleep(INTERVAL_S)
    try:
        from trading_intel.scheduler.track import report

        report(rows_attempted=ok + fails, rows_written=ok)
    except Exception:  # noqa: BLE001, S110 - bookkeeping only
        pass
    if ok == 0:
        raise RuntimeError(f"letf_close_live: every pass failed ({fails})")
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--once", action="store_true", help="one pass now, no waiting")
    ap.add_argument("--redo", nargs=2, metavar=("FROM", "TO"),
                    help="re-run the stored passes of past sessions FROM..TO (YYYY-MM-DD), DB only")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    cvf = CVForgeClient(settings)
    with make_session_factory(settings)() as session:
        if a.redo:
            d, end = date.fromisoformat(a.redo[0]), date.fromisoformat(a.redo[1])
            while d <= end:
                if is_trading_session(d):
                    redo_day(session, cvf, d, settings)
                d += timedelta(days=1)
            return 0
        run(session, cvf, settings, once=a.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
