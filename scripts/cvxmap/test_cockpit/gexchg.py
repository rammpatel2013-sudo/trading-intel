"""TEST GB1 - building strike (2026-12-02, rule gb1-v0). Test cockpit only (port 8898); production is not touched.

Mithil 2026-12-02: TholviGex-style "max change GEX" + build / unwind, kept only if it leads price. Replay of 12/01 +
12/02 (project doc claude/gexchg-test-20261202.md): the 0DTE strike where NEW contracts pile up (gamma x new volume)
was reached more often (48% vs 33% at 3-8 pts) and held more often after the touch (65% vs 52%) than other strikes at
the same distance. Most of a volume book's "unwinding" is price moving away (gamma re-prices), not positions closing,
so every change is split into NEW CONTRACTS vs RE-PRICING.

Source: data/live.json SPX 0DTE rows (the Map's own 0DTE input: k, cOI/pOI, cV/pV, cIV/pIV, spot, T_greeks), read by a
thread in serve_cvx_test.py every 20 s - no vendor call, no second writer. Writes only under data/test/:
    gexchg_live.json           the page's feed (building strike, 1/5/15/30-min split, zero gamma, the day's trails)
    gexchg_YYYYMMDD.ndjson     one row per minute (t, s, k, new5, flip) - the nightly score reads this
    scores/gb1_scoreboard.json nightly (17:25 ET): reach / hold of the building strike vs every other strike

Rule gb1-v0 (fixed before scoring):
    gamma per contract   Black-Scholes gamma at spot, each strike's own IV (ATM IV where missing), T = T_greeks,
                         as $M of delta per 1% move per contract (same units as the cockpit's $ per 1%)
    new contracts (w)    gc_now x (cV_now - cV_w ago) + gp_now x (pV_now - pV_w ago)
    total change (w)     (gc x cV + gp x pV)_now - (same)_w ago
    re-pricing (w)       total - new
    building strike      the strike within +-25 pts of spot with the most new contracts over the last 5 minutes
    zero gamma           naive OI book (dealers long calls, short puts) re-priced on a 5-pt grid, the crossing nearest
                         spot (same maths as the get_cockpit_live tool)
Score (nightly): every minute 09:40-15:30 with 15 minutes after it; the building strike vs every other strike 3-25 pts
away. Reached = price touches it within 15 min (3-15 pts away for the reach rate). Held = after the first touch price
never goes more than 5 pts past it in the rest of the 15 min. A day passes when reach is >= 10 pts AND hold >= 8 pts
better for the building strike. Alerts only if 7 of the first 10 scored days pass.
"""
import datetime
import json
import math
import os

RULE = "gb1-v0"
WINS = (1, 5, 15, 30)
BAND = 25.0
OPEN, CLOSE = 9 * 60 + 30, 16 * 60


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _gamma(s, k, t, iv):
    """Black-Scholes gamma per 1 unit of spot (r = q = 0)."""
    if not s or not k or not t or not iv or s <= 0 or k <= 0 or t <= 0 or iv <= 0:
        return 0.0
    sd = iv * math.sqrt(t)
    d1 = (math.log(s / k) + 0.5 * sd * sd) / sd
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * s * sd)


def gamma_1pct(s, k, t, iv):
    """$M of delta per 1% move, one contract (x100 multiplier)."""
    return _gamma(s, k, t, iv) * 100.0 * s * s * 0.01 / 1e6


def zero_gamma(rows, spot, t, iv0, step):
    """Naive OI book on a 5-pt grid +-2.5%, crossing nearest spot (get_cockpit_live maths)."""
    prof = []
    lo, hi = spot * 0.975, spot * 1.025
    s = math.floor(lo / step) * step
    while s <= hi:
        g = 0.0
        for r in rows:
            k = _num(r.get("k"))
            if not k:
                continue
            civ = _num(r.get("cIV")) or iv0
            piv = _num(r.get("pIV")) or iv0
            g += (_num(r.get("cOI")) or 0) * _gamma(s, k, t, civ) - (_num(r.get("pOI")) or 0) * _gamma(s, k, t, piv)
        prof.append((s, g))
        s += step
    best = None
    for (s0, g0), (s1, g1) in zip(prof, prof[1:]):
        if g0 == 0 or g0 * g1 < 0:
            x = s0 if g0 == 0 else s0 + (s1 - s0) * (-g0) / (g1 - g0)
            if best is None or abs(x - spot) < abs(best - spot):
                best = x
    return round(best, 1) if best is not None else None


def _minute(ts):
    try:
        return int(ts[11:13]) * 60 + int(ts[14:16])
    except (TypeError, ValueError, IndexError):
        return None


def _hm(m):
    return "%d:%02d" % divmod(int(m), 60)


def read_line(k, dist, flip, spot):
    if k is None:
        return "Waiting for 5 minutes of trading."
    if abs(dist) < 3:
        s = "Price is sitting on %g, where new contracts are piling up: expect it to stick here (pin)." % k
    elif dist > 0:
        s = "New contracts are piling up at %g, %.0f pts above: expect a pull up toward %g and a stall there." % (k, dist, k)
    else:
        s = "New contracts are piling up at %g, %.0f pts below: expect a pull down toward %g and a hold there." % (k, -dist, k)
    if flip is not None and spot:
        s += " Zero gamma %s: price is %.0f pts %s it (%s)." % (
            "{:,.1f}".format(flip), abs(spot - flip), "above" if spot >= flip else "below",
            "long gamma, dips get bought" if spot >= flip else "short gamma, moves can run")
    return s


class GB1:
    """Keeps today's minute history in memory and turns it into the page feed."""

    def __init__(self):
        self.day = None
        self.hist = []      # dicts: m, ts, s, flip, v {k: (cV, pV, gc, gp)}, k (building), new5

    def frame(self, live):
        d = (live or {}).get("SPX") or {}
        rows = d.get("rows") or []
        spot = _num(d.get("spot"))
        t = _num(d.get("T_greeks"))
        iv0 = _num(d.get("iv")) or 0.0
        step = _num(d.get("step")) or 5.0
        ts = str((live or {}).get("ts") or "")
        m = _minute(ts)
        if not rows or not spot or not t or m is None:
            return None
        v = {}
        for r in rows:
            k = _num(r.get("k"))
            if not k:
                continue
            gc = gamma_1pct(spot, k, t, _num(r.get("cIV")) or iv0)
            gp = gamma_1pct(spot, k, t, _num(r.get("pIV")) or iv0)
            v[k] = (_num(r.get("cV")) or 0.0, _num(r.get("pV")) or 0.0, gc, gp)
        return {"m": m, "ts": ts, "day": ts[:10], "s": spot, "v": v, "flip": zero_gamma(rows, spot, t, iv0, step)}

    def _back(self, m):
        """Newest history entry at or before minute m."""
        for h in reversed(self.hist):
            if h["m"] <= m:
                return h
        return None

    def split(self, cur, prev, k):
        a = cur["v"].get(k)
        b = prev["v"].get(k)
        if not a or not b:
            return None
        cV, pV, gc, gp = a
        cV0, pV0, gc0, gp0 = b
        new = gc * max(0.0, cV - cV0) + gp * max(0.0, pV - pV0)
        tot = (gc * cV + gp * pV) - (gc0 * cV0 + gp0 * pV0)
        return new, tot - new

    def add(self, fr):
        """Append one minute; returns True when it was a new minute."""
        if fr is None:
            return False
        if fr["day"] != self.day:
            self.day, self.hist = fr["day"], []
        if self.hist and (fr["ts"] == self.hist[-1]["ts"] or fr["m"] <= self.hist[-1]["m"]):
            return False
        prev = self._back(fr["m"] - 5)
        fr["k"], fr["new5"] = None, None
        if prev is not None and prev is not fr:
            best = None
            for k in fr["v"]:
                if abs(k - fr["s"]) > BAND:
                    continue
                sp = self.split(fr, prev, k)
                if sp and sp[0] > 0 and (best is None or sp[0] > best[1]):
                    best = (k, sp[0])
            if best:
                fr["k"], fr["new5"] = best
        self.hist.append(fr)
        return True

    def feed(self):
        if not self.hist:
            return None
        cur = self.hist[-1]
        k = cur["k"]
        wins = []
        if k is not None:
            for w in WINS:
                prev = self._back(cur["m"] - w)
                sp = self.split(cur, prev, k) if prev is not None and prev is not cur else None
                wins.append({"w": w, "new": round(sp[0], 3) if sp else None, "rep": round(sp[1], 3) if sp else None})
        dist = round(k - cur["s"], 1) if k is not None else None
        return {"rule": RULE, "ts": cur["ts"], "day": cur["day"], "spot": cur["s"], "flip": cur["flip"],
                "k": k, "dist": dist, "new5": round(cur["new5"], 3) if cur["new5"] else None, "win": wins,
                "read": read_line(k, dist or 0.0, cur["flip"], cur["s"]), "band": BAND, "units": "$M per 1% move",
                "trail": [[h["m"], h["k"]] for h in self.hist if h["k"] is not None],
                "flip_trail": [[h["m"], h["flip"]] for h in self.hist if h["flip"] is not None]}

    def log_row(self):
        h = self.hist[-1]
        return {"t": _hm(h["m"]), "m": h["m"], "s": h["s"], "k": h["k"],
                "new5": round(h["new5"], 3) if h["new5"] else None, "flip": h["flip"]}


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, path)


def step(eng, data_dir, out_dir):
    """One poll: read live.json, add the minute if new, write the feed + day log. Returns the feed or None."""
    try:
        with open(os.path.join(data_dir, "live.json"), encoding="utf-8") as fh:
            live = json.load(fh)
    except (OSError, ValueError):
        return None
    fr = eng.frame(live)
    if fr is None or not (OPEN <= fr["m"] <= CLOSE):
        return None
    if not eng.add(fr):
        return None
    os.makedirs(out_dir, exist_ok=True)
    feed = eng.feed()
    _write_json(os.path.join(out_dir, "gexchg_live.json"), feed)
    with open(os.path.join(out_dir, "gexchg_%s.ndjson" % fr["day"].replace("-", "")), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(eng.log_row(), separators=(",", ":")) + "\n")
    return feed


# ---------------------------------------------------------------- nightly score
def score_rows(rows, step=5.0):
    """rows: [{m, s, k}] one per minute. Returns the day's reach / hold numbers and pass flag."""
    rows = sorted([r for r in rows if r.get("m") is not None and r.get("s")], key=lambda r: r["m"])
    by_m = {r["m"]: r for r in rows}
    reach = {"top": [0, 0], "oth": [0, 0]}
    hold = {"top": [0, 0], "oth": [0, 0]}
    for r in rows:
        m, s, kb = r["m"], r["s"], r.get("k")
        if kb is None or not (9 * 60 + 40 <= m <= 15 * 60 + 30):
            continue
        fut = [by_m[m + i]["s"] for i in range(1, 16) if (m + i) in by_m]
        if len(fut) < 12:
            continue
        lo_k = math.ceil((s - BAND) / step) * step
        k = lo_k
        while k <= s + BAND + 1e-9:
            d = abs(k - s)
            if d >= 3:
                g = "top" if abs(k - kb) < 1e-6 else "oth"
                up = k > s
                hit = [i for i, p in enumerate(fut) if (p >= k if up else p <= k)]
                if d <= 15:
                    reach[g][0] += 1 if hit else 0
                    reach[g][1] += 1
                if hit:
                    after = fut[hit[0]:]
                    beyond = (max(after) - k) if up else (k - min(after))
                    hold[g][0] += 1 if beyond <= 5 else 0
                    hold[g][1] += 1
            k += step

    def rate(a):
        return round(a[0] / a[1], 3) if a[1] else None

    out = {"reach_top": rate(reach["top"]), "reach_oth": rate(reach["oth"]), "n_reach_top": reach["top"][1],
           "hold_top": rate(hold["top"]), "hold_oth": rate(hold["oth"]), "n_hold_top": hold["top"][1]}
    ok = None not in (out["reach_top"], out["reach_oth"], out["hold_top"], out["hold_oth"])
    out["pass"] = bool(ok and out["reach_top"] - out["reach_oth"] >= 0.10 and out["hold_top"] - out["hold_oth"] >= 0.08)
    out["scored"] = ok
    return out


def write_scoreboard(out_dir):
    """Score every gexchg_YYYYMMDD.ndjson in data/test/ and write scores/gb1_scoreboard.json."""
    days = []
    for name in sorted(os.listdir(out_dir)):
        if not (name.startswith("gexchg_") and name.endswith(".ndjson")):
            continue
        rows = []
        with open(os.path.join(out_dir, name), encoding="utf-8") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
        sc = score_rows(rows)
        sc["day"] = name[7:15]
        days.append(sc)
    scored = [d for d in days if d["scored"]]
    first10 = scored[:10]
    passes = sum(1 for d in first10 if d["pass"])
    verdict = "pending"
    if len(first10) >= 10:
        verdict = "alerts ON" if passes >= 7 else "alerts stay OFF"
    board = {"rule": RULE, "days": days, "scored": len(scored), "passes_first10": passes, "verdict": verdict,
             "pass_rule": "reach >= 10 pts and hold >= 8 pts better than other strikes; alerts if 7 of the first 10 days pass",
             "made": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    sdir = os.path.join(out_dir, "scores")
    os.makedirs(sdir, exist_ok=True)
    _write_json(os.path.join(sdir, "gb1_scoreboard.json"), board)
    return board
