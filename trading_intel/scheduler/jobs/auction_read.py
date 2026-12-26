"""auction_read - created 2026-12-05. Morning "Auction and options read for S&P and Nasdaq" + the evening grade.

Morning (DSM "TI auction read", Mon-Fri 08:10 ET):
  1. banks the last 5 days of 15-minute ES / NQ / SPX / NDX bars (futures_bars.bank -> bars_15m)
  2. per market: cash-session auction rows, this / last / three-week composites, overnight, gaps, one-time-frame,
     the chain bank's closing book for SPX / NDX (levels.read + IV by expiry), level ladder, the line, four
     scenarios, weighed evidence, the read in plain words
  3. shared: vol complex (Cboe + MOVE), world tape (FMP), calendar (ConvexValue + events.json)
  3b. (2026-12-11) "Where the value went": the last cash session against the 30 before it (auction/structure.py) -
     window volume nodes, thinnest price, zone filled, POC move rank, value width, rally / decline given back, half-hour
     facilitation, TTWD tells, what it sets up, and what SPX options did with it (oi_chain_eod 08:35 + close snapshots)
  4. writes scripts/cvxmap/data/auction.html (:8899/auction.html), auction_read.json (latest) and
     auction_reads/<YYYYMMDD>.json (kept for the grade), then sends the page to Telegram (unless muted)
Evening (--grade, chained on "TI focus card" 16:30): banks today's bars, scores which scenario played out per market
-> scripts/cvxmap/data/auction_grades.json (the next morning's page shows the running tally).

    python -m trading_intel.scheduler.jobs.auction_read                    # build now (+ Telegram)
    python -m trading_intel.scheduler.jobs.auction_read --no-telegram
    python -m trading_intel.scheduler.jobs.auction_read --grade [--date 2026-12-07]
    python -m trading_intel.scheduler.jobs.auction_read --asof 2026-12-04T08:03   # replay a past morning (then --grade --date)
Descriptors, not signals (rule 4). No AI (rule 7).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog

from trading_intel.auction import context as cx
from trading_intel.auction import grade as gr
from trading_intel.auction import levels as lvl
from trading_intel.auction import page as pg
from trading_intel.auction import profile as pf
from trading_intel.auction import read as rd
from trading_intel.auction import structure as stc
from trading_intel.market import turn_checks as tc
from trading_intel.market.value_shift import value_shift
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "scripts" / "cvxmap" / "data"
HIST_DIR = DATA / "auction_reads"
GRADES = DATA / "auction_grades.json"
DAYS_BACK = 30
STRUCT_DAYS = 62       # calendar days of bars for the 30-session window behind "Where the value went"


def _day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def basis_of(fut: list[dict], cash: list[dict], day: str) -> float | None:
    """Futures minus cash at the last cash-session bar both have on ``day`` (the 15:45 bar on a normal day)."""
    c = {b["ts"]: b["close"] for b in cash if b["ts"].date().isoformat() == day and b.get("close")}
    both = [(b["ts"], b["close"] - c[b["ts"]]) for b in fut if b["ts"] in c and time(9, 30) <= b["ts"].time() < time(16)]
    return round(both[-1][1], 2) if both else None


def spot_at(cash: list[dict], ts: datetime | None) -> float | None:
    """Cash index close of the last 15-minute bar that STARTS before ``ts`` (the 15:45 bar for a 16:05 book)."""
    if ts is None:
        return None
    b = [x for x in cash if x["ts"] < ts and x.get("close")]
    return float(b[-1]["close"]) if b else None


def _big_day(session: Any, today: date) -> dict | None:  # noqa: ANN401
    """The S&P's +3% day under its 200-day and whether the next 3 closes hold it (market/turn_checks.py); None when quiet."""
    from trading_intel.scheduler.jobs.turn_watch import spx_bars

    try:
        return tc.big_day_now(tc.Data(spx_bars(session, today)))
    except Exception as exc:  # noqa: BLE001 - the read still builds
        if session is not None:
            session.rollback()
        log.warning("auction_read.big_day_failed", error=str(exc)[:120])
        return None


def keep_shift(settings: Any, data: dict) -> None:  # noqa: ANN401
    """The value shift shown this morning, kept with its session in signals TURN_WATCH (one row per session)."""
    from trading_intel.memory.db import make_session_factory
    from trading_intel.strategies import turn_watch as tw

    got = {k: m["value_shift"] for k, m in data["markets"].items() if m.get("value_shift")}
    try:
        with make_session_factory(settings)() as s:
            tw.keep_shift(s, got)
    except Exception as exc:  # noqa: BLE001 - the page is already written
        log.warning("auction_read.keep_shift_failed", error=str(exc)[:120])


def _vol_avg(rows: list[dict], start: date, end: date) -> dict:
    v = [r["volume"] for r in rows if start <= date.fromisoformat(r["day"]) < end]
    return {"avg": sum(v) / len(v) if v else None, "n": len(v)}


def market(session: Any, sym: str, now: datetime, gaps: list[str]) -> dict:  # noqa: ANN401
    """Everything for one market except the scenarios (they need the other market's pivot and line)."""
    spec = pf.SPECS[sym]
    bars, rolls = cx.load_futures(session, sym, now - timedelta(days=DAYS_BACK), now)   # 12/21: one contract scale
    cash_bars = cx.load_bars(session, spec.cash, now - timedelta(days=DAYS_BACK))
    if not bars:
        gaps.append(f"{sym} bars")
        return {"spec": spec, "found": False}
    today = now.date()
    rows = [r for r in pf.daily_rows(bars, spec) if date.fromisoformat(r["day"]) < today or now.time() >= time(16)]
    for r in rows:
        r["day_label"] = _day_label(r["day"])
    comps = {k: pf.composite(v, spec) for k, v in pf.windows(bars, today).items() if v}
    on = pf.overnight_now(bars, rows, now)
    last = on["last"] if on else (rows[-1]["close"] if rows else None)
    basis = basis_of(bars, cash_bars, rows[-1]["day"]) if rows else None
    if basis is None:
        gaps.append(f"{sym}-{spec.cash} basis (no common cash bar)")
    ts, spot, chain = lvl.load_chain(session, spec.cash, now)
    if ts is not None and ts.tzinfo is not None:      # greeks_chain.ts holds ET wall time labelled +00
        ts = ts.replace(tzinfo=None)
    if chain and not spot:                              # chain-bank rows can carry no spot: use the cash index close
        spot = spot_at(cash_bars, ts)
    levels: dict = {}
    term: list = []
    if chain and spot:
        levels = lvl.read(chain, spot, ts.date())
        term = lvl.term(chain, spot, ts.date())
    else:
        gaps.append(f"{spec.cash} closing chain")
    # 2026-12-16 (one-read conflict 2): the term rows carry call - put, the 60-session history (iv_tenor) is put - call,
    # so 12/15 compared -3.53 with +5..+9 and printed "0th percentile". House sign = put - call (high = puts dear).
    rr_now = next((-x["rr25"] for x in sorted(term, key=lambda x: abs(x["dte"] - 30)) if x.get("rr25") is not None), None)
    hist = cx.rr_history(session, spec.cash)
    rr = {"now": rr_now, "pct": round(100 * sum(h <= rr_now for h in hist) / len(hist)) if hist and rr_now is not None
          else None}
    ws = pf.week_start(today)
    m = {"spec": spec, "found": True, "rows": rows, "comps": comps, "on": on, "last": last, "basis": basis or 0.0,
         "gaps": pf.unfilled_gaps(rows, bars), "unfinished": pf.unfinished(rows[-10:], bars), "naked": pf.naked_pocs(rows[-10:], bars), "otf": pf.otf(rows),
         "levels": levels, "term": term, "rr": rr, "bars": bars, "rolls": rolls,
         "vol_week": _vol_avg(rows, ws, today + timedelta(days=1)),
         "vol_last_week": _vol_avg(rows, ws - timedelta(days=7), ws),
         "share_above": pf.share_above(comps["this_week"], last) if comps.get("this_week") and last else None,
         "since": _day_label(rows[max(0, len(rows) - 10)]["day"]) if rows else ""}
    m["value_shift"] = value_shift(rows)       # 2026-12-24: how far value moved each day, and the big-day hold
    m["big_day"] = _big_day(session, today) if sym == "ES" else None
    m["ladder"] = rd.ladder(m)
    m["scenarios"] = rd.scenarios(m, m["ladder"])
    sb, _ = cx.load_futures(session, sym, now - timedelta(days=STRUCT_DAYS), now)
    m["struct_bars"] = sb
    m["struct_rows"] = [r for r in pf.daily_rows(sb, spec) if date.fromisoformat(r["day"]) < today or now.time() >= time(16)]
    return m


def load_snaps(session: Any, day: date) -> dict:  # noqa: ANN401
    """SPX oi_chain_eod snapshots (08:35 'convex_am' and after-close 'convex_eod') for the next two monthly expiries,
    the last ~3 weeks: {(session date, "am" | "eod"): [{expiry, strike, cp, iv, delta}]}."""
    from sqlalchemy import bindparam, text

    exps = stc.monthly_expiries(day)
    q = text("SELECT ts, source, expiry, strike, cp, iv, delta FROM oi_chain_eod WHERE symbol = 'SPX' "
             "AND source IN ('convex_am', 'convex_eod') AND ts >= :since AND ts < :until AND expiry IN :exps "
             "AND iv > 0").bindparams(bindparam("exps", expanding=True))
    out: dict = {}
    for ts, src, e, k, cp, iv, dl in session.execute(q, {"since": day - timedelta(days=21),
                                                          "until": day + timedelta(days=1), "exps": exps}).all():
        d = ts.date() if hasattr(ts, "date") else date.fromisoformat(str(ts)[:10])
        e = e if isinstance(e, date) else date.fromisoformat(str(e)[:10])
        out.setdefault((d, "am" if src == "convex_am" else "eod"), []).append(
            {"expiry": e, "strike": float(k), "cp": cp, "iv": float(iv), "delta": float(dl) if dl is not None else None})
    return out


def structure(session: Any, m: dict, shared: dict, vix_hist: dict | None) -> dict | None:  # noqa: ANN401
    """'Where the value went' for one market; never sinks the page."""
    rows = m.get("struct_rows") or []
    if not m.get("found") or len(rows) < 6:
        return None
    snaps = None
    if m["spec"].cash == "SPX":
        try:
            snaps = load_snaps(session, date.fromisoformat(rows[-1]["day"]))
        except Exception as exc:  # noqa: BLE001 - the auction part still builds without the options tiles
            log.warning("auction_read.snaps_failed", error=str(exc)[:160])
    try:
        return stc.build(m["struct_bars"], rows, m["spec"], last=m.get("last"), basis=m.get("basis"), snaps=snaps,
                         vol=shared.get("vol"), vix_hist=vix_hist)
    except Exception as exc:  # noqa: BLE001 - the rest of the page still builds
        log.warning("auction_read.structure_failed", market=m["spec"].symbol, error=str(exc)[:160])
        return None


def finish(m: dict, other: dict, shared: dict) -> None:
    """Scenarios with the other market's tells, evidence, headline, lean, the read paragraphs, the chart."""
    if not m.get("found"):
        return
    osc = other.get("scenarios") or {}
    if osc.get("found"):
        m["other"] = {"symbol": other["spec"].symbol, "pivot": osc.get("pivot"), "line": (osc.get("line") or {}).get("lo")}
    m["event_today"] = shared.get("event_today")
    m["scenarios"] = rd.scenarios(m, m["ladder"])
    m["cross_ev"] = cx.cross_evidence(shared.get("world") or {})
    m["vol"] = shared.get("vol") or {}
    m["evidence"] = rd.evidence(m, m["scenarios"])
    m["headline"] = rd.headline(m, m["scenarios"], m["evidence"])
    m["lean"] = rd.lean(m["evidence"])
    m["paras"] = rd.paras(m, m["scenarios"])
    win = pf.windows(m["bars"], date.fromisoformat(m["rows"][-1]["day"]) + timedelta(days=1)) if m["rows"] else {}
    m["chart_html"] = pg.ch.auction_chart(win.get("3_weeks") or m["bars"], m["rows"][-10:], m["comps"].get("3_weeks"),
                                         m["ladder"], m["spec"].row)


def event_today(cal: list[dict], today: date) -> str | None:
    hits = [c for c in cal if c["when"][:10] == today.isoformat() and c.get("impact") == "High"]
    if not hits:
        return None
    c = hits[0]
    t = c["when"][11:16]
    return f"{c['event']}" + (f" at {t} ET" if t else "")


def slim(m: dict) -> dict:
    """JSON copy of one market (no bars, no chart, no per-row profile arrays)."""
    out = {k: v for k, v in m.items() if k not in ("bars", "chart_html", "vol", "struct_bars", "struct_rows")}
    out["spec"] = asdict(m["spec"])
    out["comps"] = {k: {kk: vv for kk, vv in v.items() if kk != "vol"} for k, v in (m.get("comps") or {}).items() if v}
    if out.get("levels"):
        out["levels"] = {k: v for k, v in out["levels"].items() if k != "strikes"}
    return out


class _AsOfCboe:
    """Cboe history cut to the days before a replay time (a replay must not see later closes)."""

    def __init__(self, cboe: Any, day: date) -> None:  # noqa: ANN401
        self._c, self._d = cboe, day

    def index_history(self, name: str) -> list:
        return [x for x in self._c.index_history(name) if x[0] < self._d]


def build(session: Any, cv: Any, cboe: Any, app: Any, now: datetime | None = None, bank: bool = True,  # noqa: ANN401
          replay: bool = False) -> dict:
    """``replay`` = rebuild the read as it would have looked at ``now`` in the past: bars, chain and Cboe closes are
    cut to that time; the live world tape, live VIX and the vendor calendar are left out (they only exist now)."""
    from trading_intel.scheduler.jobs import futures_bars

    now = now or eastern_now()
    gaps: list[str] = []
    if replay:
        cboe, cv_live, app = _AsOfCboe(cboe, now.date()), None, None
        gaps.append(f"replay as of {now:%Y-%m-%d %H:%M}: no live world tape, live VIX or vendor calendar")
    else:
        cv_live = cv
    if bank and cv is not None and not replay:
        try:
            futures_bars.bank(session, cv, days=5)
        except Exception as exc:  # noqa: BLE001 - the page still builds from what is banked
            log.warning("auction_read.bank_failed", error=str(exc)[:120])
            gaps.append("bar refresh (page uses what was already banked)")
    shared: dict = {"vol": cx.vol_complex(cboe, cv_live, gaps), "world": cx.world(cv_live, now, gaps) if cv_live else {},
                    "calendar": cx.calendar(app, now.date(), gaps)}
    shared["event_today"] = event_today(shared["calendar"], now.date())
    es, nq = market(session, "ES", now, gaps), market(session, "NQ", now, gaps)
    finish(es, nq, shared)
    finish(nq, es, shared)
    vix_hist = None
    try:
        vix_hist = dict(cboe.index_history("VIX")) if cboe else None
    except Exception as exc:  # noqa: BLE001
        log.warning("auction_read.vix_hist_failed", error=str(exc)[:100])
    for m in (es, nq):
        if m.get("found"):
            m["structure"] = structure(session, m, shared, vix_hist)
            if m["structure"] is None:
                gaps.append(f"{m['spec'].symbol} value structure")
    hist = _load(GRADES)
    data = {"built": now.isoformat(timespec="minutes"), "when": f"{now:%A} {now.day} {now:%B %Y}, {now:%H:%M} ET",
            "markets": {k: m for k, m in (("ES", es), ("NQ", nq)) if m.get("found")}, **shared, "gaps": gaps,
            "tally": {k: gr.tally([h for h in hist if h.get("market") == k]) for k in ("ES", "NQ")}}
    return data


def _load(path: Path) -> list:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    tmp.replace(path)


def save(data: dict, out_dir: Path = DATA, page_name: str = "auction.html", latest: bool = True) -> tuple[Path, Path]:
    page = {**data, "markets": {k: {**{kk: vv for kk, vv in m.items() if kk not in ("struct_bars", "struct_rows")},
                                    "spec": asdict(m["spec"])} for k, m in data["markets"].items()}}
    html_path = out_dir / page_name
    _write(html_path, pg.render(page))
    js = {**{k: v for k, v in data.items() if k != "markets"},
          "markets": {k: slim(m) for k, m in data["markets"].items()}}
    text = json.dumps(js, default=str, indent=1)
    if latest:
        _write(out_dir / "auction_read.json", text)
    stamp = data["built"][:10].replace("-", "")
    _write(out_dir / "auction_reads" / f"{stamp}.json", text)
    return html_path, out_dir / "auction_read.json"


def grade_day(session: Any, day: date, out: Path = GRADES, reads_dir: Path = HIST_DIR) -> list[dict]:  # noqa: ANN401
    """Score the stored morning read of ``day`` against that day's cash session, per market."""
    read = _load(reads_dir / f"{day:%Y%m%d}.json")
    if not read:
        return []
    hist = [h for h in _load(out) if h.get("day") != day.isoformat()]
    got = []
    for sym, m in (read.get("markets") or {}).items():
        bars = cx.load_bars(session, sym, datetime.combine(day, time(9, 30)))
        rth = [b for b in bars if b["ts"].date() == day and time(9, 30) <= b["ts"].time() < time(16)]
        g = gr.played(m, rth)
        if g:
            got.append({"day": day.isoformat(), "market": sym, "grade": g})
    _write(out, json.dumps(sorted(hist + got, key=lambda h: (h["day"], h["market"])), indent=1))
    return got


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.cboe import CboeClient
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="auction_read")
    ap.add_argument("--grade", action="store_true")
    ap.add_argument("--date")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--asof", help="replay: build the read as of YYYY-MM-DDTHH:MM ET (no space; page auction_replay_<ymd>.html)")
    a = ap.parse_args(argv)
    st = get_settings()
    cv = CVForgeClient(st, timeout=60.0)
    with make_session_factory(st)() as s:
        if a.grade:
            from trading_intel.scheduler.jobs import futures_bars

            futures_bars.bank(s, cv, days=2)
            day = date.fromisoformat(a.date) if a.date else eastern_now().date()
            for g in grade_day(s, day):
                print(g["market"], json.dumps(g["grade"], default=str))
            return 0
        try:
            from trading_intel.clients.convex_app import ConvexAppClient

            app = ConvexAppClient(st)
            app.login()
        except Exception as exc:  # noqa: BLE001 - the calendar then comes from events.json only
            log.warning("auction_read.convex_app_failed", error=str(exc)[:120])
            app = None
        if a.asof:
            from trading_intel.scheduler.jobs import futures_bars

            futures_bars.bank(s, cv, days=40)
            t = datetime.fromisoformat(a.asof)
            data = build(s, cv, CboeClient(), app, now=t, bank=False, replay=True)
        else:
            data = build(s, cv, CboeClient(), app)
    if a.asof:
        html_path, _ = save(data, page_name=f"auction_replay_{t:%Y%m%d}.html", latest=False)
        a.no_telegram = True
    else:
        html_path, _ = save(data)
        keep_shift(st, data)
    for k, m in data["markets"].items():
        print(k, "|", m.get("headline"), "| lean", m.get("lean"))
    print("gaps:", "; ".join(data["gaps"]) or "none")
    if not a.no_telegram:
        from trading_intel.clients.telegram import TelegramClient, is_muted

        tg = TelegramClient(st)
        if tg.enabled and not is_muted("auction_read"):
            cap = "\n".join(f"{k}: {m.get('headline')}" for k, m in data["markets"].items())[:1000]
            tg.send_document(html_path, caption="Auction and options read\n" + cap)
    return 0 if data["markets"] else 1


if __name__ == "__main__":
    sys.exit(main())
