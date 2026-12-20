"""fuel_live.py - created 2026-12-20. Writes data/fuel.json and copies fuel_page.html to
data/fuel.html for the cockpit Fuel tab and the Read tab strip. Called once a minute from
sd_live.py's loop (container cvxmap-sdlive, 09:10-16:20: no new container, no DSM task). A point
every 5 minutes; the read itself is trading_intel/greeks/fuel.py.

Run alone (one pass, for a check):  python scripts/cvxmap/fuel_live.py --once
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))

from trading_intel.greeks import fuel as F  # noqa: E402, N812

DATA = Path(os.environ.get("DASH_DIR", HERE / "data"))
OUT = DATA / "fuel.json"
PAGE_SRC = HERE / "fuel_page.html"
PAGE_OUT = DATA / "fuel.html"


def _read(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


class State:
    def __init__(self) -> None:
        self.track = F.FuelTrack()
        self.page_copied = False
        self.extra: dict = {}
        self.extra_day = None


def spot_and_line(res: dict) -> tuple[float | None, float | None]:
    b = ((res or {}).get("books") or {}).get("SPX") or {}
    vz = ((b.get("0dte") or {}).get("vanna_zero") or {}).get("price")
    return b.get("spot"), vz


def step(now: dt.datetime, res: dict, st: State, legs_from_book30: Callable) -> bool:
    """One minute. Returns True when a point was added and fuel.json written."""
    if not st.page_copied and PAGE_SRC.exists():
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PAGE_SRC, PAGE_OUT)
        except Exception as exc:
            print("fuel.page_copy_failed", str(exc)[:120], flush=True)
        st.page_copied = True
    day = now.date()
    if st.track.day != day:
        st.track.reset(day)
        st.track.load(_read(OUT), day)
    if not st.track.due(now):
        return False
    spot, vz = spot_and_line(res)
    legs30 = legs_from_book30(_read(DATA / "book30_live.json") or {}, "SPX")
    shares = None
    try:
        from trading_intel.config import Settings
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(Settings())() as s:
            shares = F.crowd_shares(s, day)
            if st.extra_day != day:
                st.extra = {"bottom_watch": F.bottom_watch(s)}
                st.extra_day = day
    except Exception as exc:
        print("fuel.db_failed", str(exc)[:160], flush=True)
    st.track.add(now, spot, vz, legs30, shares)
    try:
        st.extra["vanna_ending"] = F.vanna_ending(legs30, float(spot), day) if spot else None
    except Exception:
        st.extra["vanna_ending"] = None
    out = st.track.to_json(now, st.extra)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, separators=(",", ":"), default=str), encoding="utf-8")
    os.replace(tmp, OUT)
    return True


def replay(src: Path) -> int:
    """A saved day -> data/fuel.json + data/fuel.html, so the tab shows something before the first
    live day (2026-12-20 ship: Thu 12/17). The live loop ignores a file from another day."""
    d = json.loads(src.read_text(encoding="utf-8"))
    pts = d["points"]
    day = dt.date(2026, 12, 17) if "20261217" in src.name else dt.date(2026, 12, 15)
    tr = F.FuelTrack()
    tr.day, tr.base_at = day, "10:00"
    for p in pts:
        tr.points.append(dict(p))
        j = F.judge(tr.points, len(tr.points) - 1)
        tr.points[-1]["v"] = [j.get("c1"), j.get("c2")] if j.get("mode") else None
    last = dt.datetime.combine(day, dt.time(16, 0))
    out = tr.to_json(last, {"bottom_watch": None, "vanna_ending": None})
    out["status"] = f"replay of {day:%a %m/%d} - live from the next session 09:45"
    DATA.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, separators=(",", ":"), default=str), encoding="utf-8")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, PAGE_OUT)
    print("fuel replay written:", OUT, len(pts), "points", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    sys.path.insert(0, str(HERE))
    import sd_live

    from trading_intel.greeks import defs as D  # noqa: N812
    from trading_intel.timeutils import eastern_now

    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument(
        "--replay",
        help="write fuel.json from a saved day (tests/fixtures/fuel_*.json) + copy the page",
    )
    a = ap.parse_args(argv)
    if a.replay:
        return replay(Path(a.replay))
    now = eastern_now().replace(second=0, microsecond=0)
    now = now.replace(minute=now.minute - now.minute % F.POINT_MIN)
    res = sd_live.one_pass(now, {}, D.LAST_RESORT)
    res.pop("_legs0", None)
    st = State()
    st.track.reset(now.date())
    st.track.load(_read(OUT), now.date())
    if st.track.points and st.track.points[-1]["t"] == now.strftime("%H:%M"):
        st.track.points.pop()
    print(
        "fuel written" if step(now, res, st, sd_live.legs_from_book30) else "fuel: not due",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
