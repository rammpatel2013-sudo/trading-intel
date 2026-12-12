"""flip_compare.py - created 2026-12-12 (Single Definition Plan, stage 3 shadow). OLD map vs NEW house definitions.

Mithil 12/12: "Currently MAP: OI + volume, transition zone work very well for gamma and Vanna n also flip, zero.
We tested that with volsignal data too. So make sure there will be improvement in this than worsening."

So nothing on the map changes. Each evening, after cvx_replay has replayed the page itself, this script puts the
NEW engine (trading_intel/greeks/defs.py) next to the page's OWN lines for the same day and scores both the same way.
OLD = the page's 0DTE gamma zero / vanna zeros per 2-min column, exactly as the replay read them off the page
(reports/replay/<day>/levels_<day>.ndjson) - not a re-implementation.
NEW = same inputs (0DTE OI from the first idx pull >= 09:31 + that minute's volume, each leg's own IV, the parity
forward from the minute's mids, the FRED rate curve), nearest crossing inside 3 expected moves.

Pre-registered rules (fixed BEFORE any result; change only with a dated note).
2026-12-12 13:45 (Mithil): "goal is transition or reaction zone, and pin and close prediction. As long as it's not
worse and it improves even 5 points, it's good." So the scores are those goals, in points:
  close      |gamma zero at 14:00 - close| and at 15:00 (the line as a close magnet) - median over sessions
  pin        |pin at 15:00 - close|: OLD = the page's gamma peak (gpk), NEW = max |gamma| level (D17)
  reaction   transition-zone test, p1score.flip_tests: vol below / above the line vs placebo lines +-25/+-50
             (ratio above placebo = the zone matters); and touches of the 10:00 line that held (p1score #17)
  VolSignals |line - VolSignals gamma level| at 10:00 when a level is stored (newsletter_levels VOLSIGNALS or
             research/volsignals_levels.csv: date,name,value)
  agree      |NEW - OLD| <= 1 pt on the gamma zero (share of 2-min columns 10:00-15:30) - shown, not a pass gate
  verdict    after 10+ sessions incl. one non-Friday and one big day (range >= 1.5% of spot):
             NEW passes when NO score is worse (points: worse by more than 1 pt; reaction: ratio worse by more than
             0.05, held share by more than 5 points) AND at least one point score is better by 5+ points.
             Otherwise OLD stays. Display only.

Run (NAS, chained after cvx_replay in the same DSM task "cvx replay" 22:15 - no new task):
    python scripts/cvxmap/flip_compare.py [--date YYYYMMDD] [--all]      (--all = every replayed day not done yet)
Writes reports/flip_compare/<day>.json, reports/flip_compare/history.csv and scripts/cvxmap/data/flip_compare.html
(phone-readable, all numbers in the HTML; served on the test cockpit :8898 and :8899).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import statistics as stx
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

from trading_intel.greeks import defs as D  # noqa: E402

REPLAY = REPO / "reports" / "replay"
OUT = REPO / "reports" / "flip_compare"
DATA = HERE / "data"
SYM, STEP = "SPX", 5.0
AGREE_PTS, VS_MATCH = 1.0, 10.0
RULES = "agree<=1pt; VolSignals match<=10pt at 10:00; reaction = p1score.flip_tests; verdict after 10+ sessions"


def _mm(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _near(v, S):
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        v = [x for x in v if isinstance(x, (int, float))]
        return min(v, key=lambda x: abs(x - S)) if v else None
    return float(v) if isinstance(v, (int, float)) else None


def load_old(day: dt.date) -> dict[str, dict]:
    """The page's own levels per 2-min column: {HH:MM: {S, gz, vz}}."""
    ymd = day.strftime("%Y%m%d")
    p = REPLAY / ymd / f"levels_{ymd}.ndjson"
    out = {}
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        S = r.get("S")
        if not S:
            continue
        out[r["t"]] = {"S": float(S), "gz": _near(r.get("gz"), S), "vz": _near(r.get("vz"), S),
                       "pin": _near(r.get("gpk"), S)}
    return out


def load_flow(day: dt.date) -> dict[str, dict]:
    p = DATA / f"flow_{day:%Y%m%d}.ndjson"
    per = {}
    if not p.is_file():
        return per
    for line in p.open(encoding="utf-8"):
        try:
            j = json.loads(line)
        except Exception:
            continue
        if j.get("s") == SYM and j.get("d") == day.isoformat():
            per[j["t"]] = j
    return per


def _session():
    from trading_intel.config import Settings
    from trading_intel.memory.db import make_session_factory

    return make_session_factory(Settings())()


def rate_curve(day: dt.date) -> D.RateCurve:
    try:
        with _session() as s:
            return D.load_rate_curve(s, day)
    except Exception:
        return D.LAST_RESORT


def new_levels(day: dt.date, t: str, fl: dict, oi: dict, curve: D.RateCurve) -> dict | None:
    """NEW engine at one minute on the 0DTE book (OI + that minute's cumulative volume = 'activity')."""
    asof = dt.datetime.combine(day, dt.time(*map(int, t.split(":"))))
    T = D.years_to_settlement(day, asof, "PM")
    if T is None:
        return None
    S = float(fl["x"])
    r = curve.rate(T)
    ks = fl.get("k") or []
    pairs = [(k, cm, pm) for k, cm, pm in zip(ks, fl.get("cm") or [], fl.get("pm") or []) if cm and pm]
    fw = D.parity_forward(pairs, S, r, T, band=0.01, min_pairs=3)
    K, Tv, iv, cp, w = [], [], [], [], []
    for i, k in enumerate(ks):
        co, po = oi.get("%.1f" % float(k), [0, 0])
        for side, o, v, s in (("C", co, (fl.get("cv") or [0] * len(ks))[i], (fl.get("ci") or [None] * len(ks))[i]),
                              ("P", po, (fl.get("pv") or [0] * len(ks))[i], (fl.get("pi") or [None] * len(ks))[i])):
            if not s or s <= 0:
                continue                     # no valid own IV -> no greek for that leg (D3)
            K.append(float(k)), Tv.append(T), iv.append(float(s)), cp.append(side)
            w.append(float(o or 0) + float(v or 0))
    if not K:
        return None
    n = len(K)
    book = D.Book.build(K, Tv, iv, cp, w, [fw.F] * n, [r] * n, S)
    calls = {k: v for k, v, c in zip(K, iv, cp) if c == "C"}
    puts = {k: v for k, v, c in zip(K, iv, cp) if c == "P"}
    kk = sorted(set(calls) & set(puts))
    atm = D.atm_iv_at_forward(kk, [calls[k] for k in kk], [puts[k] for k in kk], fw.F) or 0.0
    em = D.expected_move(S, atm, D.trading_sessions_between(asof, day))
    if not em > 0:
        return None
    g = D.flip_scan(book, STEP, em, "gamma")
    v = D.flip_scan(book, STEP, em, "vanna")
    pin = D.max_abs_level(book, STEP, em).get("max_abs")
    return {"S": S, "em": round(em, 2), "atm": round(atm, 4), "F_src": fw.src, "r": round(r, 5), "new_pin": pin,
            "gz": round(g.official.price, 2) if g.official else None,
            "gz_brent": round(g.official.brent, 2) if g.official and g.official.brent is not None else None,
            "gz_edge": bool(g.official.edge) if g.official else None, "g_zone": g.zone,
            "vz": round(v.official.price, 2) if v.official else None}


def vs_levels(day: dt.date) -> dict[str, float]:
    out = {}
    try:
        from sqlalchemy import text

        with _session() as s:
            for name, val in s.execute(text("SELECT name, value FROM newsletter_levels WHERE source = 'VOLSIGNALS' "
                                            "AND as_of = :d AND value IS NOT NULL"), {"d": day}).all():
                out[name] = float(val)
    except Exception:
        pass
    p = REPO / "research" / "volsignals_levels.csv"
    if p.is_file():
        for row in csv.DictReader(p.open(encoding="utf-8")):
            if row.get("date") == day.isoformat() and row.get("value"):
                out[row.get("name") or "gamma_flip"] = float(row["value"])
    return out


def compare_day(day: dt.date) -> dict | None:
    old = load_old(day)
    flow = load_flow(day)
    ymd = day.strftime("%Y%m%d")
    exf = REPLAY / ymd / "extract.json"
    if not old or not flow or not exf.is_file():
        return None
    ex = json.loads(exf.read_text(encoding="utf-8"))
    oi = ((ex.get("oi") or {}).get(SYM) or {}).get("oi") or {}
    curve = rate_curve(day)
    rows = []
    for t in sorted(old):
        if not ("09:32" <= t <= "15:58") or t not in flow:
            continue
        nl = new_levels(day, t, flow[t], oi, curve)
        if nl:
            rows.append({"t": t, "S": old[t]["S"], "old_gz": old[t]["gz"], "old_vz": old[t]["vz"],
                         "old_pin": old[t].get("pin"), **{
                "new_" + k if k in ("gz", "vz") else k: v for k, v in nl.items() if k != "S"}})
    if not rows:
        return None
    mid = [r for r in rows if "10:00" <= r["t"] <= "15:30" and r["old_gz"] is not None and r["new_gz"] is not None]
    diffs = [abs(r["new_gz"] - r["old_gz"]) for r in mid]
    agree = (sum(1 for d_ in diffs if d_ <= AGREE_PTS) / len(diffs)) if diffs else None
    import p1score

    path = p1score.path_of({t: {"x": j.get("x")} for t, j in flow.items()})
    by_m = {_mm(r["t"]): r for r in rows}

    def line(key):
        def at(m):
            best = None
            for mm_ in range(m, m - 3, -1):
                if mm_ in by_m and by_m[mm_].get(key) is not None:
                    best = by_m[mm_][key]
                    break
            return best
        return at

    react = {}
    for key in ("old_gz", "new_gz", "old_vz", "new_vz"):
        ft = p1score.flip_tests(path, line(key)) if path else None
        sp = (ft or {}).get("split") or {}
        react[key] = {"ratio": sp.get("ratio"), "placebo": (ft or {}).get("placebo_ratio_mean")}
    vs = vs_levels(day)
    vs_line = vs.get("gamma_flip") or vs.get("zero_gamma") or vs.get("flip")
    r10 = next((r for r in rows if r["t"] >= "10:00"), rows[0])
    vsd = None
    if vs_line:
        vsd = {"vs": vs_line,
               "old": None if r10["old_gz"] is None else round(abs(r10["old_gz"] - vs_line), 1),
               "new": None if r10["new_gz"] is None else round(abs(r10["new_gz"] - vs_line), 1)}
    xs = [x for _, x in path] if path else [rows[0]["S"]]
    big = (max(xs) - min(xs)) / stx.median(xs) >= 0.015 if xs else False
    close = path[-1][1] if path else None

    def at(t0, key):
        r_ = next((r for r in rows if r["t"] >= t0), None)
        return None if r_ is None else r_.get(key)

    def err(v):
        return None if (v is None or close is None) else round(abs(v - close), 1)

    closep = {"close": close,
              "old_gz_14": err(at("14:00", "old_gz")), "new_gz_14": err(at("14:00", "new_gz")),
              "old_gz_15": err(at("15:00", "old_gz")), "new_gz_15": err(at("15:00", "new_gz")),
              "old_pin_15": err(at("15:00", "old_pin")), "new_pin_15": err(at("15:00", "new_pin"))}
    held = {}
    for key in ("old_gz", "new_gz"):
        L10 = at("10:00", key)
        held[key] = p1score.score_level(path, float(L10))["result"] if (L10 is not None and path) else None
    return {"day": day.isoformat(), "weekday": day.strftime("%a"), "big_day": big, "rules": RULES,
            "rate": {"src": curve.src, "asof": str(curve.asof), "fallback": curve.fallback},
            "agree": None if agree is None else round(agree, 3),
            "gz_diff_median": round(stx.median(diffs), 2) if diffs else None,
            "gz_diff_max": round(max(diffs), 2) if diffs else None,
            "reaction": react, "volsignals": vsd, "close_pred": closep, "held": held, "rows": rows}


def _med(a):
    a = [x for x in a if x is not None]
    return stx.median(a) if a else None


def verdict(days: list[dict]) -> dict:
    """Mithil 12/12 13:45: not worse anywhere, and better by 5+ points on at least one point score."""
    n = len(days)
    if n < 10 or not any(d["weekday"] != "Fri" for d in days) or not any(d["big_day"] for d in days):
        return {"status": "collecting", "sessions": n, "scores": {},
                "text": f"{n} of 10+ sessions (need a non-Friday and a big day too). The map stays OLD."}
    sc, worse, better = {}, [], []
    for name, ko, kn in (("close at 14:00", "old_gz_14", "new_gz_14"), ("close at 15:00", "old_gz_15", "new_gz_15"),
                         ("pin at 15:00", "old_pin_15", "new_pin_15")):
        o = _med([(d.get("close_pred") or {}).get(ko) for d in days])
        nw = _med([(d.get("close_pred") or {}).get(kn) for d in days])
        sc[name] = {"old": o, "new": nw}
        if o is not None and nw is not None:
            if nw > o + 1.0:
                worse.append(name)
            elif nw <= o - 5.0:
                better.append(name)
    vo = _med([(d.get("volsignals") or {}).get("old") for d in days])
    vn = _med([(d.get("volsignals") or {}).get("new") for d in days])
    sc["VolSignals distance"] = {"old": vo, "new": vn}
    if vo is not None and vn is not None:
        if vn > vo + 1.0:
            worse.append("VolSignals distance")
        elif vn <= vo - 5.0:
            better.append("VolSignals distance")
    ro = _med([d["reaction"]["old_gz"]["ratio"] for d in days if d["reaction"]["old_gz"]["ratio"]])
    rn = _med([d["reaction"]["new_gz"]["ratio"] for d in days if d["reaction"]["new_gz"]["ratio"]])
    sc["reaction ratio"] = {"old": ro, "new": rn}
    if ro is not None and rn is not None and rn < ro - 0.05:
        worse.append("reaction ratio")

    def share(key):
        r_ = [(d.get("held") or {}).get(key) for d in days]
        t = [x for x in r_ if x in ("held", "broke")]
        return None if not t else 100.0 * sum(1 for x in t if x == "held") / len(t)
    ho, hn = share("old_gz"), share("new_gz")
    sc["held % of touches"] = {"old": ho, "new": hn}
    if ho is not None and hn is not None and hn < ho - 5.0:
        worse.append("held % of touches")
    ag = _med([d["agree"] for d in days if d["agree"] is not None])
    sc["same within 1 pt (share)"] = {"old": None, "new": ag}
    ok = not worse and bool(better)
    if ok:
        txt = "NEW is not worse anywhere and better by 5+ points on: " + ", ".join(better) + "."
    elif worse:
        txt = "NEW is worse on: " + ", ".join(worse) + " - the map stays OLD."
    else:
        txt = "NEW is not worse, but no score is better by 5+ points yet - the map stays OLD."
    return {"status": "new passes" if ok else "keep old", "sessions": n, "scores": sc, "worse": worse,
            "better": better, "text": txt}


def html(days: list[dict], v: dict) -> str:
    def f(x, d=1):
        return "–" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))
    h = ["<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
         "initial-scale=1'><title>Map: old vs new</title><style>body{background:#0b0f14;color:#e8eef5;"
         "font:18px/1.45 system-ui;margin:12px}h1{font-size:24px}.card{background:#141b24;border-radius:10px;"
         "padding:12px;margin:10px 0}.big{font-size:22px;font-weight:700}.ok{color:#5fd38d}.bad{color:#ff8a7a}"
         "small{color:#c9d5e3}</style></head><body>",
         "<h1>Map: old vs new (shadow test)</h1>",
         f"<div class='card'><div class='big {'ok' if v['status'] == 'new passes' else 'bad'}'>{v['text']}</div>"
         f"<small>{v['sessions']} sessions scored. Goal: transition / reaction zone, pin and close. NEW replaces OLD "
         "only if it is not worse anywhere and better by 5+ points on at least one score.</small>"
         + "".join(f"<div>{k}: old {f(x.get('old'))} · new {f(x.get('new'))}</div>" for k, x in (v.get("scores") or {}).items())
         + "</div>"]
    for d in sorted(days, key=lambda x: x["day"], reverse=True)[:15]:
        vs = d.get("volsignals")
        ro, rn = d["reaction"]["old_gz"], d["reaction"]["new_gz"]
        h.append(f"<div class='card'><b>{d['day']} {d['weekday']}{' · big day' if d['big_day'] else ''}</b><br>"
                 f"Gamma zero same within 1 pt: <b>{f(None if d['agree'] is None else 100 * d['agree'], 0)}%</b> of "
                 f"columns (median gap {f(d['gz_diff_median'])} pts, worst {f(d['gz_diff_max'])})<br>"
                 f"Reaction (vol below / above the line, placebo {f(ro['placebo'], 2)}): old {f(ro['ratio'], 2)} · "
                 f"new {f(rn['ratio'], 2)}<br>"
                 + (lambda c: f"Close {f(c.get('close'), 0)} - gamma zero at 15:00 off by: old {f(c.get('old_gz_15'))} · "
                              f"new {f(c.get('new_gz_15'))} pts · pin at 15:00 off by: old {f(c.get('old_pin_15'))} · "
                              f"new {f(c.get('new_pin_15'))} pts<br>")(d.get("close_pred") or {})
                 + (f"VolSignals {f(vs['vs'], 0)}: old {f(vs['old'])} pts away · new {f(vs['new'])} pts away"
                    if vs else "VolSignals level: none stored for this day")
                 + (f"<br><small>rate {d['rate']['src']} {d['rate']['asof']}{' (last stored)' if d['rate']['fallback'] else ''}</small>")
                 + "</div>")
    h.append("<div class='card'><small>OLD = the page's own lines from the nightly replay. NEW = the house "
             "definitions (parity forward, each leg's own IV, FRED rate, nearest crossing inside 3 expected moves). "
             "Display only, not a trade signal.</small></div></body></html>")
    return "".join(h)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.all:
        todo = [dt.datetime.strptime(p.name, "%Y%m%d").date() for p in sorted(REPLAY.glob("2*")) if p.is_dir()]
        todo = [d for d in todo if not (OUT / f"{d:%Y%m%d}.json").is_file()]
    else:
        todo = [dt.datetime.strptime(a.date, "%Y%m%d").date() if a.date else D.session_of(dt.datetime.now())]
    for d in todo:
        res = compare_day(d)
        if res:
            (OUT / f"{d:%Y%m%d}.json").write_text(json.dumps(res, separators=(",", ":")), encoding="utf-8")
            print(f"{d} agree={res['agree']} gap={res['gz_diff_median']} vs={res['volsignals']}")
        else:
            print(f"{d} skipped (no replay levels / flow / extract)")
    days = []
    for p in sorted(OUT.glob("2*.json")):
        try:
            days.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            pass
    v = verdict(days)
    with (OUT / "history.csv").open("w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["day", "weekday", "big_day", "agree", "gz_diff_median", "react_old", "react_new", "vs_old", "vs_new"])
        for d in days:
            vs = d.get("volsignals") or {}
            wr.writerow([d["day"], d["weekday"], d["big_day"], d["agree"], d["gz_diff_median"],
                         d["reaction"]["old_gz"]["ratio"], d["reaction"]["new_gz"]["ratio"], vs.get("old"), vs.get("new")])
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "flip_compare.html").write_text(html(days, v), encoding="utf-8")
    print("verdict:", v["status"], v["text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
