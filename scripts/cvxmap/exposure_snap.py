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
  5. saves data/test/expsnap/<yyyymmdd>/<HHMM>.png and posts it to Discord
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

import exposure_snap_read as R  # noqa: E402, N812

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
SYMS = ("SPX", "SPY", "QQQ")
STEP = {"SPX": 5.0, "SPY": 1.0, "QQQ": 1.0}
SLOTS = [(h, m) for h in range(10, 16) for m in (0, 30)]          # 10:00 ... 15:30, 12 posts
WINDOW_MIN = 5                                                     # a slot may start up to 5 min late
KEEP_DAYS = 10                                                     # picture folders older than this are removed
COLORS = {"A": "#FFA500", "B": "#E65CFF", "LID": "#5CE1FF", "UP": "#3CEB78"}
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
    return next((ln for ln in lines if ln["t"] >= "09:35"), None)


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
    for(const z of c.zones){ const rr=rows.filter(r=>r.k>=z.lo-1e-6&&r.k<=z.hi+1e-6); if(!rr.length) continue;
      const top=Math.min(...rr.map(r=>r.t))-2, bot=Math.max(...rr.map(r=>r.b))+2;
      add(`left:${x0}px;width:${w}px;top:${top}px;height:${bot-top}px;border:3px solid ${z.color};border-radius:4px;box-sizing:border-box;`);
      add(`left:${x0+w-8}px;transform:translateX(-100%);top:${(top+bot)/2-17}px;background:${z.color};color:#081018;font:800 22px system-ui;padding:1px 9px;border-radius:5px;white-space:nowrap;`, z.label); }
    add(`left:${x0}px;width:${w}px;top:${yAt(c.S)}px;border-top:3px dashed #FFD23F;`);
    if(c.vz!=null){ const yv=yAt(c.vz); add(`left:${x0}px;width:${w}px;top:${yv}px;border-top:3px solid #FF4FD8;`);
      add(`left:${x0+6}px;top:${yv-30}px;color:#FF4FD8;font:800 19px system-ui;background:rgba(8,16,24,.88);padding:0 6px;white-space:nowrap;`, c.vzLabel); }
  });
  const tb=document.getElementById('tabExposure').getBoundingClientRect();
  const gb=(document.getElementById('exFoot')||document.getElementById('exButterfly')).getBoundingClientRect();
  const P=add(`left:${tb.left+X}px;width:${tb.width}px;top:${gb.bottom+Y+8}px;padding:14px 18px;box-sizing:border-box;background:#0b1a2e;border:1px solid #2b4a6f;border-radius:8px;color:#F2F6FA;font:600 21px/1.45 system-ui;`, Z.panel);
  P.id='snapPanel';
  const pb=P.getBoundingClientRect();
  return {x:tb.left+X, y:tb.top+Y, w:tb.width, h:(pb.bottom+Y)-(tb.top+Y)+6}; }"""


def render(live: dict, png: Path, build_overlay) -> dict:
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
            return {"bars": bars, "overlay": ov}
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


def build(live: dict, by: dict[str, list[dict]], norm: dict, asof: dt.datetime, png: Path) -> dict:
    T = asof.strftime("%H:%M")
    vl = vanna_lines(live, asof)
    vr: dict[str, dict] = {}
    for s in SYMS:
        lines = by.get(s) or []
        now = line_at(lines, T)
        if now:
            vr[s] = R.vol_read(now, line_at(lines, minus(T, 30)), first_line(lines), STEP[s],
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
        for s in SYMS:
            if s not in zs:
                continue
            z = zs[s]
            zl = [{"role": r, "lo": z[r]["lo"], "hi": z[r]["hi"], "color": COLORS[r],
                   "label": r + (" put-heavy" if z[r].get("put") else "") + (" %d/3" % agree[r] if s == "SPX" else "")}
                  for r in ("A", "B", "LID", "UP") if z.get(r)]
            c = {"S": ss[s], "zones": zl, "vz": None}
            if s == "SPX" and vl.get("vz_close") is not None:
                c["vz"], c["vzLabel"] = vl["vz_close"], "vanna zero → close %.0f" % vl["vz_close"]
            cols.append(c)
        S = ss.get("SPX") or float((live.get("SPX") or {}).get("spot") or 0)
        lines = R.story(T, S, vr.get("SPX") or {}, zs.get("SPX") or {}, agree, vl.get("long_gamma"),
                        vl.get("vz_close"), vix)
        keep.update(lines=lines, zones=zs, agree=agree)
        panel = ("<div style='font:800 24px system-ui;color:#FFD23F;margin-bottom:6px'>%s</div>" % esc(lines[0])
                 + "".join("<div>%s</div>" % esc(x) for x in lines[1:]) + vol_table(vr)
                 + "<div style='color:#C9D4E0;font:500 16px system-ui;margin-top:6px'>A / B = first and second zones "
                   "below price · LID = first cap above (put-heavy = puts outweigh calls there) · UP = next cluster "
                   "above · n/3 = how many of SPX, SPY, QQQ show the same zone · magenta = 0DTE vanna zero projected "
                   "to the close (OI + volume) · a description, not a signal</div>")
        return {"cols": cols, "panel": panel}

    render(live, png, overlay)
    return {"T": T, "png": str(png), "lines": keep.get("lines") or [], "agree": keep.get("agree"),
            "zones": keep.get("zones"), "vanna": vl, "vol": vr}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", help="YYYY-MM-DDTHH:MM - a past minute, rebuilt from that day's minute log")
    ap.add_argument("--slot", help="label only (set by maybe_start)")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--out", help="PNG path (default data/test/expsnap/<day>/<HHMM>.png)")
    a = ap.parse_args(argv)
    live = _read(DATA / "live.json") or {}
    if a.at:
        asof = dt.datetime.fromisoformat(a.at)
    else:
        ts = str(live.get("ts") or "")
        if not ts:
            log("no live.json - nothing to do")
            return 1
        asof = dt.datetime.fromisoformat(ts[:16])
    day = asof.date()
    by = load_lines(DATA / ("flow_%s.ndjson" % day.strftime("%Y%m%d")))
    if a.at:
        live = rebuild_live(live, by, day, asof.strftime("%H:%M"))
    norm = _read(DATA / "skew_norm.json") or {}
    png = Path(a.out) if a.out else out_dir(day) / (asof.strftime("%H%M") + ".png")
    res = build(live, by, norm, asof, png)
    (png.with_suffix(".json")).write_text(json.dumps(res, default=str, indent=1), encoding="utf-8")
    log("saved %s" % png)
    if not a.at:
        prune(day)
    for ln in res["lines"]:
        log("  " + ln)
    if a.no_discord:
        return 0
    tag = ("replay of %s · " % day.strftime("%a %m/%d")) if a.at else ""
    text = "**Exposure · Vanna · SPX SPY QQQ · %s%s ET**\n" % (tag, res["T"]) + "\n".join(res["lines"][1:])
    from trading_intel.posts.deliver import send

    ok = send("exposure_snap", text, [png])
    log("posted" if ok else "NOT posted")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
