"""exposure_snap.py - created 2026-12-20 for Mithil (06:34 "i want snapshot of this view every 30 min from 10 am to
3:30 with this kind of annotation and whats happening to volatility. posted on discord"; 06:38 channel = the one
behind post ``exposure_snap`` in post_routes).

Live: sd_live.py (container cvxmap-sdlive, 09:10-16:20) calls maybe_start(now) on every pass. At 10:00, 10:30 ...
15:30 it starts this file in the background - no new container, no DSM task. One run:
  1. reads data/live.json, book30_live.json, flow_<day>.ndjson (minute log), skew_norm.json
  2. opens the cockpit page headless on Exposure -> By greek -> Vanna, Net, 0DTE (the view Mithil reads)
  3. draws on it: A / B (orange / purple, below price), LID (cyan, incl. put-heavy strikes above price),
     UP (green), price (yellow dashes), the 0DTE vanna zero projected to 15:50 (magenta, OI + volume)
  4. adds a panel: what vol did (0DTE ATM now / 30 min / open, same-strike moves, skew vs normal) + a short story
  5. 2026-12-22 (Mithil 23:45): two if / then lines from the day plan's own levels (rebuilt this minute by
     scheduler/jobs/day_plan.make, nothing stored), which way call / put buyers lean, what became of the last post's
     lines, and the main cockpit MAP: Gamma 0DTE + Vanna 0DTE, OI + volume. The zones of 3. are now called V1, V2, V cap
     so there is one "lid" only: the plan's. Rules: exposure_snap_plan.py
  6. saves data/test/expsnap/<yyyymmdd>/<HHMM>.png, _map.png, .json and posts one message to Discord
A description, not a signal: nothing is written to the signals table.

By hand:  python scripts/cvxmap/exposure_snap.py --no-discord              (now, from the live files)
          python scripts/cvxmap/exposure_snap.py --at 2026-12-18T14:00      (a past minute of that day's log)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

import exposure_snap_plan as P  # noqa: E402, N812
import exposure_snap_read as R  # noqa: E402, N812

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
SYMS = ("SPX", "SPY", "QQQ")
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
SLOTS = [(h, m) for h in range(10, 16) for m in (0, 30)]          # 10:00 ... 15:30, 12 posts
WINDOW_MIN = 5                                                     # a slot may start up to 5 min late
KEEP_DAYS = 10                                                     # picture folders older than this are removed
COLORS = {"A": "#FFA500", "B": "#E65CFF", "LID": "#5CE1FF", "UP": "#3CEB78"}
ZONE = {"A": "V1 ↓", "B": "V2 ↓", "LID": "V cap", "UP": "V2 ↑"}
IF_COLOR = {"up": "#7CFF6B", "down": "#FF5A5A"}
FIRST = "09:35"                                                    # the first minute that is a real price and a real IV
MAPS = [("gamma", "0dte", "Gamma · 0DTE"), ("vanna", "0dte", "Vanna · 0DTE")]
PREFS = {"tab": "exposure", "exView": "greek", "exGk": "vanna", "exGkMode": "net", "exGkBook": "0dte", "sym": "SPX"}


def log(msg: str) -> None:
    print("[exposure_snap] " + msg, flush=True)


# ----------------------------------------------------------------- schedule (called from sd_live)
def due_slot(now: dt.datetime) -> str | None:
    for h, m in SLOTS:
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if t <= now < t + dt.timedelta(minutes=WINDOW_MIN):
            return "%02d:%02d" % (h, m)
    return None


def last_slot(ts: str) -> str | None:
    """'2026-12-22T16:59:05' -> '2026-12-22T15:30'; None before 10:00."""
    got = [t for t in ("%02d:%02d" % x for x in SLOTS) if t <= ts[11:16]]
    return "%sT%s" % (ts[:10], got[-1]) if got else None


def out_dir(day: dt.date) -> Path:
    return DATA / "test" / "expsnap" / day.strftime("%Y%m%d")


def prune(today: dt.date) -> int:
    """Remove our own picture folders older than KEEP_DAYS (data/test/expsnap/<yyyymmdd>)."""
    import shutil

    n, root = 0, DATA / "test" / "expsnap"
    for d in root.glob("20??????") if root.is_dir() else []:
        try:
            if (today - dt.datetime.strptime(d.name, "%Y%m%d").date()).days > KEEP_DAYS:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except ValueError:
            continue
    return n


def maybe_start(now: dt.datetime, st: dict) -> str | None:
    """Start one background run per slot. Returns the slot started, else None."""
    slot = due_slot(now)
    if not slot or (now.date(), slot) in st:
        return None
    st[(now.date(), slot)] = True
    d = out_dir(now.date())
    if (d / (slot.replace(":", "") + ".png")).exists():      # sd_live restarted inside the window: already done
        return None
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "run.log", "a", encoding="utf-8") as fh:
        subprocess.Popen([sys.executable, str(Path(__file__)), "--slot", slot], cwd=str(REPO), stdout=fh,
                         stderr=subprocess.STDOUT, start_new_session=True)
    return slot


# ----------------------------------------------------------------- inputs
def _read(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_lines(p: Path) -> dict[str, list[dict]]:
    by: dict[str, list[dict]] = {}
    try:
        with open(p, encoding="utf-8") as fh:
            for ln in fh:
                try:
                    j = json.loads(ln)
                except ValueError:
                    continue
                by.setdefault(j.get("s"), []).append(j)
    except OSError:
        return {}
    for v in by.values():
        v.sort(key=lambda j: j["t"])
    return by


def line_at(lines: list[dict], T: str) -> dict | None:
    got = None
    for ln in lines:
        if ln["t"] <= T:
            got = ln
        else:
            break
    return got


def first_line(lines: list[dict]) -> dict | None:
    return next((ln for ln in lines if ln["t"] >= FIRST), None)


def line_ago(lines: list[dict], T: str, mins: int = 30) -> dict | None:
    """The minute ``mins`` ago, never before 09:35: until 09:31 the log repeats yesterday's price."""
    got = line_at(lines, max(minus(T, mins), FIRST))
    return got if got and got["t"] >= FIRST and got["t"] < T else None


def minus(T: str, mins: int) -> str:
    h, m = map(int, T.split(":"))
    t = max(h * 60 + m - mins, 0)
    return "%02d:%02d" % (t // 60, t % 60)


def rebuild_live(live: dict, by: dict[str, list[dict]], day: dt.date, T: str) -> dict:
    """live.json as it stood at minute T: the day's OI from the saved file, IV / volume / mids / spot from the log."""
    out = {"ts": "%sT%s:00" % (day.isoformat(), T)}
    h, m = map(int, T.split(":"))
    left = max(16 * 60 - (h * 60 + m), 1)
    for s in SYMS:
        base, ln = live.get(s), line_at(by.get(s) or [], T)
        if not base or not ln:
            continue
        idx = {float(k): i for i, k in enumerate(ln["k"])}
        rows = []
        for r in base.get("rows") or []:
            i, r2 = idx.get(float(r["k"])), dict(r)
            if i is not None:
                for dst, src in (("cIV", "ci"), ("pIV", "pi"), ("cV", "cv"), ("pV", "pv"), ("cM", "cm"), ("pM", "pm")):
                    arr = ln.get(src) or []
                    r2[dst] = arr[i] if i < len(arr) else r2.get(dst)
            rows.append(r2)
        S = float(ln["x"])
        d = dict(base, rows=rows, spot=S, T_greeks=left / 525600.0, T_iv=left / 525600.0, mins_to_close=left)
        d["iv"] = R.atm_iv(ln) or base.get("iv")
        ks = [float(k) for k in ln["k"]]
        c, p = R.interp_any(ks, ln.get("cm") or [], S), R.interp_any(ks, ln.get("pm") or [], S)
        if c and p:
            d["straddle"] = c + p
        out[s] = d
    for k in ("VIX", "ES"):
        if k in live:
            out[k] = live[k]
    return out


def vanna_lines(live: dict, asof: dt.datetime) -> dict:
    """SPX 0DTE (OI + volume): vanna zero now, projected to 15:50, and the gamma side - sd_live's own maths."""
    try:
        import sd_live
        from trading_intel.greeks import defs as D

        d = live.get("SPX") or {}
        S = float(d["spot"])
        legs = sd_live.legs_from_live(d, asof.date())
        book, terms = sd_live.build_book(legs, S, asof, D.LAST_RESORT)
        r = sd_live.book_read(book, terms, S, asof, legs[0]["e"], STEP["SPX"])
        pts = sd_live.plan_points(legs, S, asof, D.LAST_RESORT, STEP["SPX"])
        close = next((v for _, v in reversed(pts) if v is not None), None)
        return {"vz_now": (r.get("vanna_zero") or {}).get("price"), "vz_close": close,
                "long_gamma": None if r.get("gex_at_spot_bn") is None else r["gex_at_spot_bn"] > 0}
    except Exception as exc:
        log("vanna lines failed: %s" % str(exc)[:160])
        return {"vz_now": None, "vz_close": None, "long_gamma": None}


def day_plan(asof: dt.datetime) -> dict:
    """Our SPX day plan as it reads this minute - the code behind the #map card, so there is one set of levels."""
    try:
        from trading_intel.config import Settings
        from trading_intel.memory.db import make_session_factory
        from trading_intel.scheduler.jobs import day_plan as job

        with make_session_factory(Settings())() as s:
            return job.make(s, asof.date(), asof.replace(tzinfo=None))
    except Exception as exc:
        log("day plan failed: %s" % str(exc)[:160])
        return {"found": False}


def last_post(d: Path, T: str) -> dict | None:
    """The newest saved post of the day before ``T`` that carried if / then lines."""
    for p in sorted(d.glob("[0-9][0-9][0-9][0-9].json"), reverse=True):
        if p.stem < T.replace(":", ""):
            j = _read(p)
            if j and any((j.get("calls") or {}).values()):
                return j
    return None


def plan_block(plan: dict, by: dict[str, list[dict]], T: str, S: float, long_gamma: bool | None, prev: dict | None) -> dict:
    """The if / then part of the post: {calls, flow, follow, lines, prior_close}."""
    if long_gamma is not None:
        plan = dict(plan, regime="pos" if long_gamma else "neg")   # the header's gamma side, so the two never disagree
    spots = {s: float(ln["x"]) for s in SYMS if (ln := line_at(by.get(s) or [], T)) and ln.get("x")}
    spots["SPX"] = S
    calls, f = P.calls(plan, S), P.flow(by, max(minus(T, 30), "09:31"), T)
    lines = []
    for side, arrow in (("up", "▲"), ("down", "▼")):
        c = calls[side]
        if c:
            c["eq"] = P.equiv(c, spots)
            what, why = P.call_words(c, side == "up")
            tag = P.flow_tag(f, side)
            lines.append("%s %s. %s%s." % (arrow, what, why[0].upper() + why[1:], "; " + tag if tag else ""))
    fu = P.follow_up((prev or {}).get("calls"), by, prev["T"], T) if prev else {}
    if lines:
        lines += [P.flow_words(f), P.follow_words(prev["T"] if prev else "", fu)]
    pc = next((v for v, lab in plan.get("context") or [] if lab == "prior close"), None)
    return {"calls": calls, "flow": f, "follow": fu, "lines": lines, "prior_close": pc}


# ----------------------------------------------------------------- page
JS_ROWS = """(s)=>{ const R=window.__exg(s); if(R.err) return {err:R.err};
  return {S:R.S, step:R.step, rows:R.rows.map(r=>[r.k, r.c+r.p])}; }"""

JS_DRAW = """(Z)=>{
  // drawn on a layer of its own over the page: the tab redraws its bars every few seconds (same positions)
  const L=document.createElement('div'); L.id='snapLayer'; L.style.cssText='position:absolute;left:0;top:0;width:0;height:0;z-index:9999;pointer-events:none;';
  document.body.appendChild(L);
  const X=window.scrollX, Y=window.scrollY;
  const add=(css,html)=>{ const d=document.createElement('div'); d.style.cssText='position:absolute;'+css; if(html) d.innerHTML=html; L.appendChild(d); return d; };
  const secs=[...document.querySelectorAll('#exButterfly .gkcol')];
  Z.cols.forEach((c,i)=>{ const sec=secs[i]; if(!sec||!c) return;
    const sb=sec.getBoundingClientRect(), x0=sb.left+X+4, w=sb.width-8;
    const rows=[...sec.querySelectorAll('.bfrow')].map(el=>{ const b=el.getBoundingClientRect();
      return {k:parseFloat(el.querySelector('.bf-strike').textContent.replace(/[^0-9.]/g,'')), t:b.top+Y, b:b.bottom+Y}; });
    if(!rows.length) return;
    const yAt=k=>{ let hi=null, lo=null; for(const r of rows){ if(r.k>=k&&(hi==null||r.k<hi.k)) hi=r; if(r.k<=k&&(lo==null||r.k>lo.k)) lo=r; }
      const mid=r=>(r.t+r.b)/2; if(!hi) return mid(lo); if(!lo||hi.k===lo.k) return mid(hi);
      return mid(hi)+(mid(lo)-mid(hi))*(hi.k-k)/(hi.k-lo.k); };
    for(const q of c.ifs||[]){ const y=yAt(q.k); add(`left:${x0}px;width:${w}px;top:${y-2}px;border-top:4px solid ${q.color};`);
      add(`left:${x0+6}px;top:${q.up?y-32:y+4}px;background:${q.color};color:#081018;font:800 20px system-ui;padding:0 8px;border-radius:4px;white-space:nowrap;`, q.label); }
    for(const z of c.zones){ const rr=rows.filter(r=>r.k>=z.lo-1e-6&&r.k<=z.hi+1e-6); if(!rr.length) continue;
      const top=Math.min(...rr.map(r=>r.t))-2, bot=Math.max(...rr.map(r=>r.b))+2;
      add(`left:${x0}px;width:${w}px;top:${top}px;height:${bot-top}px;border:3px solid ${z.color};border-radius:4px;box-sizing:border-box;`);
      add(`left:${x0+w-8}px;transform:translateX(-100%);top:${(top+bot)/2-17}px;background:${z.color};color:#081018;font:800 22px system-ui;padding:1px 9px;border-radius:5px;white-space:nowrap;`, z.label); }
    add(`left:${x0}px;width:${w}px;top:${yAt(c.S)}px;border-top:3px dashed #FFD23F;`);
    if(c.vz!=null){ const yv=yAt(c.vz), up1=(c.ifs||[]).some(q=>q.up&&yAt(q.k)<=yv+4&&yv-yAt(q.k)<70);
      add(`left:${x0}px;width:${w}px;top:${yv}px;border-top:3px solid #FF4FD8;`);
      add(`left:${x0+6}px;top:${up1?yv+4:yv-30}px;color:#FF4FD8;font:800 19px system-ui;background:rgba(8,16,24,.88);padding:0 6px;white-space:nowrap;`, c.vzLabel); }
  });
  const tb=document.getElementById('tabExposure').getBoundingClientRect();
  const gb=(document.getElementById('exFoot')||document.getElementById('exButterfly')).getBoundingClientRect();
  const P=add(`left:${tb.left+X}px;width:${tb.width}px;top:${gb.bottom+Y+8}px;padding:14px 18px;box-sizing:border-box;background:#0b1a2e;border:1px solid #2b4a6f;border-radius:8px;color:#F2F6FA;font:600 21px/1.45 system-ui;`, Z.panel);
  P.id='snapPanel';
  const pb=P.getBoundingClientRect();
  return {x:tb.left+X, y:tb.top+Y, w:tb.width, h:(pb.bottom+Y)-(tb.top+Y)+6}; }"""


def map_picture(browser, live: dict, flow: bytes, T: str, png: Path) -> dict | None:
    """Main cockpit MAP at this minute: Gamma 0DTE left, Vanna 0DTE right, OI + volume -> {png, gamma, vanna} (the flip and
    the zero nearest price). None if it could not be drawn: the post goes out without it."""
    import shutil

    tmp = png.with_name(png.stem + "_maptmp")
    try:
        import map_compare as M

        tmp.mkdir(parents=True, exist_ok=True)
        got = M.shoot(browser, "main", M.freeze(live, flow), tmp, rows=MAPS, wait_ms=150_000)
        g, v = (got[(k, b)] for k, b, _ in MAPS)
        pic = M.pair(g["png"], v["png"], "SPX MAP · main cockpit · %s ET · 0DTE · OI + vol" % T,
                     M.head("GAMMA", "flip", g["flip"]), M.head("VANNA", "zero", v["flip"]),
                     png.with_name(png.stem + "_map.png"))
        return {"png": str(pic), "gamma": g["flip"], "vanna": v["flip"]}
    except Exception as exc:
        log("map picture failed: %s" % str(exc)[:160])
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render(live: dict, png: Path, build_overlay, flow: bytes = b"", T: str = "") -> dict:
    """Open the page on the tab, read its own bars, draw the overlay (build_overlay(bars) -> {cols, panel}), screenshot."""
    from playwright.sync_api import sync_playwright

    page_html = (HERE / "cvx_cockpit.html").read_bytes()
    hook = b"function exGreekRender(){"     # the page keeps its functions private: expose the tab's own maths
    if page_html.count(hook) != 1:
        raise RuntimeError("cockpit page changed: exGreekRender not found once")
    page_html = page_html.replace(hook, b"window.__exg=(s)=>exGreekCalc(s);\n" + hook)
    live_b = json.dumps(live, separators=(",", ":")).encode()

    def serve(route):
        name = route.request.url.split("?")[0].rsplit("/", 1)[-1]
        if name == "cvx_cockpit.html":
            return route.fulfill(status=200, body=page_html, headers={"content-type": "text/html; charset=utf-8"})
        if name == "live.json":
            return route.fulfill(status=200, body=live_b, headers={"content-type": "application/json"})
        p = DATA / name
        if name.endswith(".json") and p.is_file() and p.stat().st_size < 30e6:
            return route.fulfill(status=200, body=p.read_bytes(), headers={"content-type": "application/json"})
        return route.fulfill(status=404, body=b"")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-dev-shm-usage"])
        try:
            ctx = browser.new_context(viewport={"width": 1700, "height": 1500}, device_scale_factor=1)
            ctx.add_init_script("(() => { const p=%s; try{ for(const k in p) localStorage.setItem('cockpit.'+k, p[k]); }"
                                "catch(e){} })();" % json.dumps(PREFS))
            ctx.route("http://snap.local/**", serve)
            page = ctx.new_page()
            page.goto("http://snap.local/cvx_cockpit.html", wait_until="load")
            page.wait_for_function("() => document.querySelectorAll('#exButterfly .gkcol .bfrow').length > 30", timeout=60000)
            page.add_style_tag(content=".fresh{visibility:hidden}")
            bars = {s: page.evaluate(JS_ROWS, s) for s in SYMS}
            ov = build_overlay(bars)
            box = page.evaluate(JS_DRAW, ov)
            page.wait_for_timeout(300)
            png.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(png), clip={"x": box["x"], "y": box["y"], "width": box["w"], "height": box["h"]},
                            full_page=True)
            ctx.close()
            return {"bars": bars, "overlay": ov, "map": map_picture(browser, live, flow, T, png) if flow else None}
        finally:
            browser.close()


# ----------------------------------------------------------------- build one snapshot
def esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def vol_table(vr: dict[str, dict]) -> str:
    def p(x):
        return "–" if x is None else "%+.1f" % (x * 100)

    rows = "".join("<tr><td style='color:%s'>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                   % ({"SPX": "#FFD23F", "SPY": "#5CE1FF", "QQQ": "#FF6FB5"}[s], s,
                      "–" if v.get("atm") is None else "%.1f%%" % (v["atm"] * 100), p(v.get("atm_chg30")),
                      p(v.get("atm_chg_open"))) for s, v in vr.items())
    fx = vr.get("SPX", {}).get("fixed") or []
    fxs = " · ".join("%.0f %s %s" % (f["k"], "–" if f["now"] is None else "%.1f" % (f["now"] * 100),
                                     "" if f["chg"] is None else "(%+.1f)" % (f["chg"] * 100)) for f in fx)
    return ("<table style='border-collapse:collapse;font:600 20px system-ui;margin:6px 0' cellpadding='4'>"
            "<tr style='color:#C9D4E0'><td></td><td>0DTE IV</td><td>30 min</td><td>since open</td></tr>%s</table>"
            "<div style='font:600 20px system-ui;color:#E6EDF5'>SPX same strike (put below · at price · call above): %s</div>"
            % (rows, esc(fxs)))


def build(live: dict, by: dict[str, list[dict]], norm: dict, asof: dt.datetime, png: Path, flow: bytes = b"") -> dict:
    T = asof.strftime("%H:%M")
    plan, prev = day_plan(asof), last_post(png.parent, T)
    vl = vanna_lines(live, asof)
    vr: dict[str, dict] = {}
    for s in SYMS:
        lines = by.get(s) or []
        now = line_at(lines, T)
        if now:
            vr[s] = R.vol_read(now, line_ago(lines, T), first_line(lines), STEP[s],
                               (live.get(s) or {}).get("straddle"), (norm.get("sym") or {}).get(s))
    vix = ((live.get("VIX") or {}).get("spot")) if isinstance(live.get("VIX"), dict) else None
    keep: dict = {}

    def overlay(bars: dict) -> dict:
        zs, ss, cols = {}, {}, []
        for s in SYMS:
            b = bars.get(s) or {}
            if b.get("err") or not b.get("rows"):
                cols.append(None)
                continue
            zs[s], ss[s] = R.zones(b["rows"], b["S"], b["step"]), b["S"]
        agree = {role: R.agreement(zs, ss, role) for role in ("A", "B", "LID", "UP")}
        S = ss.get("SPX") or float((live.get("SPX") or {}).get("spot") or 0)
        pb = plan_block(plan, by, T, S, vl.get("long_gamma"), prev)
        for s in SYMS:
            if s not in zs:
                continue
            z = zs[s]
            zl = [{"role": r, "lo": z[r]["lo"], "hi": z[r]["hi"], "color": COLORS[r],
                   "label": ZONE[r] + (" puts" if z[r].get("put") else "") + (" %d/3" % agree[r] if s == "SPX" else "")}
                  for r in ("A", "B", "LID", "UP") if z.get(r)]
            ifs = [{"k": q["eq"][s], "up": side == "up", "color": IF_COLOR[side],
                    "label": "IF %s %s" % ("▲" if side == "up" else "▼", ("%.0f" if s == "SPX" else "%.1f") % q["eq"][s])}
                   for side, q in pb["calls"].items() if q and s in q["eq"]]
            c = {"S": ss[s], "zones": zl, "vz": None, "ifs": ifs}
            if s == "SPX" and vl.get("vz_close") is not None:
                c["vz"], c["vzLabel"] = vl["vz_close"], "vanna zero → close %.0f" % vl["vz_close"]
            cols.append(c)
        lines = R.story(T, S, vr.get("SPX") or {}, zs.get("SPX") or {}, agree, vl.get("long_gamma"),
                        vl.get("vz_close"), vix, pb["prior_close"], pb["lines"])
        keep.update(lines=lines, zones=zs, agree=agree, plan=pb, S=S)
        n_if = sum(1 for q in pb["calls"].values() if q)
        panel = ("<div style='font:800 24px system-ui;color:#FFD23F;margin-bottom:6px'>%s</div>" % esc(lines[0])
                 + "".join("<div style='%s'>%s</div>" % (
                     "font-size:25px;color:%s" % IF_COLOR["up" if x[0] == "▲" else "down"] if i < n_if else "", esc(x))
                     for i, x in enumerate(lines[1:])) + vol_table(vr)
                 + "<div style='color:#DCE5EE;font:500 18px system-ui;margin-top:6px'>Green / red line = the if / then "
                   "levels, same as the day plan card, on all three indexes. A break counts when all 3 go through. "
                   "V boxes = where vanna is big (puts = puts outweigh calls there), n/3 = how many indexes show it. "
                   "Magenta = 0DTE vanna zero projected to the close (OI + volume). Flow tells you who is leaning now; "
                   "on 16 days it did not tell which level breaks. A description, not a signal</div>")
        return {"cols": cols, "panel": panel}

    shot = render(live, png, overlay, flow, T)
    return {"T": T, "png": str(png), "lines": keep.get("lines") or [], "agree": keep.get("agree"),
            "zones": keep.get("zones"), "vanna": vl, "vol": vr, "map": shot.get("map"), "S": keep.get("S"),
            **{k: (keep.get("plan") or {}).get(k) for k in ("calls", "flow", "follow", "prior_close")}}


def message(res: dict, tag: str = "") -> str:
    """The words above the pictures: the same lines as the panel, the header in bold."""
    ls = res["lines"]
    out = "**%s%s**\n" % (tag, ls[0]) + "\n".join(ls[1:]) if ls else "**Exposure · %s%s ET**" % (tag, res["T"])
    m, S = res.get("map"), res.get("S")
    if not m:
        return out + "\n(The MAP picture could not be drawn this time.)"
    bits = []
    for key, nm in (("gamma", "gamma flip"), ("vanna", "vanna zero")):
        if m.get(key) is not None and S:
            bits.append("%s %s (%.0f pts %s price)" % (nm, P.k(m[key]), abs(m[key] - S), "above" if m[key] > S else "below"))
    return out + ("\nMAP 0DTE: " + ", ".join(bits) + "." if bits else "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", help="YYYY-MM-DDTHH:MM - a past minute, rebuilt from that day's minute log")
    ap.add_argument("--proof", action="store_true", help="replay the last half hour of the day in live.json (after a ship)")
    ap.add_argument("--slot", help="label only (set by maybe_start)")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--out", help="PNG path (default data/test/expsnap/<day>/<HHMM>.png)")
    a = ap.parse_args(argv)
    live = _read(DATA / "live.json") or {}
    if a.proof:
        a.at = last_slot(str(live.get("ts") or ""))
        if not a.at:
            log("no half hour to replay yet - the first live post comes at 10:00")
            return 0
    if a.at:
        asof = dt.datetime.fromisoformat(a.at)
    else:
        ts = str(live.get("ts") or "")
        if not ts:
            log("no live.json - nothing to do")
            return 1
        asof = dt.datetime.fromisoformat(ts[:16])
    day = asof.date()
    fp = DATA / ("flow_%s.ndjson" % day.strftime("%Y%m%d"))
    by, flow = load_lines(fp), fp.read_bytes() if fp.is_file() else b""
    if a.at:
        week = live.get("week")
        live = rebuild_live(live, by, day, asof.strftime("%H:%M"))
        live["week"] = week
        flow = b"\n".join(ln for ln in flow.splitlines() if ln.strip() and json.loads(ln)["t"] <= asof.strftime("%H:%M")) + b"\n"
    norm = _read(DATA / "skew_norm.json") or {}
    png = Path(a.out) if a.out else out_dir(day) / (asof.strftime("%H%M") + ".png")
    res = build(live, by, norm, asof, png, flow)
    (png.with_suffix(".json")).write_text(json.dumps(res, default=str, indent=1), encoding="utf-8")
    log("saved %s" % png)
    if not a.at:
        prune(day)
    for ln in res["lines"]:
        log("  " + ln)
    if a.no_discord:
        return 0
    text = message(res, ("replay of %s · " % day.strftime("%a %m/%d")) if a.at else "")
    from trading_intel.posts.deliver import send

    ok = send("exposure_snap", text, [p for p in (png, Path(res["map"]["png"]) if res.get("map") else None) if p])
    log("posted" if ok else "NOT posted")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
