"""map_compare.py - created 2026-12-21 for Mithil (18:40 "send snapshot to discord from main and test in same time as
that's easy to compare"). Channel / switch: post ``map_compare`` in post_routes (starts on "map").

Live: sd_live.py (container cvxmap-sdlive) calls maybe_start(now) on every pass; at 10:05, 12:05, 14:05 and 15:45 (away
from the :00 / :30 Exposure snapshot - the NAS has two cores) it starts this file in the background. One run:
  1. reads live.json, the minute log, ti.json, book30_live.json, all_book.json ... ONCE, so both pages see the same minute
  2. opens the main page and the test page headless and draws Gamma 0DTE, Gamma Week, Gamma All, Vanna All on OI + vol
  3. pairs them, MAIN left and TEST right, same size, flip in the title -> 4 pictures, one Discord post
  4. keeps the pictures + flips.json in data/test/mapcmp/<yyyymmdd>/ (10 days)
A picture to compare by eye. The score that decides is the nightly goal board.

By hand:  python scripts/cvxmap/map_compare.py --no-discord              (now)
          python scripts/cvxmap/map_compare.py --at 2026-12-21T15:46 --no-discord     (a past minute of that day's log)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
PAGES = {"main": HERE / "cvx_cockpit.html", "test": HERE / "test_cockpit" / "cvx_cockpit_test.html"}
SLOTS = [(10, 5), (12, 5), (14, 5), (15, 45)]
WINDOW_MIN = 5
KEEP_DAYS = 10
SYM = "SPX"
ROWS = [("gamma", "0dte", "Gamma · 0DTE"), ("gamma", "week", "Gamma · Week"), ("gamma", "all", "Gamma · All"),
        ("vanna", "all", "Vanna · All")]
WAIT_MS = 600_000                # the test page is slow late in the day (shadow greeks over every past minute)
HOOK = "window.__cockpit={st,"
PREFS = {"tab": "exposure", "basis": "oiv", "mapBook": "0dte", "mapBookR": "all", "mapRight": "vanna", "sym": SYM,
         "docOn": "0", "vol1": "0"}
NOTE = ("Main Week = the next 1–7 days on OI, without today. Main All = today (OI + vol) + the next 1–7 days on OI.\n"
        "Test Week = today to the week's last session, OI + vol. Test All = every listed expiry, OI only, with the 0DTE "
        "and Week flips drawn on it.")


def log(msg: str) -> None:
    print("[map_compare] " + msg, flush=True)


# ----------------------------------------------------------------- schedule (called from sd_live)
def due_slot(now: dt.datetime) -> str | None:
    for h, m in SLOTS:
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if t <= now < t + dt.timedelta(minutes=WINDOW_MIN):
            return "%02d:%02d" % (h, m)
    return None


def out_dir(day: dt.date) -> Path:
    return DATA / "test" / "mapcmp" / day.strftime("%Y%m%d")


def prune(today: dt.date) -> None:
    root = DATA / "test" / "mapcmp"
    for d in root.glob("20??????") if root.is_dir() else []:
        try:
            if (today - dt.datetime.strptime(d.name, "%Y%m%d").date()).days > KEEP_DAYS:
                shutil.rmtree(d, ignore_errors=True)
        except ValueError:
            continue


def maybe_start(now: dt.datetime, st: dict) -> str | None:
    """Start one background run per slot (a mark file keeps a restarted sd_live from posting the slot twice)."""
    slot = due_slot(now)
    if not slot or (now.date(), slot) in st:
        return None
    st[(now.date(), slot)] = True
    d = out_dir(now.date())
    mark = d / (slot.replace(":", "") + ".started")
    if mark.exists():
        return None
    d.mkdir(parents=True, exist_ok=True)
    mark.write_text(now.isoformat(), encoding="utf-8")
    with open(d / "run.log", "a", encoding="utf-8") as fh:
        subprocess.Popen([sys.executable, str(Path(__file__)), "--nice"], cwd=str(REPO), stdout=fh,
                         stderr=subprocess.STDOUT, start_new_session=True)
    return slot


# ----------------------------------------------------------------- pages
JS_READY = "()=>{const T=window.__T; return !!(T&&T.st.live&&T.st.live.SPX&&T.st.ti&&(T.st.flow&&T.st.flow.SPX||[]).length); }"
JS_BOOKS = "()=>{ __T.x('tgbFetch()'); __T.x('tgabFetch()'); }"
JS_VIEW = """([kind,book])=>{ const st=__T.st; Object.assign(st,{tab:'map',basis:'oiv',vol1:'0',docOn:false,mapRight:'vanna'});
  st[kind==='gamma'?'mapBook':'mapBookR']=book; __T.x('render()');
  const f=__T.x('(k,b)=>{const m=buildMap(k,series(st.sym),st.live[st.sym],b); if(!m) return null; const Z=zoneLines(m); let j=0; m.times.forEach((t,i)=>{ if(t<=Math.max(m.now,MAP_OPEN)) j=i; }); return Z[j]?+(m.prices[0]+Z[j].z*m.dp).toFixed(1):null; }');
  return f(kind,book); }"""
JS_LINES = """()=>{ const F=__T.x('(m)=>tgbFlips(m,series(st.sym),st.live[st.sym]).map(x=>[x.nm,x.now==null?null:+x.now.toFixed(1)])');
  return F(__T.x('buildMap("gamma",series(st.sym),st.live[st.sym],"all")')); }"""


def freeze(live: dict, flow: bytes) -> dict:
    """The files both pages will be served; anything else is read once, on first request."""
    return {"live.json": json.dumps(live, separators=(",", ":")).encode(), "flow": flow}


def shoot(browser, name: str, files: dict, tmp: Path, rows: list | None = None, wait_ms: int = WAIT_MS) -> dict:
    """``rows`` = which maps (default ROWS); exposure_snap.py asks for Gamma and Vanna 0DTE of the main page only."""
    html = PAGES[name].read_text(encoding="utf-8")
    if html.count(HOOK) != 1:
        raise RuntimeError("%s page changed: hook not found once" % name)
    html = html.replace(HOOK, "window.__T={st,x:(s)=>eval(s)};" + HOOK)

    def serve(route):
        n = route.request.url.split("?")[0].split("http://cmp.local/", 1)[-1]
        if n == "p.html":
            return route.fulfill(status=200, body=html, headers={"content-type": "text/html; charset=utf-8"})
        if route.request.method != "GET":
            return route.fulfill(status=204)
        if n.startswith("flow_2"):
            return route.fulfill(status=200, body=files["flow"])
        if n not in files:
            p = DATA / n
            ok = n.endswith(".json") and ".." not in n and p.is_file() and p.stat().st_size < 60e6
            files[n] = p.read_bytes() if ok else None
        b = files[n]
        return route.fulfill(status=404, body=b"") if b is None else route.fulfill(status=200, body=b, headers={"content-type": "application/json"})

    ctx = browser.new_context(viewport={"width": 1700, "height": 1100}, device_scale_factor=1)
    try:
        ctx.set_default_timeout(wait_ms)
        ctx.add_init_script("(() => { const p=%s; try{ for(const k in p) localStorage.setItem('cockpit.'+k, p[k]); }"
                            "catch(e){} })();" % json.dumps(PREFS))
        ctx.route("http://cmp.local/**", serve)
        page = ctx.new_page()
        page.goto("http://cmp.local/p.html", wait_until="domcontentloaded")
        page.wait_for_function(JS_READY)
        if (DATA / "smilebeta.json").is_file():                   # read before it is in: the flip is about a point off
            page.wait_for_function("()=>__T.x('!!SB')")
        if name == "test":
            page.evaluate(JS_BOOKS)
            page.wait_for_function("()=>__T.x('!!TGB.d&&!TGAB.busy')")
        out = {}
        for kind, book, _ in rows or ROWS:
            flip = page.evaluate(JS_VIEW, [kind, book])
            sel = "#mapGammaC" if kind == "gamma" else "#mapRightC"
            for _i in range(3):                                   # same canvas height on both pages (the test bar takes room)
                h = page.locator(sel).bounding_box()["height"]
                if abs(h - 800) < 2:
                    break
                vp = page.viewport_size
                page.set_viewport_size({"width": 1700, "height": int(vp["height"] + 800 - h)})
                page.evaluate("()=>__T.x('render()')")
            page.wait_for_timeout(300)
            fp = tmp / ("%s_%s_%s.png" % (name, kind, book))
            page.screenshot(path=str(fp), clip=page.locator(sel).bounding_box())
            out[(kind, book)] = {"png": fp, "flip": flip}
        if name == "test":
            out["lines"] = page.evaluate(JS_LINES)
            out["all_loaded"] = page.evaluate("()=>__T.x('!!(TGAB.d&&TGAB.d.syms&&TGAB.d.syms.SPX)')")
        return out
    finally:
        ctx.close()


# ----------------------------------------------------------------- picture + text
def num(x) -> str:
    return "none in view" if x is None else format(int(round(x)), ",")


def head(who: str, what: str, x) -> str:
    return "%s · no %s in view" % (who, what) if x is None else "%s · %s %s" % (who, what, num(x))


def pair(left: Path, right: Path, title: str, lt: str, rt: str, out: Path) -> Path:
    from map_discord import _font
    from PIL import Image, ImageDraw

    a, b = Image.open(left).convert("RGB"), Image.open(right).convert("RGB")
    gap, top = 14, 108
    im = Image.new("RGB", (a.width + b.width + gap, max(a.height, b.height) + top), (11, 18, 32))
    d = ImageDraw.Draw(im)
    d.text((14, 10), title, fill=(255, 255, 255), font=_font(34))
    d.text((14, 60), lt, fill=(125, 211, 252), font=_font(30))
    d.text((a.width + gap + 14, 60), rt, fill=(251, 191, 36), font=_font(30))
    im.paste(a, (0, top))
    im.paste(b, (a.width + gap, top))
    im.save(out)
    return out


def text(T: str, spot: float, res: dict, tag: str = "") -> str:
    out = ["**SPX map: main (left) vs test (right) · %s%s ET** · price %s · OI + vol" % (tag, T, num(spot))]
    for kind, book, nm in ROWS:
        a, b = res["main"][(kind, book)]["flip"], res["test"][(kind, book)]["flip"]
        out.append("%s: main **%s** · test **%s**" % (nm.replace("Gamma", "Gamma flip").replace("Vanna", "Vanna zero"), num(a), num(b)))
    ln = res["test"].get("lines") or []
    if ln:
        out.append("Lines on test All: " + " · ".join("%s %s" % (n, num(v)) for n, v in ln))
    if not res["test"].get("all_loaded"):
        out.append("⚠ The every-expiry file was missing, so test All only holds the next 0–7 days.")
    return "\n".join(out) + "\n" + NOTE


def build(live: dict, flow: bytes, T: str, out: Path) -> tuple[dict, list[Path]]:
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    files, res, hm = freeze(live, flow), {}, T.replace(":", "")
    tmp = out / ("tmp_" + hm)
    tmp.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-dev-shm-usage"])
        try:
            for name in PAGES:
                res[name] = shoot(browser, name, files, tmp)
        finally:
            browser.close()
    pics = []
    for i, (kind, book, nm) in enumerate(ROWS, 1):
        a, b, w = res["main"][(kind, book)], res["test"][(kind, book)], "flip" if kind == "gamma" else "zero"
        pics.append(pair(a["png"], b["png"], "%s · %s ET" % (nm, T), head("MAIN", w, a["flip"]),
                         head("TEST", w, b["flip"]), out / ("%s_%d_%s_%s.png" % (hm, i, kind, book))))
    shutil.rmtree(tmp, ignore_errors=True)
    flips = {n: {"%s_%s" % (k, b): res[n][(k, b)]["flip"] for k, b, _ in ROWS} for n in PAGES}
    flips["lines"] = res["test"].get("lines")
    (out / (hm + "_flips.json")).write_text(json.dumps(flips), encoding="utf-8")
    return res, pics


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--at", help="YYYY-MM-DDTHH:MM - a past minute, rebuilt from that day's minute log")
    ap.add_argument("--no-discord", action="store_true")
    ap.add_argument("--nice", action="store_true", help="low CPU priority (set by maybe_start)")
    ap.add_argument("--out", help="folder (default data/test/mapcmp/<day>)")
    a = ap.parse_args(argv)
    if a.nice and hasattr(os, "nice"):
        os.nice(10)
    try:
        live = json.loads((DATA / "live.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log("no live.json - nothing to do")
        return 1
    asof = dt.datetime.fromisoformat(a.at or str(live["ts"])[:16])
    day, T = asof.date(), asof.strftime("%H:%M")
    fp = DATA / ("flow_%s.ndjson" % day.strftime("%Y%m%d"))
    flow = fp.read_bytes() if fp.is_file() else b""
    if a.at:
        import exposure_snap as X

        week = live.get("week")
        live = X.rebuild_live(live, X.load_lines(fp), day, T)
        live["week"] = week
        flow = b"\n".join(ln for ln in flow.splitlines() if ln.strip() and json.loads(ln)["t"] <= T) + b"\n"
    res, pics = build(live, flow, T, Path(a.out) if a.out else out_dir(day))
    msg = text(T, float(live[SYM]["spot"]), res, "replay of %s · " % day.strftime("%a %m/%d") if a.at else "")
    log(msg)
    if not a.at:
        prune(day)
    if a.no_discord:
        return 0
    from trading_intel.posts.deliver import send

    ok = send("map_compare", msg, pics)
    log("posted" if ok else "NOT posted")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
