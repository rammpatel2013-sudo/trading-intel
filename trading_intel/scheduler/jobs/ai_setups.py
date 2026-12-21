"""AI setup scan - nightly list of AI-complex stocks with a trade setup (2026-12-03).

Runs at the end of desk_brief (NAS DSM Mon-Fri 19:00 ET, after finra_dix 18:30 and desk_snapshot 17:15), so no
new DSM task. Manual: ``run_job.sh ai_setups`` or ``python -m trading_intel.scheduler.jobs.ai_setups --day``.
Steps: FINRA 63 sessions + Convex und split for the 99 AI names (DB) -> shortlist -> FMP daily + 4H bars
(CVForge passthrough, read time, not stored) and put walls for the shortlist -> rule v1 (desk/setups.py) ->
desk_picks (source "ai_setup", roles setup / watch) -> page ai_setups.html + Telegram card.
Descriptor only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import structlog
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.desk import metrics as m
from trading_intel.desk import setups, setups_report, store
from trading_intel.desk.ai_complex import NAMES, SEGMENT_OF
from trading_intel.timeutils import eastern_now, is_trading_session

log = structlog.get_logger(__name__)
COCKPIT_DATA = Path(__file__).resolve().parents[3] / "scripts" / "cvxmap" / "data"
PAGE = "ai_setups.html"
SOURCE = "ai_setup"
WALL_MAX_AGE = 5  # days; an older chain is not a wall any more (OKTA's read 10/27 on 12/03)
BAR_COLS = {"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}


def _bars(raw: Any) -> pd.DataFrame:  # noqa: ANN401
    df = pd.DataFrame(raw or [])
    if df.empty or "date" not in df:
        return pd.DataFrame(columns=["o", "h", "l", "c", "v"])
    df = df.rename(columns=BAR_COLS)
    df.index = pd.to_datetime(df.pop("date"))
    return df[["o", "h", "l", "c", "v"]].astype(float).sort_index()


def fetch_bars(cv: Any, sym: str, day: date) -> tuple[pd.DataFrame, pd.DataFrame]:  # noqa: ANN401
    d = _bars(cv.fmp("historical-price-eod/full", {"symbol": sym, "from": (day - timedelta(days=400)).isoformat(),
                                                    "to": day.isoformat()}))
    h = _bars(cv.fmp("historical-chart/4hour", {"symbol": sym, "from": (day - timedelta(days=90)).isoformat(),
                                                 "to": day.isoformat()}))
    return d[d.index.date <= day], h[h.index.date <= day]


def put_wall(session: Session, sym: str, day: date) -> float | None:
    from trading_intel.mcp.extra_tools import get_walls

    try:
        w = get_walls(session, sym)
    except Exception:  # a missing chain only drops the wall zone
        return None
    asof = w.get("as_of")
    if not w.get("found") or not asof or (day - date.fromisoformat(str(asof)[:10])).days > WALL_MAX_AGE:
        return None
    return w.get("put_wall")


def scan(session: Session, cv: Any, day: date) -> dict[str, Any]:  # noqa: ANN401
    dates, finra = store.load_finra(session, day, NAMES, n=63)
    und_days = store.und_dates(session, day, 1)
    und = store.load_und(session, und_days[0]) if und_days and und_days[0] == day else {}
    cov = {"finra": bool(dates and dates[0] == day), "options": bool(und)}
    short, out = [], []
    for s in NAMES:
        dark = m.dark_windows(finra.get(s, [])) if cov["finra"] else {}
        u = und.get(s)
        bull = m.bullish_pct(*(getattr(u, k, None) for k in ("call_buy", "call_sell", "put_buy", "put_sell"))) if u else None
        vol = getattr(u, "option_volume", None) if u else None
        miss = setups.shortlist_misses(dark, bull, vol)
        row = {"symbol": s, "segment": SEGMENT_OF[s], "w1": dark.get("w1"), "base": dark.get("base"),
               "streak": dark.get("streak"), "bull": bull, "opt_volume": vol}
        if not miss:
            short.append(row)
        elif (dark.get("w1") or 0) > 1 and (dark.get("w2") or 0) > 1:  # near misses worth naming
            out.append({"symbol": s, "why": ", ".join(miss)})
    setups_, watch, no_zone = [], [], []
    for r in short:
        try:
            d, h = fetch_bars(cv, r["symbol"], day)
            if len(d) < 60 or d.index[-1].date() != day:
                out.append({"symbol": r["symbol"], "why": "no bar for today"})
                continue
            r["eval"] = setups.evaluate(d, h, put_wall(session, r["symbol"], day))
        except Exception as exc:
            log.warning("ai_setups.symbol_failed", symbol=r["symbol"], error=str(exc)[:160])
            out.append({"symbol": r["symbol"], "why": "data error"})
            continue
        e = r["eval"]
        if e["setup"]:
            setups_.append(r)
        elif e["zone"]:
            watch.append(r)
        else:
            no_zone.append(r)
            out.append({"symbol": r["symbol"], "why": "no support in reach"})
    watch.sort(key=lambda r: -r["eval"]["zone"]["dist"])
    return {"day": day.isoformat(), "coverage": cov, "setups": setups_, "watch": watch, "no_zone": no_zone,
            "out": out[:12]}


def telegram_text(p: dict[str, Any]) -> str:
    lines = [f"<b>AI setups · {p['day']}</b>"]
    if p["setups"]:
        lines += [f"✅ <b>{r['symbol']}</b> ${r['eval']['close']:,.2f} · {', '.join(r['eval']['support'])}"
                  for r in p["setups"]]
    else:
        lines.append("No setup today.")
    if p["watch"]:
        lines.append("Watch (drop to zone):")
        lines += [f"• {r['symbol']} {r['eval']['zone']['dist']:.1f}% → {r['eval']['zone']['type']} "
                  f"{r['eval']['zone']['lo']:,.2f}–{r['eval']['zone']['hi']:,.2f}" for r in p["watch"][:6]]
    return "\n".join(lines)


def run(
    session: Session,
    settings: Settings | None = None,
    *,
    cv: Any = None,  # noqa: ANN401
    day: date | None = None,
    page_dir: Path | None = None,
    send: bool = True,
    force: bool = False,
) -> dict[str, Any]:
    settings = settings or get_settings()
    day = day or eastern_now().date()
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="ai_setups", day=str(day))
    if not force and not is_trading_session(day):
        return {"skipped": "not_a_trading_session"}
    if cv is None:
        from trading_intel.clients.cvforge import CVForgeClient

        cv = CVForgeClient(settings)
    p = scan(session, cv, day)
    if not p["coverage"]["finra"] or not p["coverage"]["options"]:
        bound.warning("ai_setups.missing_inputs", **p["coverage"])
        return {"skipped": "missing_inputs", **p["coverage"]}
    info = lambda r: {"close": r["eval"]["close"], "zone": r["eval"]["zone"], "support": r["eval"]["support"]}  # noqa: E731
    store.save_picks(session, day, SOURCE, [(r["symbol"], "setup", info(r)) for r in p["setups"]]
                     + [(r["symbol"], "watch", info(r)) for r in p["watch"]])
    html = setups_report.build_html(json.loads(json.dumps(p, default=str)))
    out_dir = page_dir or COCKPIT_DATA
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / (PAGE + ".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(out_dir / PAGE)
    if send:
        from trading_intel.clients.telegram import TelegramClient

        tg = TelegramClient(settings, "ai_setups")
        if tg.enabled:
            doc = Path("reports") / f"ai_setups_{day:%Y%m%d}.html"
            doc.parent.mkdir(parents=True, exist_ok=True)
            doc.write_text(html, encoding="utf-8")
            tg.send_message(telegram_text(p))
            tg.send_document(doc, caption=f"AI setups {day}")
    res = {"day": day.isoformat(), "setups": [r["symbol"] for r in p["setups"]],
           "watch": [r["symbol"] for r in p["watch"]], "page": str(out_dir / PAGE)}
    bound.info("ai_setups.done", **res)
    return res


def main() -> None:
    import argparse

    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="YYYY-MM-DD (default today ET)")
    ap.add_argument("--force", action="store_true", help="run even on a non-session day")
    ap.add_argument("--no-send", action="store_true", help="page only, no Telegram")
    a = ap.parse_args()
    s = get_settings()
    with make_session_factory(s)() as session:
        print(run(session, s, day=date.fromisoformat(a.day) if a.day else None, force=a.force, send=not a.no_send))


if __name__ == "__main__":
    main()
