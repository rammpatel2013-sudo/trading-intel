"""Dealer re-price spikes from the trade tape (2026-11-25) -> data/reprice_YYYYMMDD.json.

Mithil 11/24: faster Convex polling "will hurt API" - so the Skew tab's "dealers re-priced the skew" timing comes
from the trade tape we ALREADY bank (tas_prints, every SPX trade of $5k+ with its own second and IV). Zero
vendor calls; one small read-only query a minute.

Rule rp-v0 (tested on 11/24: lit at 09:45-09:46 calls 7.5x, 09:59:40-10:00:20 5.8x, 10:45 puts 5.5x - the gexbot
spike times; 10:01-10:44 stayed under 1x):
  * trades: SPXW, today's expiry, single legs (spread legs priced as a package are skipped), strike within
    30 pts of price, IV > 1%
  * each trade's re-price = |its IV - the median IV of the same contract's trades in the 2 minutes before|
  * 10-second buckets: trades, contracts, call re-price, put re-price
  * x normal = the bucket's (call + put) re-price / the median of the previous 30 minutes of buckets
    (needs 30 earlier buckets); trades x normal the same way. A spike = x >= 4.
Written by cvx_live.py (cvxmap-write) once a minute, fully guarded; the page reads it only while the Skew tab's
new view is on.
"""
import bisect
import datetime
import json
import os

NEAR_PTS = 30.0
LOOKBACK_S = 120
BUCKET_S = 10
BASE_N = 180          # 30 minutes of 10-second buckets
SPIKE_X = 4.0
_STATE = {"day": None, "last_id": 0, "rows": [], "at": None}


def _med(a):
    a = sorted(a)
    return a[len(a) // 2] if a else 0.0


def compute(rows):
    """rows = [(epoch_s, strike, 'C'|'P', size, iv, spot)] in time order. -> list of bucket dicts."""
    hist = {}
    B = {}
    for t, k, cp, sz, iv, spot in rows:
        if not iv or iv <= 0.01 or spot is None or abs(k - spot) > NEAR_PTS:
            continue
        key = (k, cp)
        L = hist.setdefault(key, [])
        while L and t - L[0][0] > LOOKBACK_S:
            L.pop(0)
        b = int(t // BUCKET_S)
        x = B.setdefault(b, [0, 0.0, 0.0, 0.0])
        x[0] += 1
        x[1] += sz or 0
        if len(L) >= 2:
            d = abs(iv - _med([v for _, v in L]))
            if cp == "C":
                x[2] += d
            else:
                x[3] += d
        L.append((t, iv))
    keys = sorted(B)
    out = []
    for i, b in enumerate(keys):
        lo = bisect.bisect_left(keys, b - BASE_N)
        prev = [B[k] for k in keys[lo:i]]
        x = B[b]
        rec = {"t": (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=b * BUCKET_S)).strftime("%H:%M:%S"),
               "n": x[0], "q": round(x[1]), "rc": round(x[2], 5), "rp": round(x[3], 5)}
        if len(prev) >= 30:
            mr = _med([p[2] + p[3] for p in prev]) or 1e-4
            mn = _med([p[0] for p in prev]) or 1
            rec["x"] = round((x[2] + x[3]) / mr, 2)
            rec["xc"] = round(x[2] / mr, 2)
            rec["xp"] = round(x[3] / mr, 2)
            rec["nx"] = round(x[0] / mn, 2)
        out.append(rec)
    return out


def _fetch(day, after_id):
    from sqlalchemy import text
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_engine
    if "engine" not in _STATE:
        _STATE["engine"] = make_engine(get_settings())
    sql = text("""SELECT id, ts, strike, cp, size, iv, spot FROM tas_prints
                  WHERE trade_date = :d AND root = 'SPXW' AND expiry = :d AND id > :a
                    AND NOT COALESCE(spread_leg, false) AND iv > 0.01
                  ORDER BY id""")
    with _STATE["engine"].connect() as cx:
        return cx.execute(sql, {"d": day, "a": after_id}).fetchall()


def run(data_dir, now):
    """now = naive Eastern datetime. Never raises to the caller (cvx_live wraps it too)."""
    day = now.date()
    if _STATE["day"] != day:
        _STATE.update(day=day, last_id=0, rows=[])
    new = _fetch(day, _STATE["last_id"])
    for r in new:
        ts = r.ts                                   # naive Eastern (tas_prints rule since 2026-11-20)
        if not (datetime.time(9, 30) <= ts.time() <= datetime.time(16, 15)):
            continue
        # epoch seconds on an Eastern wall clock (labels come back as HH:MM:SS Eastern)
        ep = (ts - datetime.datetime(1970, 1, 1)).total_seconds()
        _STATE["rows"].append((ep, float(r.strike), str(r.cp).upper()[:1], int(r.size or 0), float(r.iv),
                               float(r.spot) if r.spot is not None else None))
    if new:
        _STATE["last_id"] = max(int(r.id) for r in new)
    _STATE["rows"].sort(key=lambda x: x[0])
    buckets = compute(_STATE["rows"])
    obj = {"day": day.isoformat(), "rule": "rp-v0", "spike_x": SPIKE_X, "bucket_s": BUCKET_S,
           "asof": now.strftime("%H:%M:%S"), "b": buckets}
    p = os.path.join(data_dir, "reprice_%s.json" % day.strftime("%Y%m%d"))
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, p)
    return len(buckets)
