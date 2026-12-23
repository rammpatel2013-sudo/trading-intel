"""source_check - created 2026-12-22. Every night: do our sources still agree? One row per check in ``source_checks``.

Mithil 12/22 19:51: "disagreement among data we pulled ... We can use Schwab to verify trust". Runs at the end of
data_watch (22:15, no task of its own); a line reaches the data-watch page every night and Telegram only when it is off.
    skew_spx_spy / iv_spx_spy   two separate option markets on one index: 30-day skew / IV gap (vol points)
    iv_own_vs_bank              median gap between our IV and the chain bank's, % of IV
    oi_od_vs_convex             % of the same contracts whose open interest differs (AAPL, NVDA, TSLA)
    close_fmp_vs_schwab         biggest gap between our stored close and Schwab's regular-session last, %
    oi_od_vs_schwab / price_od_vs_schwab   SPY contracts 20-45 days out: % with different OI / median mid gap, %
No signal, no AI; reads the database + Schwab market data (read only)."""
from __future__ import annotations

import statistics
import sys
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_intel.memory.models import GreeksSnapshot, OiChainEod, QuoteDaily, SourceCheck
from trading_intel.memory.models_compass import CompassDaily
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
# limits: SPX / SPY gaps ran under 0.4 pt on 21 sessions (11/23-12/22); own vs bank IV median 1.1%
LIMITS = {"skew_spx_spy": 0.8, "iv_spx_spy": 1.2, "iv_own_vs_bank": 4.0, "oi_od_vs_convex": 2.0, "close_fmp_vs_schwab": 0.15,
          "oi_od_vs_schwab": 5.0, "price_od_vs_schwab": 5.0}
SOURCES = {"skew_spx_spy": "optionsdata SPX vs SPY", "iv_spx_spy": "optionsdata SPX vs SPY",
           "iv_own_vs_bank": "our IV vs CVForge bank", "oi_od_vs_convex": "optionsdata vs Convex",
           "close_fmp_vs_schwab": "FMP vs Schwab", "oi_od_vs_schwab": "optionsdata vs Schwab",
           "price_od_vs_schwab": "optionsdata vs Schwab"}
CLOSE_SYMS = ["SPY", "QQQ", "IWM", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA"]
OI_SYMS = ("AAPL", "NVDA", "TSLA")


def _day(d: date) -> tuple[datetime, datetime]:
    return datetime.combine(d, time.min), datetime.combine(d + timedelta(days=1), time.min)


def _contracts(session: Session, sym: str, d: date, src: str, lo: int = 1, hi: int = 200) -> dict:
    c = OiChainEod
    a, b = _day(d)
    return {(r[0], float(r[1]), r[2]): (r[3], r[4], r[5]) for r in session.execute(
        select(c.expiry, c.strike, c.cp, c.oi, c.bid_price, c.ask_price).where(
            c.symbol == sym, c.ts >= a, c.ts < b, c.source == src,
            c.expiry >= d + timedelta(days=lo), c.expiry <= d + timedelta(days=hi))).all()}


def _differs(a: Any, b: Any) -> bool:  # noqa: ANN401
    a, b = float(a or 0), float(b or 0)
    return abs(a - b) > max(10.0, 0.02 * max(a, b))


def spx_spy(session: Session, d: date) -> dict[str, tuple]:
    r = {s: (iv, sk) for s, iv, sk in session.execute(select(CompassDaily.symbol, CompassDaily.iv30, CompassDaily.skew25).where(
        CompassDaily.date == d, CompassDaily.symbol.in_(("SPX", "SPY")), CompassDaily.skew_src == "own")).all()}
    out = {}
    for name, i in (("iv_spx_spy", 0), ("skew_spx_spy", 1)):
        a, b = (r.get(s, (None, None))[i] for s in ("SPX", "SPY"))
        out[name] = (abs(a - b) * 100, 2, f"SPX {a * 100:.1f}, SPY {b * 100:.1f}") if None not in (a, b) else (None, 0, "no own number stored")
    return out


def own_vs_bank(session: Session, d: date) -> tuple:
    a, b = _day(d)
    g = GreeksSnapshot
    bank: dict[str, float] = {}
    for s, iv in session.execute(select(g.symbol, g.iv30).where(g.source == "cvforge_bank", g.ts >= a, g.ts < b,
                                                                g.iv30.is_not(None)).order_by(g.ts)).all():
        bank[s] = float(iv)
    x = [abs(float(iv) / bank[s] - 1) * 100 for s, iv in session.execute(select(CompassDaily.symbol, CompassDaily.iv30).where(
        CompassDaily.date == d, CompassDaily.skew_src == "own", CompassDaily.iv30.is_not(None))).all() if bank.get(s)]
    return (statistics.median(x), len(x), None) if len(x) >= 5 else (None, len(x), "too few names")


def oi_vs_convex(session: Session, d: date) -> tuple:
    n = bad = 0
    for s in OI_SYMS:
        a, b = _contracts(session, s, d, f"od_full:{s}"), _contracts(session, s, d, "convex_eod")
        both = a.keys() & b.keys()
        n += len(both)
        bad += sum(_differs(a[k][0], b[k][0]) for k in both)
    return (100.0 * bad / n, n, None) if n >= 50 else (None, n, "too few contracts stored by both")


def vs_schwab(session: Session, d: date, auth: Any) -> dict[str, tuple]:  # noqa: ANN401
    from trading_intel.clients import schwab_chain as S  # noqa: N812

    none = (None, 0, "Schwab did not answer")
    out = {"close_fmp_vs_schwab": none, "oi_od_vs_schwab": none, "price_od_vs_schwab": none}
    last = S.regular_last(auth, CLOSE_SYMS)
    ours = dict(session.execute(select(QuoteDaily.symbol, QuoteDaily.close).where(
        QuoteDaily.date == d, QuoteDaily.symbol.in_(CLOSE_SYMS))).all())
    gap = {s: abs(float(ours[s]) / last[s] - 1) * 100 for s in last if ours.get(s)}
    if gap:
        w = max(gap, key=gap.get)
        out["close_fmp_vs_schwab"] = (gap[w], len(gap), f"widest {w}: ours {float(ours[w]):.2f}, Schwab {last[w]:.2f}")
    theirs = S.get_chain(auth, "SPY", d + timedelta(days=20), d + timedelta(days=45))
    mine = _contracts(session, "SPY", d, "od_full:SPY", 20, 45)
    both = theirs.keys() & mine.keys()
    if len(both) >= 20:
        out["oi_od_vs_schwab"] = (100.0 * sum(_differs(mine[k][0], theirs[k]["oi"]) for k in both) / len(both), len(both), None)
        px = []
        for k in both:
            q = (mine[k][1], mine[k][2], theirs[k]["bid"], theirs[k]["ask"])
            if all(v and v > 0 for v in q) and q[2] + q[3] > 1.0:
                px.append(abs((q[0] + q[1]) / (q[2] + q[3]) - 1) * 100)
        if len(px) >= 20:
            out["price_od_vs_schwab"] = (statistics.median(px), len(px), "Schwab's evening quote against our 16:15 one")
    return out


def run(session: Session, day: date, auth: Any = None) -> list[dict]:  # noqa: ANN401
    """Compute and store the day's checks. ``auth`` None = Schwab checks are 'not checked'."""
    got: dict[str, tuple] = {}
    for name, fn in (("", lambda: spx_spy(session, day)), ("iv_own_vs_bank", lambda: own_vs_bank(session, day)),
                     ("oi_od_vs_convex", lambda: oi_vs_convex(session, day)),
                     ("", lambda: vs_schwab(session, day, auth) if auth is not None and day == eastern_now().date() else {})):
        try:
            r = fn()
            got.update(r if isinstance(r, dict) else {name: r})
        except Exception as exc:  # noqa: BLE001 - one check never stops the others
            session.rollback()
            if name:
                got[name] = (None, 0, f"error: {str(exc)[:120]}")
    rows = []
    for name, lim in LIMITS.items():
        v, n, note = got.get(name, (None, 0, "not run"))
        rows.append({"date": day, "check_name": name, "source": SOURCES[name], "value": None if v is None else round(float(v), 4),
                     "limit_value": lim, "n": int(n), "status": "not checked" if v is None else "ok" if v <= lim else "off",
                     "note": (note or None) and note[:300], "ingested_at": eastern_now().replace(microsecond=0)})
    for r in rows:
        session.merge(SourceCheck(**r))
    session.commit()
    log.info("source_check.done", day=day.isoformat(), off=[r["check_name"] for r in rows if r["status"] == "off"])
    return rows


def nightly(session: Session, settings: Any, day: date) -> list[dict]:  # noqa: ANN401
    """Run with the NAS Schwab login when there is one; a missing or expired login only leaves those lines unchecked."""
    import httpx

    from trading_intel.clients.schwab_auth import SchwabAuth

    s = settings
    with httpx.Client(timeout=30.0) as http:
        auth = None
        if s.SCHWAB_APP_KEY:
            auth = SchwabAuth(s.SCHWAB_APP_KEY, s.SCHWAB_APP_SECRET.get_secret_value(), s.SCHWAB_CALLBACK_URL,
                              s.SCHWAB_TOKEN_PATH, http=http)
        return run(session, day, auth if auth is not None and auth.configured else None)


def main() -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    s = get_settings()
    with make_session_factory(s)() as session:
        rows = nightly(session, s, eastern_now().date())
    for r in rows:
        print(f"{r['status']:12} {r['check_name']:22} {r['value']} (limit {r['limit_value']}, n {r['n']}) {r['note'] or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
