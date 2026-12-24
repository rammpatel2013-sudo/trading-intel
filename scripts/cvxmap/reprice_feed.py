"""Dealer re-price spikes from the trade tape (2026-11-25) -> data/reprice_YYYYMMDD.json.

Mithil 11/24: faster Convex polling "will hurt API" - so the Skew tab's "dealers re-priced the skew" timing comes
from the trade tape we ALREADY bank (tas_prints, every SPX trade of $5k+ with its own second and IV). Zero
vendor calls; one small read-only query a minute.

Rule rp-v0 (tested on 11/24: lit at 09:45-09:46 calls 7.5x, 09:59:40-10:00:20 5.8x, 10:45 puts 5.5x - the gexbot
spike times; 10:01-10:44 stayed under 1x):
  * s = SPX at the last trade of the bucket (2026-12-23: 10-second price for the Skew tab's short windows)
  * trades: SPXW, today's expiry, single legs (spread legs priced as a package are skipped), strike within
    30 pts of price, IV > 1%
  * each trade's re-price = |its IV - the median IV of the same contract's trades in the 2 minutes before|
  * 10-second buckets: trades, contracts, call re-price, put re-price
  * x normal = the bucket's (call + put) re-price / the median of the previous 30 minutes of buckets
    (needs 30 earlier buckets); trades x normal the same way. A spike = x >= 4.
NDX (2026-12-23, Mithil 18:13 "we can add ndx") -> data/reprice_NDX_YYYYMMDD.json, rule rp-n0: same maths on the NDXP
trades of today's expiry ($1k+ from the same tape pull, no vendor call), strikes within 0.4% of price, 30-second
buckets because NDX trades far less, and x normal needs 20 earlier buckets and never divides by less than half the
30-minute average (a thin tape has many zero buckets, and a median of zero would turn every trade into a spike).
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
SPIKE_X = 4.0         # a bucket worth storing as a spike (skew_tilt)
SIGNAL_X = 6.0        # a dot on the Skew tab, and the setup step (docs/concepts.md D22)
QUIET_MIN, BURST_MIN, FIRST_DOT = 10.0, 1.5, 585      # minutes; 585 = 9:45
_STATE = {"day": None, "last_id": 0, "rows": [], "at": None}
_NDX = {"day": None, "last_id": 0, "rows": []}
NDX_NEAR, NDX_BUCKET_S, NDX_NEED = 0.004, 30, 20      # 0.4% of price = what 30 pts is on SPX


def _med(a):
    a = sorted(a)
    return a[len(a) // 2] if a else 0.0


def compute(rows, near_pct=None, bucket_s=BUCKET_S, need=30, thin=False):
    """rows = [(epoch_s, strike, 'C'|'P', size, iv, spot)] in time order. -> list of bucket dicts."""
    base_n = BASE_N * BUCKET_S // bucket_s
    hist = {}
    B = {}
    for t, k, cp, sz, iv, spot in rows:
        if not iv or iv <= 0.01 or spot is None or abs(k - spot) > (spot * near_pct if near_pct else NEAR_PTS):
            continue
        key = (k, cp)
        L = hist.setdefault(key, [])
        while L and t - L[0][0] > LOOKBACK_S:
            L.pop(0)
        b = int(t // bucket_s)
        x = B.setdefault(b, [0, 0.0, 0.0, 0.0, None])
        x[0] += 1
        x[1] += sz or 0
        x[4] = spot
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
        lo = bisect.bisect_left(keys, b - base_n)
        prev = [B[k] for k in keys[lo:i]]
        x = B[b]
        rec = {"t": (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=b * bucket_s)).strftime("%H:%M:%S"),
               "n": x[0], "q": round(x[1]), "rc": round(x[2], 5), "rp": round(x[3], 5), "s": round(x[4], 2)}
        if len(prev) >= need:
            mr = _med([p[2] + p[3] for p in prev]) or 1e-4
            if thin:
                mr = max(mr, 0.5 * sum(p[2] + p[3] for p in prev) / len(prev), 0.002)
            mn = _med([p[0] for p in prev]) or 1
            rec["x"] = round((x[2] + x[3]) / mr, 2)
            rec["xc"] = round(x[2] / mr, 2)
            rec["xp"] = round(x[3] / mr, 2)
            rec["nx"] = round(x[0] / mn, 2)
        out.append(rec)
    return out


def dots(buckets, bucket_s, now_min=None):
    """The re-price dots (D22, 2026-12-24 moved here from the page so page, history and tests share one rule).
    A dot is set at the END of the first bucket of SIGNAL_X or more, then QUIET_MIN minutes stay quiet unless a jump twice as big
    comes. Only trades up to that second count, so a dot never moves; its size grows while the burst runs. ``now_min`` = minutes
    of the day now: a bucket still filling is left out. Minutes of the day: a = bucket start, m = dot, b = end of the burst."""
    out, g, now_s = [], None, None if now_min is None else round(now_min * 60)      # whole seconds: no rounding at the 10-minute edge
    for r in buckets:
        c, p = float(r.get("xc") or 0), float(r.get("xp") or 0)
        hh, mm, ss = (int(v) for v in r["t"].split(":"))
        a = hh * 3600 + mm * 60 + ss
        m, x = a + int(bucket_s), max(c, p)
        if m < FIRST_DOT * 60 or x < SIGNAL_X or (now_s is not None and m > now_s):
            continue
        if g is None or m - g["m"] >= QUIET_MIN * 60 or x >= 2 * g["x"]:
            side = "both" if min(c, p) >= SIGNAL_X else "c" if c >= p else "p"
            g = {"a": a, "b": m, "m": m, "c": c, "p": p, "x": x, "side": side}
            out.append(g)
        elif m - g["b"] <= BURST_MIN * 60:
            g["b"], g["c"], g["p"], g["x"] = m, max(g["c"], c), max(g["p"], p), max(g["x"], x)
    return [{**g, **{k: round(g[k] / 60, 4) for k in "abm"}} for g in out]


def _fetch(day, after_id, root="SPXW"):
    from sqlalchemy import text
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_engine
    if "engine" not in _STATE:
        _STATE["engine"] = make_engine(get_settings())
    sql = text("""SELECT id, ts, strike, cp, size, iv, spot FROM tas_prints
                  WHERE trade_date = :d AND root = :r AND expiry = :d AND id > :a
                    AND NOT COALESCE(spread_leg, false) AND iv > 0.01
                  ORDER BY id""")
    with _STATE["engine"].connect() as cx:
        return cx.execute(sql, {"d": day, "a": after_id, "r": root}).fetchall()


def _read(st, day, root):
    """Today's trades of one root so far, in time order (only the new ones are read from the database)."""
    if st["day"] != day:
        st.update(day=day, last_id=0, rows=[])
    new = _fetch(day, st["last_id"], root)
    for r in new:
        ts = r.ts                                   # naive Eastern (tas_prints rule since 2026-11-20)
        if not (datetime.time(9, 30) <= ts.time() <= datetime.time(16, 15)):
            continue
        # epoch seconds on an Eastern wall clock (labels come back as HH:MM:SS Eastern)
        ep = (ts - datetime.datetime(1970, 1, 1)).total_seconds()
        st["rows"].append((ep, float(r.strike), str(r.cp).upper()[:1], int(r.size or 0), float(r.iv),
                           float(r.spot) if r.spot is not None else None))
    if new:
        st["last_id"] = max(int(r.id) for r in new)
    st["rows"].sort(key=lambda x: x[0])
    return st["rows"]


def _save(data_dir, name, day, obj):
    p = os.path.join(data_dir, "%s_%s.json" % (name, day.strftime("%Y%m%d")))
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, p)


def run(data_dir, now):
    """now = naive Eastern datetime. Never raises to the caller (cvx_live wraps it too)."""
    day = now.date()
    head = {"day": day.isoformat(), "spike_x": SPIKE_X, "signal_x": SIGNAL_X, "asof": now.strftime("%H:%M:%S")}
    at = now.hour * 60 + now.minute + now.second / 60.0
    buckets = compute(_read(_STATE, day, "SPXW"))
    _save(data_dir, "reprice", day, {**head, "rule": "rp-v0", "bucket_s": BUCKET_S, "b": buckets,
                                      "dots": dots(buckets, BUCKET_S, at)})
    try:                                            # NDX is extra: it must never cost the SPX file
        nb = compute(_read(_NDX, day, "NDXP"), near_pct=NDX_NEAR, bucket_s=NDX_BUCKET_S, need=NDX_NEED, thin=True)
        _save(data_dir, "reprice_NDX", day, {**head, "rule": "rp-n0", "bucket_s": NDX_BUCKET_S, "b": nb,
                                              "dots": dots(nb, NDX_BUCKET_S, at)})
    except Exception as exc:
        print("reprice NDX: %s" % str(exc)[:120], flush=True)
    return len(buckets)
