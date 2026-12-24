"""data_watch - created 2026-11-25. Did every daily collector actually put rows in the DB?

Why: on 11/25 we found flowchart_15s and flow_und_daily empty since 11/20 while their job (flow_bank) logged
"ok" every day - the 16:25 DSM task had been changed to run only the od_flow step. Convex serves those series
for TODAY only, so 3 sessions were lost and nothing said so. pipeline_runs shows a job ran, not that data
landed. This job checks the DATA: for each watched owner table, is there a row for the last completed session?

Also lists today's failed pipeline_runs rows. Writes scripts/cvxmap/data/data_watch.json + data_watch.html
(http://192.168.1.211:8899/data_watch.html); Telegram only with --telegram and only when something is wrong;
exits 1 when a table is stale so its own pipeline_runs row reads "failed". Read-only on the data tables.

Run (NAS, chained at the END of the existing DSM task "cvx replay" 22:15 - every evening job is done by then;
no new task):
    python -m trading_intel.scheduler.jobs.data_watch [--day 2026-11-25] [--telegram]
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
OUT_DIR = Path("scripts") / "cvxmap" / "data"

# (table, date/ts column, extra WHERE or "", sessions of lag allowed, what fills it)
WATCH: tuple[tuple[str, str, str, int, str], ...] = (
    ("tas_prints", "trade_date", "root IN ('SPX','SPXW')", 0, "tape daemon (run_tas_daemon.sh)"),
    ("tas_daily_flow", "trade_date", "", 0, "tas_daily_rollup 17:05"),
    ("flowchart_15s", "trade_date", "", 0, "flow_bank 16:25 (steps und, flowchart, bars_1m)"),
    ("flow_und_daily", "date", "", 0, "flow_bank 16:25"),
    ("od_flow_daily", "date", "", 0, "flow_bank od 17:25"),
    ("bars_1m", "ts", "", 0, "flow_bank 16:25 / letf_close_live / overnight_bars"),
    ("vix_data", "date", "", 0, "vix_snapshot"),
    ("index_skew_daily", "date", "", 0, "index skew and vol"),
    ("iv_tenor_snapshots", "ts", "", 0, "iv_tenor_snapshot 17:05"),
    ("vol_surface_cm", "ts", "", 0, "collector (vol_surface_cm)"),
    ("skew_snapshots", "ts", "", 0, "skew_snapshots 17:00"),
    ("oi_chain_daily", "ts", "", 0, "OI_chain_daily"),
    ("gex_transition_daily", "ts", "", 0, "gex_transition"),
    ("map_daily", "date", "", 0, "map_grade 19:00"),
    ("straddle_snapshots", "date", "", 0, "straddle"),
    ("letf_close_flow", "date", "", 0, "TI close flow 11:58"),
    ("compass_daily", "date", "", 0, "TI compass 16:35 / 18:50"),
    ("equity_bars", "date", "", 0, "TI equity daily"),
    ("breadth_snapshots", "ts", "", 0, "breadth 18:xx"),
    ("beta_reset_daily", "date", "", 0, "beta_reset"),
    ("squeezemetrics_daily", "date", "", 1, "squeezemetrics (posts late)"),
    ("finra_short_volume", "date", "", 1, "TI finra dix"),
    # added 2026-11-26 after the full audit (each one was found short or stale that night)
    ("oi_chain_eod", "ts", "symbol = 'SPX'", 0, "EOD OI chain 17:15"),
    # 2026-11-30 (D1): SPX has three books a day - convex_am (08:35, ts 00:00), cvx_full (ledger, ts 00:00) and
    # convex_eod (closing book, ts 16:00). Readers filter source LIKE 'convex%' and take the newest ts; if the
    # 16:00 closing book is missing they fall back to the 00:00 stamp, so watch it on its own.
    ("oi_chain_eod", "ts", "symbol = 'SPX' AND source LIKE 'convex_eod%'", 0,
     "EOD OI chain 17:15 - SPX closing book (16:00 stamp)"),
    # 2026-12-19: the 08:35 morning book on its own - on 12/16 index_walls_am wrote nothing for SPX and logged ok,
    # the other books hid it (claude/hedge-split-vanna-audit-20261219.md).
    ("oi_chain_eod", "ts", "symbol = 'SPX' AND source LIKE 'convex_am%'", 0,
     "index_walls_am 08:35 - SPX morning book (pos_book needs it)"),
    ("greeks_snapshots", "ts", "source = 'convex'", 0, "trading-intel daily (greeks_snapshot)"),
    ("gex_rolling", "ts", "", 0, "trading-intel daily (gex_rolling)"),
    ("equity_bars", "date", "symbol = 'SPX'", 0, "index closes (price owner 16:05, daily prices 16:45)"),
    ("equity_bars", "date", "symbol = 'IXIC'", 0, "index closes (price owner 16:05, daily prices 16:45)"),
    ("equity_bars", "date", "symbol = 'NYA'", 0, "index closes (price owner 16:05, daily prices 16:45)"),
    ("equity_bars", "date", "symbol = 'NDX'", 0, "index closes (daily prices 16:45, else house_vol ~19:10)"),
    ("equity_bars", "date", "symbol = 'VIX'", 0, "index closes (daily prices 16:45, else house_vol ~19:10)"),
    ("vol_richness", "ts", "", 0, "vol richness 18:40"),
    ("compass_daily", "date", "symbol = 'SPX' AND skew_src = 'own'", 0, "house_vol (end of od_nightly 16:20): IV / skew owner"),
    ("vix_signal_snapshots", "date", "", 0, "vol_tab 22:50"),
    ("desk_und_daily", "date", "", 0, "TI desk snapshot 17:15"),
    ("desk_gamma_daily", "date", "", 0, "TI desk brief 19:00"),
    ("pos_packages", "trade_date", "", 0, "pos_packages 16:25 / 17:25"),
    ("pos_packages", "trade_date", "source = 'repeat'", 0, "repeat_patterns (end of pos_packages 17:25)"),
    ("tas_crowd_minute", "trade_date", "", 0, "tape daemon"),
    # 2026-12-20: the SPX vanna-regime row of the 08:35 book (index_walls_am step vanna_regime_am, cockpit Vanna tab)
    ("sd_levels", "ts", "book = 'am835' AND symbol = 'SPX'", 0, "index_walls_am 08:35 (step vanna_regime_am)"),
    # 2026-12-12 (single-definition stage 0, rebuilt from the 12/11 audit): every owner table a page or tool reads.
    # 11/20-11/27 the equity panel went empty for a week while equity_daily logged "ok"; nothing watched these.
    ("equity_candidates", "date", "", 0, "TI equity daily (candidates)"),
    ("equity_gate_daily", "date", "", 0, "TI equity daily (market gate)"),
    ("equity_factor_returns", "date", "", 0, "TI equity daily (factor model)"),
    ("equity_stages", "date", "", 0, "TI equity daily (stages)"),
    ("newsletter_levels", "as_of", "", 2, "letters_tag 23:00 (Ollama step)"),
    ("research_notes", "created_at", "symbol = '__DOC__'", 1, "letters_fetch (letter bodies)"),
    ("od_flow_daily", "date", "symbol = 'SPX'", 0, "flow_bank od 17:25 (SPX)"),
    ("tas_unusual_contract", "trade_date", "", 0, "tape daemon / unusual contracts"),
    ("tas_daily_contract", "trade_date", "", 0, "tas_daily_rollup 17:05 (per contract)"),
    ("tape_coverage_daily", "date", "", 0, "tape_health (coverage)"),
    ("pos_ledger", "as_of_date", "", 0, "pos_book 16:25 (ledger)"),
    ("pos_full_ledger", "trade_date", "", 0, "pos_book (full ledger)"),
    ("pos_tape_ledger", "trade_date", "", 0, "pos_book (tape ledger)"),
    # 2026-12-19: lag 1 - session d's book row is built the NEXT morning, so at 22:15 the newest is d-1 (lag 0 said
    # "stale" every night and hid the real 12/16 gap)
    ("pos_book_daily", "date", "", 1, "pos_book (book, built the next morning)"),
    ("flow_player_sightings", "date", "", 1, "flow_players"),
    ("letf_shares_snapshots", "ts", "", 1, "letf shares (vendor posts next day)"),
    ("short_interest_snapshots", "ts", "", 10, "short interest (twice a month)"),
    ("estimate_snapshots", "ts", "", 1, "estimate snapshots"),
    ("vix_options_chain", "ts", "", 0, "VIX options chain"),
    ("sector_snapshots", "as_of", "", 1, "sector snapshots"),
    ("dt_events", "day", "", 0, "daytrade_score (events)"),
    ("od_minute", "ts", "", 0, "daytrade_score (optionsdata minute, 5 focus names)"),
    ("close_paper_marks", "trade_date", "", 0, "close paper track"),
    ("macro_series", "date", "", 2, "macro (FRED; the rate for the greeks, D2)"),
    ("bars_15m", "ts", "", 0, "auction_read bars"),
    ("compass_daily", "date", "px_hist_from IS NOT NULL", 0, "price_marks 20:10 (all-time records)"),
    ("compass_daily", "date", "px_ext_src IS NOT NULL", 1, "price_marks 20:10-01:30 (pre-market and after-hours)"),
    ("futures_l1_1s", "ts", "", 0, "cvxmap-es Schwab stream"),
    ("greeks_chain", "ts", "symbol = 'SPX' AND source = 'cvforge_bank'", 0, "chain bank (cvforge_bank)"),
    ("greeks_chain", "ts", "symbol = 'SPX' AND source = 'convex_min'", 0, "minute chain bank (convex_min)"),
    ("wall_levels", "ts", "", 0, "wall_levels (after oi_chain_daily)"),
    ("oi_chain_eod", "ts", "symbol = 'SPX' AND source LIKE 'od_full%'", 0, "od_chain_load (after od_nightly 16:20)"),
    ("pull_coverage", "ts", "source = 'od_full'", 0, "od_chain_load (coverage rows)"),
    ("od_chain_snap", "ts", "symbol = 'SPX'", 0, "od_near live chain every 15 min (2026-12-12)"),
    ("sd_levels", "ts", "symbol = 'SPX'", 0, "sd_live house-definition levels every minute (2026-12-12)"),
)
# 2026-12-12 Single Definition Plan stage 5: what a full-chain load must hold for the index books (All = every
# listed expiry). Short = fewer expiries than the vendor lists (2+ missing) or strikes not reaching +-20% of spot.
COVER_SYMS = ("SPX", "SPY", "QQQ")
COVER_MISSING_MAX = 1
COVER_SPAN = 0.20
# row count for the session vs the median of the sessions before it (inside the 10-day window): under
# THIN_PCT = "thin". Catches a job that wrote a few rows and said ok (11/25: oi_chain_daily 19 rows vs 579).
NO_COUNT = {"od_chain_snap", "tas_prints", "bars_1m", "tas_crowd_minute", "oi_chain_eod", "finra_short_volume", "equity_bars",
            "futures_l1_1s", "greeks_chain", "od_minute", "research_notes", "macro_series", "short_interest_snapshots"}
THIN_PCT = 50.0


def last_session(now: datetime) -> date:
    """Newest session whose evening jobs should be done: today after 20:00 ET, else the session before."""
    d = now.date() if now.time() >= time(20, 0) else now.date() - timedelta(days=1)
    while not is_trading_session(d):
        d -= timedelta(days=1)
    return d


def session_back(d: date, n: int) -> date:
    while n > 0:
        d -= timedelta(days=1)
        if is_trading_session(d):
            n -= 1
    return d


def check_table(session: Session, table: str, col: str, where: str, need: date) -> dict:
    """has = a row dated >= ``need``; newest = max(col) over the last 10 days; rows = that session's row
    count vs the median of the earlier days in the window (skipped for the big tables in NO_COUNT)."""
    import statistics

    w = f" AND {where}" if where else ""
    since = need - timedelta(days=10)
    out: dict = {"table": table}
    try:
        has = session.execute(
            text(f"SELECT 1 FROM {table} WHERE {col} >= :need{w} LIMIT 1"), {"need": need}  # noqa: S608
        ).first() is not None
        newest = session.execute(
            text(f"SELECT max({col}) FROM {table} WHERE {col} >= :since{w}"), {"since": since}  # noqa: S608
        ).scalar()
        if has and table not in NO_COUNT:
            day = f"date({col})" if session.get_bind().dialect.name == "sqlite" else f"({col})::date"
            counts = {
                str(d)[:10]: int(n)
                for d, n in session.execute(
                    text(f"SELECT {day} AS d, count(*) FROM {table} WHERE {col} >= :since{w} GROUP BY 1"),  # noqa: S608
                    {"since": since},
                )
            }
            today = counts.get(need.isoformat(), 0)
            before = [n for d, n in counts.items() if d < need.isoformat()]
            out["rows"] = today
            if len(before) >= 3:
                med = statistics.median(before)
                out["rows_normal"] = int(med)
                if med > 0 and today / med * 100.0 < THIN_PCT:
                    out["status"] = "thin"
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return {"table": table, "status": "error", "error": str(exc)[:160]}
    if isinstance(newest, datetime):
        newest = newest.date()
    out["newest"] = newest.isoformat() if hasattr(newest, "isoformat") else (str(newest)[:10] if newest else None)
    out.setdefault("status", "ok" if has else "stale")
    return out


# 2026-12-20: the SPX tape was nearly empty 10/27 (655 prints) and empty 10/28-11/11 (only 11/05 landed); a presence
# check only needs one row, and tas_prints is too big to count over 10 days - so the size check reads the daily
# roll-up's print count (tas_daily_flow.prints, SPX + SPXW) against the median of the sessions before it.
TAPE_THIN_PCT = 50.0


def tape_size(session: Session, d: date) -> dict:
    """{"table", "status" ok / thin / stale / error, "rows", "rows_normal", "newest"} from tas_daily_flow prints."""
    import statistics

    out: dict = {"table": "SPX tape size (tas_daily_flow prints)"}
    try:
        got = {str(t)[:10]: int(n or 0) for t, n in session.execute(text(
            "SELECT trade_date, sum(prints) FROM tas_daily_flow WHERE root IN ('SPX', 'SPXW') AND trade_date >= :a "
            "AND trade_date <= :d GROUP BY trade_date"), {"a": d - timedelta(days=14), "d": d})}
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        return {**out, "status": "error", "error": str(exc)[:160]}
    today = got.get(d.isoformat(), 0)
    before = [n for k, n in got.items() if k < d.isoformat() and n > 0]
    out["rows"] = today
    out["newest"] = max(got) if got else None
    if len(before) >= 3:
        med = statistics.median(before)
        out["rows_normal"] = int(med)
        out["status"] = "thin" if med > 0 and today / med * 100.0 < TAPE_THIN_PCT else "ok"
    else:
        out["status"] = "ok" if today > 0 else "stale"
    return out


def failed_runs(session: Session, d: date) -> list[dict]:
    try:
        rows = session.execute(
            text("SELECT job, max(started_at), count(*) FROM pipeline_runs WHERE run_date = :d AND status = 'failed' "
                 "GROUP BY job ORDER BY job"), {"d": d}
        ).all()
    except Exception:  # noqa: BLE001
        session.rollback()
        return []
    return [{"job": j, "last": str(t)[:16], "n": int(n)} for j, t, n in rows]


def coverage_issues(session: Session, d: date) -> list[str]:
    """Background coverage check (never drawn on the map): the full-chain load for ``d`` vs what it must hold."""
    out = []
    try:
        rows = session.execute(text(
            "SELECT symbol, n_expiries, n_listed, lo_pct, hi_pct FROM pull_coverage WHERE source = 'od_full' "
            "AND ts >= :a AND ts < :b"), {"a": datetime.combine(d, time(0)), "b": datetime.combine(d, time(23, 59))}).all()
    except Exception:  # noqa: BLE001
        session.rollback()
        return out
    got = {r[0]: r for r in rows}
    for sym in COVER_SYMS:
        r = got.get(sym)
        if r is None:
            out.append(f"{sym}: no full-chain load")
            continue
        _s, n, listed, lo, hi = r
        if listed and n is not None and listed - n > COVER_MISSING_MAX:
            out.append(f"{sym}: {n} of {listed} expiries loaded")
        if lo is not None and lo > -COVER_SPAN:
            out.append(f"{sym}: strikes only down to {lo:+.0%}")
        if hi is not None and hi < COVER_SPAN:
            out.append(f"{sym}: strikes only up to {hi:+.0%}")
    return out


def chain_homes_issues(session: Session, d: date) -> list[str]:
    """2026-12-23: every option chain stored once, in its home (memory/chain_homes.py)."""
    from trading_intel.memory import chain_homes

    try:
        return chain_homes.check(session, d)
    except Exception as exc:  # noqa: BLE001 - the watch page must come out either way
        session.rollback()
        log.warning("data_watch.chain_homes_failed", error=str(exc)[:200])
        return []


def mirror_issues(session: Session, d: date) -> list[str]:
    """2026-12-23: tables that carry an owner's number beside their own columns still show the owner's value."""
    from trading_intel.memory import number_owners

    try:
        return number_owners.mirror_check(session, d)
    except Exception as exc:  # noqa: BLE001 - the watch page must come out either way
        session.rollback()
        log.warning("data_watch.mirror_check_failed", error=str(exc)[:200])
        return []


def run(session: Session, *, day: date | None = None, now: datetime | None = None) -> dict:
    now = now or eastern_now()
    day = day or last_session(now)
    out = {"session": day.isoformat(), "checked_at": now.strftime("%Y-%m-%d %H:%M"), "tables": [], "failed_jobs": []}
    for table, col, where, lag, owner in WATCH:
        r = check_table(session, table, col, where, session_back(day, lag))
        r["filled_by"] = owner
        out["tables"].append(r)
    tape = tape_size(session, day)
    tape["filled_by"] = "tape daemon (run_tas_daemon.sh) -> tas_daily_rollup 17:05"
    out["tables"].append(tape)
    out["failed_jobs"] = failed_runs(session, day)
    out["coverage"] = coverage_issues(session, day) + chain_homes_issues(session, day) + mirror_issues(session, day)
    out["stale"] = [t["table"] for t in out["tables"] if t["status"] != "ok"]
    out["ok"] = not out["stale"]
    return out


def _rows_txt(t: dict) -> str:
    if "rows" not in t:
        return ""
    return f" · {t['rows']:,} rows" + (f" (normal {t['rows_normal']:,})" if "rows_normal" in t else "")


def _source_checks(session: Session, settings: object) -> list[dict]:
    from trading_intel.scheduler.jobs import source_check

    day = eastern_now().date()
    if not is_trading_session(day):
        return []
    try:
        rows = source_check.nightly(session, settings, day)
    except Exception as exc:  # noqa: BLE001 - the watch page must come out either way
        session.rollback()
        log.warning("data_watch.source_check_failed", error=str(exc)[:200])
        return []
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]


def _off(res: dict) -> list[dict]:
    return [c for c in res.get("source_checks") or [] if c["status"] == "off"]


def _check_txt(c: dict) -> str:
    v = "no number" if c["value"] is None else f"{c['value']:.2f} (limit {c['limit_value']:g})"
    return f"{c['source']}, {c['check_name'].replace('_', ' ')}: {c['status']}, {v}" + (f" - {c['note']}" if c.get("note") else "")


def render_html(res: dict) -> str:
    rows = "".join(
        f"<tr class='{t['status']}'><td>{html.escape(t['table'])}</td><td>{t['status']}</td>"
        f"<td>{t.get('newest') or t.get('error', '')}{_rows_txt(t)}</td><td>{html.escape(t['filled_by'])}</td></tr>"
        for t in sorted(res["tables"], key=lambda t: (t["status"] == "ok", t["table"]))
    )
    jobs = "".join(f"<li>{html.escape(j['job'])} ({j['n']}x, last {j['last']})</li>" for j in res["failed_jobs"])
    head = "All daily tables filled" if res["ok"] else f"{len(res['stale'])} table(s) NOT filled"
    return (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
        "initial-scale=1'><title>Data watch</title><style>body{font-family:system-ui;margin:12px;max-width:760px}"
        "td{padding:3px 8px;border-bottom:1px solid #eee;font-size:13px}.stale td,.error td{background:#fde2e1}.thin td{background:#fdf0d5}"
        "</style></head><body>"
        f"<h1>Data watch · session {res['session']}</h1><p><b>{head}</b> (checked {res['checked_at']} ET)</p>"
        f"<table><tr><th>table</th><th>status</th><th>newest</th><th>filled by</th></tr>{rows}</table>"
        f"<h2>Failed job runs</h2><ul>{jobs or '<li>none</li>'}</ul>"
        f"<h2>Option chains: complete, and each stored once</h2><ul>"
        + ("".join(f"<li>{html.escape(c)}</li>" for c in res.get("coverage") or []) or "<li>all books complete</li>")
        + "</ul><h2>Do our sources agree?</h2><ul>"
        + ("".join(f"<li>{html.escape(_check_txt(c))}</li>" for c in res.get("source_checks") or []) or "<li>not run</li>")
        + "</ul></body></html>"
    )


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="data_watch")
    ap.add_argument("--day")
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args(argv)
    s = get_settings()
    with make_session_factory(s)() as session:
        res = run(session, day=date.fromisoformat(a.day) if a.day else None)
        if not a.day:   # 2026-12-22: do our sources still agree (optionsdata / Convex / bank / FMP / Schwab)?
            res["source_checks"] = _source_checks(session, s)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "data_watch.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    (OUT_DIR / "data_watch.html").write_text(render_html(res), encoding="utf-8", newline="\n")
    (log.info if res["ok"] else log.warning)("data_watch.done", stale=res["stale"], failed_jobs=len(res["failed_jobs"]))
    if a.telegram and (res["stale"] or res["failed_jobs"] or res.get("coverage") or _off(res)):
        from trading_intel.clients.telegram import TelegramClient

        msg = [f"DATA WATCH {res['session']}"]
        msg += [f"{'SHORT' if t['status'] == 'thin' else 'NOT filled'}: {t['table']} (newest {t.get('newest')}"
                f"{_rows_txt(t)}) <- {t['filled_by']}"
                for t in res["tables"] if t["status"] != "ok"]
        msg += [f"failed job: {j['job']}" for j in res["failed_jobs"]]
        msg += [f"coverage: {c}" for c in res.get("coverage") or []]
        msg += [f"sources disagree: {_check_txt(c)}" for c in _off(res)]
        TelegramClient(s).send_message("\n".join(msg))
    print(json.dumps({"session": res["session"], "stale": res["stale"],
                      "failed_jobs": [j["job"] for j in res["failed_jobs"]]}))
    if not a.day:   # 2026-12-20: weekly fear cards - Cboe's VIX / DSPX files are complete only after ~21:20 ET
        from trading_intel.scheduler.jobs.fear_cards import hook

        hook()
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
