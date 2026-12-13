"""Minute chain bank (2026-11-25): the Convex minute pull into the database (greeks_chain, source 'convex_min').

Mithil 11/20: "everything has to go through this [database]"; 11/24 plan item 2: the minute snapshot goes into the
database so history builds past the ~20 days of minute-log files (the Skew tab's "normal for this minute" needs 30).

What is filed (rule 1: greeks_chain is THE per-contract snapshot table - no new table):
  * every minute: SPX / SPY / QQQ, today's PM expiry, the minute-log window (+-20 strikes around price)
  * every 30 minutes (10:00, 10:30 ... 16:00, plus the first full minute 09:31): the WHOLE pull -
    every listed expiry in it (0-36 days) and every strike in it (+-4.2%)
  Per contract: OI, day volume, the vendor's buy / sell volume split, bid / ask, vendor IV, delta, gamma, theta,
  vega, vanna, charm, the vendor's OI-based exposures, the underlying price. ts = the pull's own Eastern minute.
Size: ~250k rows a day (~60 MB) - see docs/db_dictionary.md. Zero extra Convex calls (reads the decoded pull).

Runs inside cvx_live.py (cvxmap-write) on a background thread with a 3-deep queue: a slow or down database
never slows the minute log or live.json; a full queue drops that minute and logs it. Off switch: CHAIN_MIN_BANK=0.
Re-runnable: ON CONFLICT DO NOTHING on the greeks_chain natural key.
2026-12-13 retry file: a minute that is dropped (queue full) or whose write fails is written to
data/chain_bank_spool/<YYYYMMDD_HHMM>.ndjson.gz instead of being lost; after every good write the worker files the
oldest spooled minute and deletes its file (ON CONFLICT DO NOTHING makes a repeat harmless).
"""
import datetime
import glob
import gzip
import json
import os
import queue
import re
import threading

SOURCE = "convex_min"
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
HALF_WIN = 20
_ROOT_RE = re.compile(r"^\.([A-Z]+)\d")
_Q = queue.Queue(maxsize=3)
_STATE = {"thread": None, "engine": None, "log": print, "dropped": 0, "spooled": 0}
SPOOL = os.path.join(os.environ.get("DASH_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"),
                     "chain_bank_spool")
_DT_KEYS = ("ts", "ingested_at")


def spool(rows, spool_dir=None):
    """Keep a minute that could not be filed (retry file). Returns the file written or None."""
    if not rows:
        return None
    d = spool_dir or SPOOL
    try:
        os.makedirs(d, exist_ok=True)
        ts = rows[0].get("ts")
        name = os.path.join(d, "%s_%d.ndjson.gz" % (ts.strftime("%Y%m%d_%H%M") if ts else "x", os.getpid()))
        with gzip.open(name, "at", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}))
                fh.write("\n")
        _STATE["spooled"] += 1
        return name
    except Exception as exc:
        _STATE["log"]("chain bank spool failed: %s" % str(exc)[:120])
        return None


def read_spool(path):
    out = []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            for k in _DT_KEYS:
                if r.get(k):
                    r[k] = datetime.datetime.fromisoformat(r[k])
            if r.get("expiry"):
                r["expiry"] = datetime.date.fromisoformat(r["expiry"])
            out.append(r)
    return out


def drain_spool(engine, spool_dir=None, max_files=1):
    """File the oldest spooled minutes (after a good write). Returns rows filed."""
    n = 0
    for path in sorted(glob.glob(os.path.join(spool_dir or SPOOL, "*.ndjson.gz")))[:max_files]:
        rows = read_spool(path)
        n += write_rows(engine, rows)
        os.remove(path)
        _STATE["log"]("chain bank: filed spooled minute %s (%d rows)" % (os.path.basename(path), len(rows)))
    return n


def enabled():
    return os.environ.get("CHAIN_MIN_BANK", "1") not in ("0", "false", "no", "off")


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def _int(x):
    v = _num(x)
    return int(round(v)) if v is not None else None


def is_full_minute(minute):
    """The whole pull is banked at 09:31 and on every :00 / :30 from 10:00 to 16:00."""
    return minute == 9 * 60 + 31 or (600 <= minute <= 960 and minute % 30 == 0)


def rows_for(dec, ts, exp_date, today, full, now=None):
    """Decoded pull -> greeks_chain rows. exp_date(head) -> 'YYYY-MM-DD' (cvx_live.exp_date)."""
    now = now or ts
    out = []
    for sym in ("SPX", "SPY", "QQQ"):
        d = dec.get(sym)
        if not d or not d.get("exps"):
            continue
        spot = _num(d.get("spot"))
        if not spot:
            continue
        step = STEP[sym]
        centre = round(spot / step) * step
        lo, hi = centre - HALF_WIN * step, centre + HALF_WIN * step
        kinds = d.get("kind") or ["PM"] * len(d["exps"])
        for (head, book), kind in zip(d["exps"], kinds):
            try:
                ed = datetime.date.fromisoformat(exp_date(head))
            except Exception:
                continue
            if ed < today:
                continue
            if not full and not (ed == today and kind in ("PM", "unknown")):
                continue
            for k, (c, p) in book.items():
                if not full and not (lo <= k <= hi):
                    continue
                for cp, x in (("C", c), ("P", p)):
                    m = _ROOT_RE.match(str((x or {}).get("_sym") or ""))
                    iv = _num(x.get("volatility"))
                    out.append({
                        "symbol": sym, "ts": ts, "source": SOURCE, "root": m.group(1) if m else sym,
                        "expiry": ed, "strike": float(k), "cp": cp,
                        "oi": _int(x.get("oi")), "volume": _int(x.get("volm")),
                        "vol_buy": _int(x.get("volm_buy")), "vol_sell": _int(x.get("volm_sell")),
                        "bid": _num(x.get("bid_price")), "ask": _num(x.get("ask_price")),
                        "iv": (iv / 100.0 if iv is not None and iv > 5 else iv),
                        "delta": _num(x.get("delta")), "gamma": _num(x.get("gamma")), "theta": _num(x.get("theta")),
                        "vega": _num(x.get("vega")), "vanna": _num(x.get("vanna")), "charm": _num(x.get("charm")),
                        "gxoi": _num(x.get("gxoi")), "dxoi": _num(x.get("dxoi")), "vxoi": _num(x.get("vxoi")),
                        "cxoi": _num(x.get("charmxoi")), "spot": spot, "px_close": _num(x.get("price")),
                        "ingested_at": now,
                    })
    return out


def write_rows(engine, rows, chunk=2000):
    """Insert, skipping rows already filed (natural key). Returns rows offered."""
    if not rows:
        return 0
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from trading_intel.memory.models import GreeksChain
    tbl = GreeksChain.__table__
    with engine.begin() as cx:
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            if engine.dialect.name == "postgresql":
                cx.execute(pg_insert(tbl).values(part).on_conflict_do_nothing(constraint="uq_greeks_chain_root"))
            else:                                   # tests (sqlite): plain insert-or-ignore
                cx.execute(tbl.insert().prefix_with("OR IGNORE"), part)
    return len(rows)


def _engine():
    if _STATE["engine"] is None:
        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_engine
        _STATE["engine"] = make_engine(get_settings())
    return _STATE["engine"]


def _worker():
    while True:
        rows, label = _Q.get()
        try:
            n = write_rows(_engine(), rows)
            if label:
                _STATE["log"]("chain bank %s: %d rows" % (label, n))
            try:
                drain_spool(_engine())
            except Exception as exc:
                _STATE["log"]("chain bank spool refill failed: %s" % str(exc)[:120])
        except Exception as exc:
            _STATE["log"]("chain bank write failed (%s): %s - kept in the retry file" % (label, str(exc)[:120]))
            _STATE["engine"] = None
            spool(rows)
        finally:
            _Q.task_done()


def on_idx(dec, rec_ts, exp_date, today, log=print, now=None):
    """Called by cvx_live for each new idx pull. Never raises."""
    if not enabled():
        return 0
    try:
        ts = datetime.datetime.fromisoformat(str(rec_ts)[:19])
    except Exception:
        return 0
    minute = ts.hour * 60 + ts.minute
    if minute < 9 * 60 + 31 or minute > 16 * 60 + 15:
        return 0
    full = is_full_minute(minute)
    try:
        rows = rows_for(dec, ts, exp_date, today, full, now=now)
    except Exception as exc:
        log("chain bank rows: %s" % str(exc)[:120])
        return 0
    _STATE["log"] = log
    if _STATE["thread"] is None:
        t = threading.Thread(target=_worker, name="chain_bank_min", daemon=True)
        t.start()
        _STATE["thread"] = t
    try:
        _Q.put_nowait((rows, "full %s" % ts.strftime("%H:%M") if full else ""))
    except queue.Full:
        _STATE["dropped"] += 1
        spool(rows)
        log("chain bank: queue full - minute %s kept in the retry file (%d today)" % (ts.strftime("%H:%M"), _STATE["dropped"]))
        return 0
    return len(rows)
