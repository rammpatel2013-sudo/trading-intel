"""D18 header price (2026-12-12): tg_price.js on the test cockpit - Live -> Calculated live -> close, chip, stale."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_header_names_source_age_and_stale(tmp_path):
    js = (ROOT / "scripts" / "cvxmap" / "test_cockpit" / "build" / "tg_price.js").read_text(encoding="utf-8")
    # the clock is frozen inside the harness: on a busy laptop the "40 s" / "2 s" ages could tick over (12/18 flake)
    harness = r"""
const _T0=Date.now(); Date.now=()=>_T0;
const els={spot:{textContent:"6,800.00"},tgPxChip:{innerHTML:""},chg:{textContent:"",className:""}};
const document={getElementById:id=>els[id]||null};
const st={sym:"SPX",live:{ts:new Date(Date.now()-40000).toISOString()}};
function liveClock(){ return {date:"2026-12-11"}; }
""" + js + r"""
const t=Date.now()/1000, out={};
TG_PX.d={t:t-1,day:"2026-12-11",syms:{SPX:{last_close:6800,header:{px:6834,name:"live",label:"Live price",src:"schwab",age:1}}}};
tgPxHdr(6830.5,{src:"OI book"});
out.live_px=els.spot.textContent; out.live_chip=els.tgPxChip.innerHTML.includes("Live price")&&els.tgPxChip.innerHTML.includes("Schwab · 2 s");
out.pull=els.tgPxChip.innerHTML.includes("Last pull price 6,830.50 (40 s)"); out.chg=els.chg.textContent;
TG_PX.d.syms.SPX.header={px:6850,name:"calculated_live",label:"Calculated live price",src:"last close x ES move",age:3};
tgPxPaint(); out.calc=els.spot.textContent+"|"+els.tgPxChip.innerHTML.includes("Calculated live price");
els.spot.textContent="6,830.50"; TG_PX.d.t=t-60; tgPxPaint();
out.stale=els.spot.textContent+"|"+els.tgPxChip.innerHTML.includes("stale");
TG_PX.d.t=t-1; TG_PX.d.day="2026-12-10"; tgPxPaint(); out.other_day=els.tgPxChip.innerHTML.includes("stale");
console.log(JSON.stringify(out));
"""
    f = tmp_path / "h.js"
    f.write_text(harness, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"live_px": "6,834.00", "live_chip": True, "pull": True, "chg": "+0.50% vs Last close · OI book",
                   "calc": "6,850.00|true", "stale": "6,830.50|true", "other_day": True}, got
