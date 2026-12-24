"""Scheduled job: capture the market-wide option tape into ``tas_prints`` (Phase 3).

The NAS analogue of ``scripts/tas_capture.py``. One idempotent shot per run:
pull the live, market-wide time-and-sales tape, decode each contract, keep the
prints worth ``min_premium`` notional (price*size*100), and upsert them into
``tas_prints``. Run it every minute during RTH (DSM task / runner cron); the
unique key ``(ts, symbol, price, size, source)`` dedupes overlap between runs
(rule 5).

Index prints (SPX/SPXW/SPY/QQQ) are normally excluded (covered by other jobs),
but the BIG ones (notional >= the index floor) are UN-excluded here and stored
as ``source='convex_index'`` — 0 extra Convex calls (they are already in the
same market-wide response). Each print also carries the observed
``exchange_sale_conditions`` code and derived tags (sweep / block / deep-ITM
financing), plus a same-poll ``leg_group`` clustering size-matched legs of one
structure (a vertical / fly / calendar / roll). ``side`` is the per-leg
aggressor, NOT the trade's direction — never sum it (rule 4).

The tape is live-only. Since 2026-11-19 (A1b) the job captures every tape session
(``trading_intel.tape_sessions``: gth 20:15-07:30, pre, rth, post, curb to 17:00), tags each
print with its ``session`` and books GTH prints after 20:15 to the NEXT trading day. Between
17:00 and 20:15 it skips, and it skips a poll whose prints are all zero-notional. Rule 1: the only Convex entry
point is the injected ``OptionsDataSource``.

Manual run (ignores the market-hours guard):
    python -m trading_intel.scheduler.jobs.tas_capture_job
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime

import pandas as pd
import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trading_intel.clients import OptionsDataSource
from trading_intel.config import Settings, get_settings
from trading_intel.errors import TradingIntelError
from trading_intel.tape_sessions import session_trade_date, tape_session
from trading_intel.memory.models import TasPrint
from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)

_SOURCE = "convex"
_SOURCE_INDEX = "convex_index"
_UQ_COLS = ["ts", "symbol", "price", "size", "source"]
_INSERT_BATCH = 1000
_CONTRACT_RE = re.compile(r"^\.?([A-Za-z][A-Za-z0-9]*?)(\d{6})([CcPp])(\d+(?:\.\d+)?)$")
_LEG_WINDOW_S = 2.0                       # legs within this window (same root) = one structure
_SWEEP_CODES = frozenset({"I"})          # ISO / intermarket sweep
_BLOCK_CODES = frozenset({"t", "m", "D"})  # negotiated / block prints on the tape
_BLOCK_MIN_SIZE = 250                     # large single print = block even without a block code
_INDEX_ETF = frozenset({"SPY", "QQQ"})   # index ETFs get a lower premium floor than SPX/SPXW
# 2026-11-21 (Mithil): the $5k tape floor (Settings.TAS_SPX_TAPE_MIN_PREMIUM) now covers SPX + SPY + QQQ; single stocks
# stay on the market-wide floor (TAS_MIN_PREMIUM, $25k). Was SPX/SPXW only since 2026-11-05.
# 2026-12-23 (Mithil "we can add ndx"): NDX + NDXP join it; same pull, no extra vendor call.
_SPX_TAPE = frozenset({"SPX", "SPXW", "SPY", "QQQ", "NDX", "NDXP"})
_ETF_TAPE = frozenset({"SPY", "QQQ"})   # index ETFs: also un-excluded at the market-wide floor (kept for the floor maths)
_LAST_ERROR: list = [None]              # 2026-11-19: last fetch error text (the daemon re-logs in on 401/403)
_LAST_TS: list = [None]                 # newest print time of the previous poll (daemon = one process) -> gap check


def _flag(value: object) -> bool | None:
    """Vendor booleans arrive as bool / 0-1 / "true"; NaN or missing -> None."""
    if value is None:
        return None
    try:
        if pd.isna(value):  # type: ignore[arg-type]
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "t", "y", "yes")
    return bool(value)


def quote_loc(price: float | None, bid: float | None, ask: float | None) -> str | None:
    """Where a print traded vs ITS OWN quote at trade time (verified live 2026-11-04: the tape's
    bid/ask is the quote at the print, 0 of 189 SPX prints outside it). Only at_ask / at_bid are
    signable (Ellis-Michaely-O'Hara 2000: ~89% right there, ~60% at mid). None = no quote fields."""
    if price is None or bid is None or ask is None:
        return None
    if ask <= 0 or ask < bid:
        return "no_quote"
    eps = max(0.01, 0.02 * (ask - bid))
    if abs(price - ask) <= eps:
        return "at_ask"
    if abs(price - bid) <= eps:
        return "at_bid"
    if price > ask or price < bid:
        return "outside"
    mid = (ask + bid) / 2.0
    if abs(price - mid) <= eps:
        return "mid"
    # 2026-11-10: "inside" split by side of mid so a spread LEG can be signed from its own quote
    # (package signing in scripts/cvxmap/sides_feed.py). Readers that matched 'inside' also take these.
    return "in_hi" if price > mid else "in_lo"


def _f(value: object) -> float | None:
    num = pd.to_numeric(value, errors="coerce")
    return float(num) if pd.notna(num) else None


def _i(value: object) -> int | None:
    num = pd.to_numeric(value, errors="coerce")
    return int(num) if pd.notna(num) else None


def _decode(symbol: str) -> tuple[str | None, date | None, str | None, float | None]:
    """Decode a Convex option symbol (``.NVDA260619C230`` -> NVDA / date / C / 230)."""
    m = _CONTRACT_RE.match(str(symbol).strip())
    if not m:
        return None, None, None, None
    root, ymd, cp, strike = m.groups()
    try:
        expiry = datetime.strptime(ymd, "%y%m%d").date()
    except ValueError:
        expiry = None
    return root.upper(), expiry, cp.upper(), float(strike)


def _norm_side(value: object) -> str:
    side = str(value).strip().lower()
    return side if side in {"buy", "sell", "mid"} else "unknown"


def _norm_cp(value: object) -> str | None:
    c = str(value).strip().upper()[:1]
    return c if c in {"C", "P"} else None


def _index_floor(root: str, base: float) -> float:
    """Index premium floor: full for SPX/SPXW, lower for the ETFs (SPY/QQQ)."""
    return base * 0.4 if root in _INDEX_ETF else base


def _is_financing(cp: str | None, delta: float | None, dte: int | None) -> bool:
    """Deep-ITM option (box / synthetic / financing leg) or long-dated high-delta LEAP.

    Covers BOTH sides deliberately. A box spread is a deep-ITM CALL *and* a deep-ITM
    PUT on the same expiry; the original call-only gate tagged half of it, which left
    the surviving put leg looking like genuine one-sided put flow -- i.e. it read as
    bearish accumulation when it is pure interest-rate financing. Delta is signed, so
    the |delta| test is symmetric across cp.

    2026-11-21: a SHORT-dated |delta| 0.85-0.97 option is real flow, not financing - the
    13,113 Nov 20 7,500P sold 11/17 at $167.80 (~$220M, delta -0.87, 3 days left) was tagged
    financing and dropped from the big-trades read. Financing now = |delta| >= 0.97 (box /
    synthetic legs, any expiry), >= 0.85 with >= 30 days, or >= 0.70 with >= 365 days.
    """
    if cp not in ("C", "P") or delta is None or dte is None:
        return False
    ad = abs(delta)
    return ad >= 0.97 or (ad >= 0.85 and dte >= 30) or (ad >= 0.70 and dte >= 365)


def _row_record(
    row: pd.Series, *, captured_at: datetime, trade_date: date, min_premium: float,
    exclude: frozenset[str] = frozenset(),
    index_roots: frozenset[str] = frozenset(), index_base_premium: float = 250_000.0,
    spx_tape_premium: float | None = None, etf_premium: float | None = None,
) -> dict | None:
    """Build one ``tas_prints`` row from a tape row, or None if it's dropped."""
    price = _f(row.get("price"))
    size = _i(row.get("size"))
    if price is None or size is None or size <= 0:
        return None
    notional = price * size * 100.0
    if notional < min_premium:
        return None

    # Prefer the vendor's decoded columns; fall back to parsing the raw symbol.
    raw = row.get("symbol")
    raw = str(raw) if pd.notna(raw) else None
    root = row.get("root")
    root = str(root) if pd.notna(root) else None
    cp = _norm_cp(row.get("cp") if pd.notna(row.get("cp")) else row.get("opt_kind"))
    strike = _f(row.get("strike"))
    expiry = row.get("expiry") if pd.notna(row.get("expiry")) else row.get("expiration")
    expiry = pd.to_datetime(expiry, errors="coerce")
    expiry_d = expiry.date() if pd.notna(expiry) else None
    if (root is None or strike is None or cp is None or expiry_d is None) and raw is not None:
        d_root, d_exp, d_cp, d_strike = _decode(raw)
        root = root or d_root
        cp = cp or d_cp
        strike = strike if strike is not None else d_strike
        expiry_d = expiry_d or d_exp
    if raw is None and root is not None and expiry_d is not None and cp is not None:
        raw = f".{root}{expiry_d:%y%m%d}{cp}{strike:g}"
    if raw is None:
        return None

    ru = root.upper() if root else None
    is_index = ru is not None and ru in index_roots
    # Excluded roots are dropped UNLESS they are a big index print (un-excluded here).
    if ru is not None and ru in exclude:
        floor = _index_floor(ru, index_base_premium)
        if spx_tape_premium is not None and ru in _SPX_TAPE:
            floor = min(floor, spx_tape_premium)
        if etf_premium is not None and ru in _ETF_TAPE:
            floor = min(floor, etf_premium)
        if not (is_index and notional >= floor):
            return None  # small index / other high-volume root covered by other jobs
    source = _SOURCE_INDEX if (is_index and ru in exclude) else _SOURCE

    ts = pd.to_datetime(row.get("time"), errors="coerce")
    if pd.notna(ts) and ts.tzinfo is not None:   # 2026-11-19: store naive EASTERN (was the UTC wall clock)
        ts = ts.tz_convert("America/New_York").tz_localize(None)
    ts_dt = ts.to_pydatetime() if pd.notna(ts) else captured_at

    delta = _f(row.get("delta"))
    dte = (expiry_d - trade_date).days if expiry_d is not None else None
    cond = row.get("exchange_sale_conditions")
    cond = str(cond).strip() if pd.notna(cond) else None

    return {
        "captured_at": captured_at,
        "ts": ts_dt,
        "trade_date": trade_date,
        "symbol": str(raw),
        "root": root,
        "expiry": expiry_d,
        "strike": strike,
        "cp": cp,
        "side": _norm_side(
            row.get("side") if pd.notna(row.get("side")) else row.get("aggressor_side")
        ),
        "price": price,
        "size": size,
        "notional": round(notional, 2),
        "spot": _f(row.get("spot")),
        "delta": delta,
        "gamma": _f(row.get("gamma")),
        "vega": _f(row.get("vega")),
        "theta": _f(row.get("theta")),
        "iv": _f(row.get("iv") if pd.notna(row.get("iv")) else row.get("volatility")),
        "condition": cond,
        "is_sweep": bool(cond in _SWEEP_CODES),
        "is_block": bool((cond in _BLOCK_CODES) or (size >= _BLOCK_MIN_SIZE)),
        "is_financing": _is_financing(cp, delta, dte),
        "leg_group": None,  # filled by _assign_leg_groups over the whole poll
        "quote_loc": quote_loc(price, _f(row.get("bid_price")), _f(row.get("ask_price"))),
        "bid": _f(row.get("bid_price")),   # 2026-12-19: keep the quote at the print (package mid, any strike)
        "ask": _f(row.get("ask_price")),
        "spread_leg": _flag(row.get("spread_leg")),
        "source": source,
    }


_LEG_MAX = 4                                # more legs than this in 2 s = separate trades glued together
_LEG_RATIOS = frozenset({1.0, 2.0, 3.0})    # size ratios a real structure uses (1:1, 1:2, 1:3)


def _plausible_structure(sizes: list) -> bool:
    """2026-11-19 (D13): a time-window cluster counts as one structure only if it has 2-4 legs and
    the sizes fit 1:1 / 1:2 / 1:3. Measured 11/18: 78% of 2-s clusters failed this (mixed sizes or
    5+ legs = unrelated trades on a busy root). Vendor-flagged spread legs never go through this."""
    if not 2 <= len(sizes) <= _LEG_MAX:
        return False
    vals = sorted(float(x) for x in sizes if x)
    if len(vals) != len(sizes):
        return False
    return {round(v / vals[0], 6) for v in vals} <= _LEG_RATIOS


# 2026-11-20: one index trades under several roots (SPX monthly/AM, SPXW weekly/PM, SPXO Wed AM).
# A roll across them (11/19: Nov 27 SPXW 6975/7000 -> Jan 15 SPX 6775/6800, 4 legs ~100 ms apart)
# was split by root, so legs are matched on the root FAMILY.
_ROOT_FAMILY = {"SPXW": "SPX", "SPXO": "SPX", "NDXP": "NDX", "RUTW": "RUT"}
_VENDOR_GAP_S = 0.5                         # vendor-flagged legs of one order print within this gap


def _family(root: str | None) -> str:
    r = (root or "").upper()
    return _ROOT_FAMILY.get(r, r)


def _assign_leg_groups(recs: list[dict], window_s: float = _LEG_WINDOW_S) -> None:
    """Tag size-matched, same-root, near-simultaneous legs with a shared group id.

    A structure (vertical / fly / calendar / roll) prints its legs within the
    same instant; both land in one poll. Singletons keep ``leg_group=None``.
    2026-11-04: prints the VENDOR flags as ``spread_leg`` are grouped first, by
    (root family, prints chained <= 0.5 s apart) - no size
    guessing; the time-window heuristic below only
    handles the rest, and only keeps a cluster that looks like one structure (``_plausible_structure``).
    """
    vend = sorted((i for i, r in enumerate(recs) if r.get("spread_leg")),
                  key=lambda i: (_family(recs[i]["root"]), recs[i]["ts"]))
    vgroups: list[list[int]] = []
    for i in vend:
        last = vgroups[-1][-1] if vgroups else None
        if last is not None and _family(recs[i]["root"]) == _family(recs[last]["root"]) \
                and abs((recs[i]["ts"] - recs[last]["ts"]).total_seconds()) <= _VENDOR_GAP_S:
            vgroups[-1].append(i)
        else:
            vgroups.append([i])
    taken: set[int] = set()
    for idx in vgroups:
        if len(idx) >= 2:
            gid = uuid.uuid4().hex[:24]
            for i in idx:
                recs[i]["leg_group"] = gid
            taken.update(idx)
    recs_free = [i for i in range(len(recs)) if i not in taken]
    order = sorted(recs_free, key=lambda i: (_family(recs[i]["root"]), recs[i]["ts"]))
    cluster: list[int] = []

    def flush(c: list[int]) -> None:
        if len(c) >= 2 and _plausible_structure([recs[i].get("size") for i in c]):
            gid = uuid.uuid4().hex[:24]
            for i in c:
                recs[i]["leg_group"] = gid

    for i in order:
        r = recs[i]
        if cluster and _family(r["root"]) == _family(recs[cluster[-1]]["root"]) \
                and abs((r["ts"] - recs[cluster[-1]]["ts"]).total_seconds()) <= window_s:
            cluster.append(i)
        else:
            flush(cluster)
            cluster = [i]
    flush(cluster)


def _records(
    df: pd.DataFrame, *, captured_at: datetime, trade_date: date, min_premium: float,
    exclude: frozenset[str] = frozenset(),
    index_roots: frozenset[str] = frozenset(), index_base_premium: float = 250_000.0,
    spx_tape_premium: float | None = None,
) -> list[dict]:
    out: list[dict] = []
    for _, row in df.iterrows():
        rec = _row_record(
            row, captured_at=captured_at, trade_date=trade_date, min_premium=min(min_premium, spx_tape_premium or min_premium),
            exclude=exclude, index_roots=index_roots, index_base_premium=index_base_premium,
            spx_tape_premium=spx_tape_premium, etf_premium=min_premium,
        )
        if rec is not None and rec["notional"] < min_premium and (rec["root"] or "").upper() not in _SPX_TAPE:
            rec = None      # the lower SPX floor never lets a single-name print under the market-wide floor
        if rec is not None:
            out.append(rec)
    _assign_leg_groups(out)
    return out


def run(
    session: Session,
    source: OptionsDataSource,
    *,
    settings: Settings | None = None,
    min_premium: float | None = None,
    limit: int | None = None,
    force: bool = False,
) -> str | None:
    """Capture one poll of the market-wide tape into ``tas_prints`` (idempotent).

    ``min_premium`` / ``limit`` default to ``Settings.TAS_MIN_PREMIUM`` /
    ``Settings.TAS_LIMIT`` (both overridable via ``.env``) when not passed. Big
    index prints above ``Settings.TAS_INDEX_MIN_PREMIUM`` are un-excluded and
    stored as ``source='convex_index'``.
    """
    settings = settings or get_settings()
    min_premium = settings.TAS_MIN_PREMIUM if min_premium is None else min_premium
    limit = settings.TAS_LIMIT if limit is None else limit
    exclude = frozenset(
        r.strip().upper() for r in str(settings.TAS_EXCLUDE_ROOTS).split(",") if r.strip()
    )
    index_roots = frozenset(settings.index_roots) | {"SPXW"}
    index_base = float(getattr(settings, "TAS_INDEX_MIN_PREMIUM", 250_000.0))
    spx_tape = getattr(settings, "TAS_SPX_TAPE_MIN_PREMIUM", None)
    spx_tape = float(spx_tape) if spx_tape else None
    correlation_id = uuid.uuid4().hex
    bound = log.bind(correlation_id=correlation_id, job="tas_capture")

    now = eastern_now()
    # 2026-11-19 (A1b): capture every tape session (gth / pre / rth / post / curb), not RTH only.
    sess_now = tape_session(now.replace(tzinfo=None))
    if not force and sess_now is None:
        bound.info("tas_capture.skipped_off_hours", now=now.isoformat())
        return
    session_day = session_trade_date(now.replace(tzinfo=None))

    try:
        # orderby="time" = the chronological tape (every $25k+ print as it prints);
        # the default "value" would only ever return the premium leaderboard.
        df = source.time_and_sales(None, limit=limit, orderby="time")
    except TradingIntelError as exc:
        bound.warning("tas_capture.fetch_failed", error=str(exc))
        _LAST_ERROR[0] = str(exc)
        return "fetch_failed"      # the daemon backs off on this (2026-11-05)
    if df is None or df.empty:
        bound.warning("tas_capture.empty_tape")
        return

    # After-hours / pre-open the tape returns zeroed trade fields; don't store noise.
    prem = pd.to_numeric(df.get("price"), errors="coerce") * pd.to_numeric(
        df.get("size"), errors="coerce"
    )
    if prem is None or float(prem.fillna(0).abs().sum()) <= 0:
        bound.warning("tas_capture.zeroed_tape", rows=int(len(df)))
        return

    # Whales vs crowd (2026-11-13, #97): every SPX/SPXW print, any size, summed per minute.
    if getattr(settings, "TAS_CROWD_AGG", False):
        try:
            from trading_intel.scheduler.jobs import tas_crowd_agg
            n_crowd = tas_crowd_agg.capture(session, df, trade_date=session_day,
                                            whale_min=int(getattr(settings, "TAS_WHALE_MIN_SIZE", 20)))
            bound.info("tas_capture.crowd", rows=n_crowd)
        except Exception as exc:  # the raw capture below must never fail because of the summary
            session.rollback()
            bound.warning("tas_capture.crowd_failed", error=str(exc))

    # Unusual contracts (2026-12-05, MOD case): every single-stock print, any size, counted per contract in memory;
    # contracts >= 100 lots, >= 3x their open interest and >= 5% of the name's normal day go to tas_unusual_contract.
    if getattr(settings, "TAS_UNUSUAL", False):
        try:
            from trading_intel.flow import unusual_contracts
            n_unusual = unusual_contracts.capture(session, df, trade_date=session_day)
            if n_unusual:
                bound.info("tas_capture.unusual", rows=n_unusual)
        except Exception as exc:  # the raw capture below must never fail because of the scan
            session.rollback()
            bound.warning("tas_capture.unusual_failed", error=str(exc))

    # Gap check (2026-11-05): the pull is the newest `limit` prints. If its OLDEST print is newer than the
    # previous poll's NEWEST, the seconds in between were never seen -> logged as tas_capture.gap.
    tsr = pd.to_datetime(df.get("time"), errors="coerce").dropna()
    if len(tsr):
        t_old, t_new = tsr.min(), tsr.max()
        prev = _LAST_TS[0]
        if prev is not None and t_old > prev:
            bound.warning("tas_capture.gap", missed_s=round((t_old - prev).total_seconds(), 1),
                          span_s=round((t_new - t_old).total_seconds(), 1), polled=int(len(df)))
        _LAST_TS[0] = t_new if prev is None else max(prev, t_new)
        bound.info("tas_capture.span", span_s=round((t_new - t_old).total_seconds(), 1), polled=int(len(df)))

    captured_at = now.replace(microsecond=0)
    records = _records(
        df, captured_at=captured_at, trade_date=session_day, min_premium=min_premium,
        exclude=exclude, index_roots=index_roots, index_base_premium=index_base,
        spx_tape_premium=spx_tape,
    )
    for rec in records:  # session + session day from each print's own time
        ts = rec.get("ts")
        if isinstance(ts, datetime):
            rec["session"] = tape_session(ts) or sess_now
            rec["trade_date"] = session_trade_date(ts)
        else:
            rec["session"] = sess_now
    if not records:
        bound.info("tas_capture.no_qualifying_prints", polled=int(len(df)))
        return

    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    _insert = sqlite_insert if dialect == "sqlite" else pg_insert
    for start in range(0, len(records), _INSERT_BATCH):
        batch = records[start : start + _INSERT_BATCH]
        stmt = _insert(TasPrint).values(batch).on_conflict_do_nothing(index_elements=_UQ_COLS)
        session.execute(stmt)
    session.commit()
    idx_kept = sum(1 for r in records if r["source"] == _SOURCE_INDEX)
    by_sess: dict[str, int] = {}
    for r in records:
        by_sess[r.get("session") or "?"] = by_sess.get(r.get("session") or "?", 0) + 1
    newest = max((r["ts"] for r in records if isinstance(r.get("ts"), datetime)), default=None)
    bound.info("tas_capture.done", polled=int(len(df)), kept=len(records), index_kept=idx_kept,
               session=sess_now, by_session=by_sess, newest=str(newest) if newest else None)
    return "done"   # 2026-11-19: the daemon's no-prints alarm counts these


def main() -> None:
    """Manual entrypoint: wire Settings -> session -> ConvexClient, run once (forced)."""
    from trading_intel.clients.convex import ConvexClient
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    source = ConvexClient(settings)
    session_factory = make_session_factory(settings)
    with session_factory() as session:
        run(session, source, settings=settings, force=True)


if __name__ == "__main__":
    main()
