"""
Goal board for the TEST cockpit (2026-12-12). ONE nightly table that judges every test candidate on Mithil's goals only
(12/12 13:45: "goal is transition or reaction zone, and pin and close prediction. As long as it's not worse and it
improves even 5 points, it's good").

Inputs (all already on the NAS, no vendor calls):
  data/test/replay/readouts_YYYYMMDD.jsonl   replay_readouts.py: the test page's own read-outs, every 15 min, per config
  data/flow_YYYYMMDD.ndjson                  the production minute log (SPX price path)
  reports/flip_compare/YYYYMMDD.json         flip_compare.py: OLD page lines vs the NEW house definitions
  reports/replay/YYYYMMDD/p1.json            rail_score.py: the short-strike marker sm-v0 vs the straddle rails

Candidates (rules goal-v1, fixed 2026-12-12 before any result):
  smile_path  config smp (SG shadow + E2 smooth beta)      vs production = off|S (Smile ON, the view Mithil uses)
  real_charm  config d4                                     vs off|S, judged on the charm zero line
  zero_line   vanna + charm zero lines of production off|S  vs the placebo levels (round 25s within 1%, open, prior H/L)
  test_all    config test (everything the TEST switch turns on) vs off|S
  new_defs    flip_compare.verdict() (its own copy of the same rule)
  short_strikes  sm-v0 held % vs our own straddle rail (descriptive; it has no old version to beat)

Scores (same for every candidate):
  reaction   held % of resolved first touches, score_test.py S2 rules (touch = within 2 pts; held = 10 pts back out
             the approach side; broke = 3 one-minute prices 5+ pts through; 60-minute windows). Needs 20+ resolved.
  close      |gamma-zero close forecast at 14:00 - 16:00 close| and the same at 15:00, median over days (points)
  pin        |close-pin level the page shows at 15:00 - close| (P3 cp-v0; "nopin" falls back to the zero line), median
Verdict: needs 10+ scored sessions incl. a non-Friday and a big day (range >= 1.5%). WORSE = a point score more than
1 pt bigger, or held % more than 5 pts lower. BETTER = a point score 5+ pts smaller, or held % 5+ pts higher.
WIN = nothing worse and at least one better. Stale slots (live.json did not move) are skipped.

    python goal_board.py              -> data/test/scores/goal_board.json + data/test/board.html (+ Telegram line)
    python goal_board.py --no-push    (no Telegram)
"""
import argparse, datetime as dt, glob, json, os, statistics as stx, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import score_test as S   # noqa: E402

DATA = HERE.parent / "data"
REPO = HERE.parents[2]
RULES = "goal-v1"
BASE = "off|S"
MIN_SESSIONS, MIN_TOUCHES = 10, 20


def _med(a):
    a = [x for x in a if x is not None]
    return round(stx.median(a), 1) if a else None


def _err(v, close):
    return None if (v is None or close is None) else abs(v - close)


def load_replay(data=DATA):
    days = {}
    for p in sorted(glob.glob(str(data / "test" / "replay" / "readouts_*.jsonl"))):
        rows = []
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("cfgs") and not r.get("stale"):
                rows.append(r)
        if rows:
            days[rows[0]["date"]] = sorted(rows, key=lambda r: r["t"])
    return days


def day_scores(rows, px):
    """per config: reaction counts (gamma zones, zero-line zones), close errors at 14:00 / 15:00, pin error at 15:00"""
    close_min = rows[0].get("session_close") or 16 * 60
    close = S.close_price(px, close_min)
    out = {"close": close, "cfg": {}}
    if close is None:
        return out

    def at(hhmm):
        t = S.tmin(hhmm)
        return next((r for r in rows if r["t"] >= t - 1), None)
    r14, r15 = at("14:00"), at("15:00")
    for cfg in sorted({k for r in rows for k in r["cfgs"]}):
        acc = {"g": {"held": 0, "broke": 0}, "v": {"held": 0, "broke": 0}, "c": {"held": 0, "broke": 0}}
        for r in rows:
            c = r["cfgs"].get(cfg)
            if not c or c.get("err") or r["t"] < S.SCORE_FROM:
                continue
            groups = {"g": (c.get("zeros") or []) + (c.get("peaks") or []) + (c.get("troughs") or []),
                      "v": c.get("vzeros") or [], "c": c.get("czeros") or []}
            for g, zs in groups.items():
                for z in zs:
                    s = S.score_zone(px, r["t"], r["spot"], z["lo"], z["hi"], close_min)["status"]
                    if s in ("held", "broke"):
                        acc[g][s] += 1
        cl = lambda r: (((r or {}).get("cfgs") or {}).get(cfg) or {}).get("close") or {}
        pin15 = cl(r15).get("pin") or {}
        out["cfg"][cfg] = {"react": acc,
                           "close14": _err(cl(r14).get("pred"), close), "close15": _err(cl(r15).get("pred"), close),
                           "pin15": _err(pin15.get("lvl"), close), "pin15_kind": pin15.get("kind")}   # the level the page shows as the close pin (P3: "nopin" = it falls back to the zero line)
    # placebo levels (same as score_test S2 baseline)
    open_px = next((px[m] for m in sorted(px) if m >= S.OPEN), None)
    plain = {"held": 0, "broke": 0}
    for r in rows:
        if r["t"] < S.SCORE_FROM:
            continue
        for _k, L in S.plain_levels(r["spot"], open_px, None):
            s = S.score_zone(px, r["t"], r["spot"], L, L, close_min)["status"]
            if s in ("held", "broke"):
                plain[s] += 1
    out["plain"] = plain
    out["b30"] = any(r.get("b30_file") for r in rows)   # 2026-12-17: replay had the archived book30 (BX books scored)
    out["ab"] = any(r.get("ab_file") for r in rows)      # 2026-12-21: replay had the every-expiry OI book
    out["w0"] = any((r.get("ids") or {}).get("w0") for r in rows)   # 2026-12-22: the feed carried the strikes past 100 points
    xs = [px[m] for m in px if S.OPEN <= m <= close_min]
    out["big_day"] = bool(xs) and (max(xs) - min(xs)) / stx.median(xs) >= 0.015
    return out


def _held_pct(cnts):
    t = cnts["held"] + cnts["broke"]
    return (round(100.0 * cnts["held"] / t, 1), t) if t else (None, 0)


def _sum(days, cfg, grp):
    tot = {"held": 0, "broke": 0}
    for d in days:
        c = d["cfg"].get(cfg)
        if c:
            for k in tot:
                tot[k] += c["react"][grp][k]
    return tot


def judge(name, days, scores):
    """scores = [(label, base_value, cand_value, kind)]; kind 'pts' (lower better) or 'pct' (held %, higher better)."""
    n = len(days)
    ready = n >= MIN_SESSIONS and any(d["weekday"] != "Fri" for d in days) and any(d["big_day"] for d in days)
    worse, better = [], []
    for label, b, c, kind, extra in scores:
        if b is None or c is None:
            continue
        if kind == "pts":
            if c > b + 1.0:
                worse.append(label)
            elif c <= b - 5.0:
                better.append(label)
        else:
            if extra < MIN_TOUCHES:
                continue
            if c < b - 5.0:
                worse.append(label)
            elif c >= b + 5.0:
                better.append(label)
    if not ready:
        status = "WAITING"
        txt = f"{n} of {MIN_SESSIONS}+ sessions" + ("" if any(d['big_day'] for d in days) else ", no big day yet") + \
              ("" if any(d['weekday'] != 'Fri' for d in days) else ", no non-Friday yet")
    elif worse:
        status, txt = "LOSE", "worse on " + ", ".join(worse)
    elif better:
        status, txt = "WIN", "not worse anywhere, better by 5+ on " + ", ".join(better)
    else:
        status, txt = "NO GAIN", "not worse, but nothing 5+ points better"
    lean = ("leaning worse on " + ", ".join(worse)) if worse else (("leaning better on " + ", ".join(better)) if better else "")
    return {"name": name, "status": status, "text": txt, "lean": lean if status == "WAITING" else "",
            "sessions": n, "scores": [{"label": l, "base": b, "cand": c, "kind": k, "n": e} for l, b, c, k, e in scores]}


def build(data=DATA, repo=REPO):
    rep = load_replay(data)
    days = []
    for day, rows in sorted(rep.items()):
        px = S.load_prices(str(data), day)
        if not px:
            continue
        ds = day_scores(rows, px)
        if ds.get("close") is None or not ds["cfg"]:
            continue
        ds["day"] = day
        ds["weekday"] = dt.date.fromisoformat(day).strftime("%a")
        days.append(ds)
    cand = {}

    def pts(cfg, key):
        return _med([d["cfg"].get(cfg, {}).get(key) for d in days if cfg in d["cfg"]])

    def react(cfg, grp):
        return _held_pct(_sum(days, cfg, grp))

    def std(name, cfg, grp="g", label_r="reaction (gamma levels)"):
        cb, nb = react(BASE, grp)
        cc, nc = react(cfg, grp)
        sc = [(label_r + " held %", cb, cc, "pct", min(nb, nc))]
        for key, lab in (("close14", "close from 14:00 (pts)"), ("close15", "close from 15:00 (pts)"), ("pin15", "pin at 15:00 (pts)")):
            sc.append((lab, pts(BASE, key), pts(cfg, key), "pts", None))
        return judge(name, days, sc)

    cand["smile_path"] = std("Smile path (shadow + smooth beta)", "smp|S")
    cand["real_charm"] = judge("Real 5-min charm", days, [
        ("reaction (charm zero) held %", react(BASE, "c")[0], react("d4|S", "c")[0], "pct", min(react(BASE, "c")[1], react("d4|S", "c")[1]))])
    pl = {"held": sum(d["plain"]["held"] for d in days), "broke": sum(d["plain"]["broke"] for d in days)}
    plh, pln = _held_pct(pl)
    zl = _sum(days, BASE, "v")
    zc = _sum(days, BASE, "c")
    zz = {"held": zl["held"] + zc["held"], "broke": zl["broke"] + zc["broke"]}
    zh, zn = _held_pct(zz)
    cand["zero_line"] = judge("Vanna / charm zero line", days, [("reaction held % (vs placebo levels)", plh, zh, "pct", min(zn, pln))])
    cand["zero_line"]["detail"] = {"vanna": _held_pct(zl), "charm": _held_pct(zc), "placebo": (plh, pln)}
    cand["zero_line"]["names"] = ("placebo", "zero line")
    t_all = std("TEST switch (all on)", "test|S")
    cz_b, cz_bn = react(BASE, "c")
    cz_t, cz_tn = react("test|S", "c")
    t_all["scores"].append({"label": "reaction (charm zero) held %", "base": cz_b, "cand": cz_t, "kind": "pct", "n": min(cz_bn, cz_tn)})
    cand["test_all"] = t_all
    # 2026-12-17 (Mithil "same definition across board"): the BX books (OI + today's volume, own clocks) vs the current
    # standard (std, morning OI week book). Only sessions whose replay had the archived book30 (else BX = std).
    # 2026-12-21 (Mithil 18:39): the 0+1 book is gone; 0DTE and Week are scored on both buttons, All on OI only
    for key, cfg, nm in (("books_0dte", "bx0|S", "Books: 0DTE, OI + vol"), ("books_0dte_oi", "bx0o|S", "Books: 0DTE, OI"),
                         ("books_week", "bxwk|S", "Books: Week, OI + vol"), ("books_week_oi", "bxwko|S", "Books: Week, OI"),
                         ("books_all", "bxall|S", "Books: All expiries, OI only")):
        bxd = [d for d in days if d.get("b30") and cfg in d["cfg"] and (key != "books_all" or d.get("ab"))]
        sc = []
        for k, lab in (("close14", "close from 14:00 (pts)"), ("close15", "close from 15:00 (pts)"), ("pin15", "pin at 15:00 (pts)")):
            sc.append((lab, _med([d["cfg"].get("std|S", {}).get(k) for d in bxd]), _med([d["cfg"].get(cfg, {}).get(k) for d in bxd]), "pts", None))
        def _r(c, grp, dd=tuple(bxd)):
            return _held_pct({"held": sum(d["cfg"].get(c, {}).get("react", {}).get(grp, {}).get("held", 0) for d in dd),
                              "broke": sum(d["cfg"].get(c, {}).get("react", {}).get(grp, {}).get("broke", 0) for d in dd)})
        for grp, lab in (("g", "reaction (gamma levels) held %"), ("v", "reaction (vanna zero) held %")):
            (cb, nb_), (cc, nc) = _r("std|S", grp), _r(cfg, grp)
            sc.append((lab, cb, cc, "pct", min(nb_, nc)))
        cand[key] = judge(nm, bxd, sc)
        cand[key]["names"] = ("standard", "books")
    # 2026-12-22 (Mithil 02:15): 0DTE strikes out to 4.5 expected moves vs the fixed 100 points, same book and button
    for key, old, cfg, nm in (("wide_0dte", "bx0|S", "bx0w|S", "0DTE strikes to 4.5 expected moves (held), OI + vol"),
                              ("wide_0dte_oi", "bx0o|S", "bx0ow|S", "0DTE strikes to 4.5 expected moves (held), OI")):
        wd = [d for d in days if d.get("w0") and cfg in d["cfg"] and old in d["cfg"]]
        sc = [(lab, _med([d["cfg"][old].get(k) for d in wd]), _med([d["cfg"][cfg].get(k) for d in wd]), "pts", None)
              for k, lab in (("close14", "close from 14:00 (pts)"), ("close15", "close from 15:00 (pts)"), ("pin15", "pin at 15:00 (pts)"))]
        for grp, lab in (("g", "reaction (gamma levels) held %"), ("v", "reaction (vanna zero) held %"), ("c", "reaction (charm zero) held %")):
            (cb, nb_), (cc, nc) = _held_pct(_sum(wd, old, grp)), _held_pct(_sum(wd, cfg, grp))
            sc.append((lab, cb, cc, "pct", min(nb_, nc)))
        cand[key] = judge(nm, wd, sc)
        cand[key]["names"] = ("100 pts", "4.5 moves")
    # New defs: flip_compare's own files and verdict (same rule)
    fc_days = []
    for p in sorted((repo / "reports" / "flip_compare").glob("2*.json")):
        try:
            fc_days.append(json.load(open(p, encoding="utf-8")))
        except Exception:
            pass
    try:
        import flip_compare
        v = flip_compare.verdict(fc_days)
        st_ = {"new passes": "WIN", "collecting": "WAITING"}.get(v.get("status"), "LOSE" if v.get("worse") else "NO GAIN")
        cand["new_defs"] = {"name": "New defs (house definitions)", "status": st_, "text": v.get("text", ""), "sessions": len(fc_days),
                            "scores": [{"label": k, "base": x.get("old"), "cand": x.get("new"), "kind": "pts" if "held" not in k else "pct", "n": None}
                                       for k, x in (v.get("scores") or {}).items()]}
    except Exception as e:
        cand["new_defs"] = {"name": "New defs (house definitions)", "status": "WAITING", "text": f"no flip_compare results yet ({str(e)[:60]})", "sessions": len(fc_days), "scores": []}
    # short strikes (descriptive)
    p1s = []
    for p in sorted((repo / "reports" / "replay").glob("2*/p1.json")):
        try:
            j = json.load(open(p, encoding="utf-8"))
            if j.get("rails"):
                p1s.append((j.get("day"), j))
        except Exception:
            pass
    try:
        import rail_score
        rr = rail_score.running(p1s)
        rows = [r for r in rr["rows"] if r["src"] in ("TEST", "test", "sm")] or [r for r in rr["rows"] if "sm" in str(r["mult"]).lower()]
        ours = [r for r in rr["rows"] if r["src"] in ("ours", "OUR", "own") and str(r["mult"]) in ("STR", "1x")]
        cand["short_strikes"] = {"name": "Short strikes (sm-v0)", "status": "INFO", "sessions": rr["days"],
                                 "text": "; ".join(f"{r['side']} side held {r['held_pct']}% of {r['touches']} touches" for r in rows) or "no marker rows yet",
                                 "scores": [{"label": f"{r['src']} {r['mult']} {r['side']}", "base": None, "cand": r["held_pct"], "kind": "pct", "n": r["touches"]} for r in rows + ours]}
    except Exception as e:
        cand["short_strikes"] = {"name": "Short strikes (sm-v0)", "status": "INFO", "sessions": 0, "text": f"no rail scores ({str(e)[:60]})", "scores": []}
    last = days[-1] if days else None
    today = None
    if last:
        today = {"day": last["day"], "close": last["close"], "big_day": last["big_day"],
                 "rows": {cfg: {k: (None if v is None else (round(v, 1) if isinstance(v, (int, float)) else v)) for k, v in c.items() if k != "react"} |
                          {"held_gamma": _held_pct(c["react"]["g"]), "held_vanna0": _held_pct(c["react"]["v"]), "held_charm0": _held_pct(c["react"]["c"])}
                          for cfg, c in last["cfg"].items()}}
    return {"rules": RULES, "generated": dt.datetime.now().isoformat(timespec="seconds"), "base": BASE,
            "sessions": [d["day"] for d in days], "candidates": cand, "today": today}


COL = {"WIN": "#2ecc71", "LOSE": "#ff5a5a", "WAITING": "#ffcc00", "NO GAIN": "#9aa6b6", "INFO": "#7fb3ff"}


def html(B):
    def f(x, k):
        return "–" if x is None else (f"{x:.0f}%" if k == "pct" else f"{x:.1f}")
    h = ["<!DOCTYPE html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
         "<title>Test goal board</title><style>body{background:#0b0f14;color:#eef2f6;font:17px system-ui,sans-serif;margin:12px;max-width:760px}",
         "h1{font-size:24px;margin:4px 0}.c{border:1px solid #2a3442;border-radius:10px;padding:10px 12px;margin:10px 0;background:#111821}",
         ".st{font-weight:800;font-size:20px}.s{display:flex;justify-content:space-between;border-top:1px solid #1f2833;padding:5px 0;font-size:16px}",
         ".m{color:#9aa6b6;font-size:15px}</style></head><body>",
         f"<h1>Test goal board</h1><div class='m'>{B['generated']} · rules {B['rules']} · {len(B['sessions'])} sessions scored · production = Smile ON (off|S)</div>"]
    for key in ("new_defs", "smile_path", "real_charm", "zero_line", "test_all", "books_0dte", "books_0dte_oi", "books_week", "books_week_oi", "books_all", "wide_0dte", "wide_0dte_oi", "short_strikes"):
        c = B["candidates"].get(key)
        if not c:
            continue
        h.append(f"<div class='c'><div class='st' style='color:{COL.get(c['status'], '#fff')}'>{c['status']} · {c['name']}</div>"
                 f"<div>{c['text']}{(' — ' + c['lean']) if c.get('lean') else ''}</div>")
        bn, cn = c.get("names") or (("old", "new") if key == "new_defs" else ("prod", "test"))
        for s in c.get("scores", []):
            nn = f" · {s['n']} touches" if s.get("n") else ""
            h.append(f"<div class='s'><span>{s['label']}</span><span>{bn} {f(s['base'], s['kind'])} → {cn} <b>{f(s['cand'], s['kind'])}</b>{nn}</span></div>")
        h.append("</div>")
    t = B.get("today")
    if t:
        h.append(f"<div class='c'><div class='st'>Last session {t['day']} · close {t['close']:.2f}{' · big day' if t['big_day'] else ''}</div>")
        for cfg, r in sorted(t["rows"].items()):
            if not cfg.endswith("|S"):
                continue
            g = r["held_gamma"]
            nm = {"off": "production", "smp": "Smile path", "d4": "real charm", "test": "TEST all on"}.get(cfg[:-2], cfg[:-2])
            h.append(f"<div class='s'><span><b>{nm}</b>&nbsp;</span><span>close 14:00 miss {f(r.get('close14'), 'pts')} · 15:00 {f(r.get('close15'), 'pts')} · pin {f(r.get('pin15'), 'pts')} · held {f(g[0], 'pct')} of {g[1]}</span></div>")
        h.append("</div>")
    h.append("<div class='m'>Rule: 10+ sessions with a non-Friday and a big day; WIN = not worse anywhere (points within 1, held % within 5) and 5+ points better on one score.</div></body></html>")
    return "\n".join(h)


def telegram_line(B):
    c = B["candidates"]
    parts = [f"{v['name'].split(' (')[0]}: {v['status']}" for k, v in c.items() if k != "short_strikes"]
    return f"Test goal board ({len(B['sessions'])} sessions): " + " · ".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args(argv)
    B = build()
    sd = DATA / "test" / "scores"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "goal_board.json").write_text(json.dumps(B, indent=1, default=str), encoding="utf-8")
    (DATA / "test" / "board.html").write_text(html(B), encoding="utf-8")
    line = telegram_line(B)
    print(line)
    if not a.no_push:
        try:
            from trading_intel.config import get_settings
            from trading_intel.clients.telegram import TelegramClient
            TelegramClient(get_settings()).send_message(line + "\nhttp://192.168.1.211:8898/test/board.html")
        except Exception as e:
            print("telegram skipped:", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
