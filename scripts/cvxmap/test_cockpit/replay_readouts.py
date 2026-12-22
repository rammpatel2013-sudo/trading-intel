"""
Background read-outs for the TEST cockpit (2026-12-12, Mithil 14:03: "do background testing than visual").

Until now a read-out was only made while someone had the test page open in a browser, so most days had none (7 scored
days in 5 weeks). The test server already archives live.json once per 15-minute slot, plus every version of ti.json and
smilebeta.json (data/test/archive/YYYYMMDD/). This script replays those archives through the TEST PAGE ITSELF in headless
Chromium - the page's own maths, not a copy (Mithil's rule) - and writes one read-out per slot, every config
(TG_CFGS: off = production, smp = Smile path, d4 = real charm, test = all on), to

    data/test/replay/readouts_YYYYMMDD.jsonl      (one JSON line per slot, rules score-v1 + zero lines)

Each slot is loaded with the live.json archived for that slot and the newest ti.json / smilebeta.json saved at or
before it, so nothing from later in the day leaks in. A slot whose live.json did not move since the last slot (feed
stalled) is written with "stale": true and is not scored.

    python replay_readouts.py --date 2026-12-11          one day
    python replay_readouts.py --missing                  every archived day without a replay file (backfill)
    python replay_readouts.py --watch                    container mode: every night at 23:30 ET (CPU idle) replay the day
                                                         and any archived day still missing (backfill), then the goal
                                                         board + Telegram line, then health_report.nightly (page levels
                                                         to sd_levels, lateness line, Friday backup-map report); 0
                                                         vendor calls
Needs: playwright + Chromium (the official playwright image), the test server reachable at --page.
"""
import argparse, datetime as dt, gzip, json, os, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
ARCH = DATA / "test" / "archive"
OUTD = DATA / "test" / "replay"
PAGE_DEF = os.environ.get("TEST_PAGE_URL", "http://cvxmap-test:8898/cvx_cockpit_test.html")
SLOTS = [f"{h:02d}{m:02d}" for h in range(9, 16) for m in (0, 15, 30, 45) if (h, m) >= (9, 45)]   # 09:45 .. 15:45
HOOK = ("\nwindow.__T={st,get SB(){return SB;},x:(s)=>eval(s)};\n})();\n</script>\n</body>")
RULE = "replay-v1"


def _gz(p: Path) -> bytes:
    with gzip.open(p, "rb") as fh:
        return fh.read()


def _versions(day_dir: Path, name: str) -> list[tuple[str, Path]]:
    out = []
    for p in day_dir.glob(f"{name}_*.json.gz"):
        m = re.match(rf"{name}_(\d{{6}})\.json\.gz$", p.name)
        if m:
            out.append((m.group(1), p))
    return sorted(out)


def _as_of(vers: list[tuple[str, Path]], hhmm: str) -> Path | None:
    """newest version saved at or before the slot (+2 min); else the first of the day (the morning file)."""
    m = int(hhmm[:2]) * 60 + int(hhmm[2:]) + 2
    cut = f"{m // 60:02d}{m % 60:02d}59"
    best = None
    for stamp, p in vers:
        if stamp <= cut:
            best = p
    return best or (vers[0][1] if vers else None)


def slot_inputs(day: str) -> list[dict]:
    """day = YYYYMMDD -> [{slot, live, ti, sb}] for slots that have an archived live.json"""
    d = ARCH / day
    if not d.is_dir():
        return []
    tiv, sbv, abv = _versions(d, "ti"), _versions(d, "smilebeta"), _versions(d, "all_book")
    out = []
    for s in SLOTS:
        lp = d / f"live_{s}.json.gz"
        if lp.is_file():
            bp = d / f"book30_{s}.json.gz"   # 2026-12-17: archived from that day on (BX books); older days have none
            out.append({"slot": s, "live": lp, "ti": _as_of(tiv, s), "sb": _as_of(sbv, s), "b30": bp if bp.is_file() else None,
                        "ab": _as_of(abv, s)})   # 2026-12-21 every-expiry OI book (none before 12/22)
    return out


def replay_day(day: str, page_url: str, out_dir: Path = OUTD, browser=None) -> dict:
    from playwright.sync_api import sync_playwright
    ins = slot_inputs(day)
    res = {"date": day, "slots": len(ins), "written": 0, "stale": 0, "errors": 0}
    if not ins:
        return res
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f".readouts_{day}.jsonl.tmp"
    own = browser is None
    pw = sync_playwright().start() if own else None
    try:
        B = browser or pw.chromium.launch(args=["--disable-gpu", "--no-sandbox"])
        html = None
        last_ts = None
        with tmp.open("w", encoding="utf-8") as fo:
            for it in ins:
                live = _gz(it["live"])
                try:
                    ts = json.loads(live).get("ts")
                except Exception:
                    ts = None
                stale = ts is not None and ts == last_ts
                last_ts = ts
                ctx = B.new_context()
                p = ctx.new_page()
                errs = []
                p.on("pageerror", lambda e: errs.append(str(e)[:200]))

                def page_route(route):
                    nonlocal html
                    if html is None:
                        r = route.fetch()
                        h = r.text()
                        assert h.count("\n})();\n</script>\n</body>") == 1, "test page layout changed"
                        html = h.replace("\n})();\n</script>\n</body>", HOOK)
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                p.route(re.compile(r".*/cvx_cockpit_test\.html.*"), page_route)
                p.route(re.compile(r".*/live\.json.*"), lambda r: r.fulfill(status=200, content_type="application/json", body=live))
                if it["ti"]:
                    tib = _gz(it["ti"])
                    p.route(re.compile(r".*/ti\.json.*"), lambda r: r.fulfill(status=200, content_type="application/json", body=tib))
                if it["sb"]:
                    sbb = _gz(it["sb"])
                    p.route(re.compile(r".*/smilebeta\.json.*"), lambda r: r.fulfill(status=200, content_type="application/json", body=sbb))
                b30 = _gz(it["b30"]) if it.get("b30") else None
                p.route(re.compile(r".*/book30_live\.json.*"), (lambda r: r.fulfill(status=200, content_type="application/json", body=b30)) if b30 is not None
                        else (lambda r: r.fulfill(status=404, body="")))   # no archive = no volume (never today's file)
                ab = _gz(it["ab"]) if it.get("ab") else None
                p.route(re.compile(r".*/all_book\.json.*"), (lambda r: r.fulfill(status=200, content_type="application/json", body=ab)) if ab is not None
                        else (lambda r: r.fulfill(status=404, body="")))   # never today's file for an older day
                p.route(re.compile(r".*/(readout|note)$"), lambda r: r.fulfill(status=204))   # never post replay records live
                rec = None
                try:
                    p.add_init_script("try{ localStorage.setItem('tab','\"map\"'); }catch(e){}")
                    p.goto(page_url, wait_until="domcontentloaded", timeout=300000)
                    p.wait_for_function("()=>{ const T=window.__T; return T&&T.st.live&&T.st.live.SPX&&T.st.ti&&T.st.ti.near_book&&T.SB; }", timeout=300000)
                    if b30 is not None:   # the BX books need the slot's book30 loaded before the read-out
                        p.evaluate("()=>window.__T.x('tgbFetch()')")
                        p.wait_for_function("()=>!!window.__T.x('TGB.d')", timeout=30000)
                    if ab is not None:
                        p.evaluate("()=>window.__T.x('tgabFetch()')")
                        p.wait_for_function("()=>!!window.__T.x('TGAB.d')", timeout=30000)
                    rec = p.evaluate("()=>window.__T.x('tgReadoutAll()')")
                except Exception as e:
                    errs.append("load: " + str(e)[:200])
                finally:
                    ctx.close()
                row = {"slot": f"{int(it['slot'][:2])}:{it['slot'][2:]}", "replay": RULE, "live_file": it["live"].name,
                       "ti_file": it["ti"].name if it["ti"] else None, "sb_file": it["sb"].name if it["sb"] else None,
                       "b30_file": it["b30"].name if it.get("b30") else None,
                       "ab_file": it["ab"].name if it.get("ab") else None,
                       "stale": stale, "errors": errs[:5]}
                if rec:
                    rec.update(row)
                    row = rec
                else:
                    res["errors"] += 1
                res["stale"] += bool(stale)
                fo.write(json.dumps(row, separators=(",", ":")) + "\n")
                res["written"] += 1
        tmp.replace(out_dir / f"readouts_{day}.jsonl")
        if own:
            B.close()
    finally:
        if pw:
            pw.stop()
    return res


def archived_days() -> list[str]:
    return sorted(p.name for p in ARCH.glob("2*") if p.is_dir() and any(p.glob("live_*.json.gz")))


def _et_now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return dt.datetime.utcnow() - dt.timedelta(hours=5)


RUN_AT = (23, 30)   # 2026-12-12 (Mithil: the NAS limit is CPU): replays run when the box is idle, after cvx replay / letters


def watch(page_url: str):
    """Container loop: once a day after 23:30 ET replay today (and any missing day), then build the goal board."""
    done = None
    while True:
        n = _et_now()
        day = n.strftime("%Y%m%d")
        if n.hour * 60 + n.minute >= RUN_AT[0] * 60 + RUN_AT[1] and done != day:
            done = day
            todo = [d for d in archived_days() if not (OUTD / f"readouts_{d}.jsonl").is_file() or d == day]
            for d in todo:
                try:
                    print(dt.datetime.now().isoformat(timespec="seconds"), "replay", d, replay_day(d, page_url), flush=True)
                except Exception as e:
                    print("replay error", d, e, flush=True)
            try:   # the trading-intel image carries the repo + playwright, so the board is built right here
                import goal_board
                goal_board.main([])
            except Exception as e:
                print("goal_board error", e, flush=True)
            try:   # 2026-12-13 MAP health: page levels -> sd_levels, lateness line, Friday backup-map report
                import health_report
                print("health", health_report.nightly(day), flush=True)
            except Exception as e:
                print("health_report error", e, flush=True)
        time.sleep(60)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--page", default=PAGE_DEF)
    a = ap.parse_args(argv)
    if a.watch:
        watch(a.page)
        return 0
    days = [a.date.replace("-", "")] if a.date else []
    if a.missing:
        days += [d for d in archived_days() if not (OUTD / f"readouts_{d}.jsonl").is_file()]
    for d in days:
        print(d, replay_day(d, a.page), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
