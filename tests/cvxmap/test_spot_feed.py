"""Fast spot v2 (2026-12-01): source pick rules of scripts/cvxmap/spot_feed.py + the page overlay (node)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("spot_feed", ROOT / "scripts" / "cvxmap" / "spot_feed.py")
SF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SF)
NOW = 1_000_000.0


def test_spx_cvforge_first_then_forward_with_measured_gap():
    gap: dict = {}
    o = SF.pick("SPX", (7400.0, NOW - 1), (7404.4, NOW - 1), NOW, gap)
    assert o == {"px": 7400.0, "src": "cvforge", "age": 1.0} and round(gap["SPX"], 2) == -4.4
    o = SF.pick("SPX", None, (7406.4, NOW - 2), NOW, gap)          # CVForge down: forward minus the gap
    assert o["src"] == "od" and abs(o["px"] - 7402.0) < 1e-6


def test_spx_forward_never_used_without_a_gap():
    o = SF.pick("SPX", None, (7406.4, NOW - 2), NOW, {})
    assert o["src"] == "stale" and o["px"] == 7406.4


def test_spy_optionsdata_first_and_stale_sources_skipped():
    gap: dict = {}
    o = SF.pick("SPY", (738.10, NOW - 1), (738.12, NOW - 1), NOW, gap)
    assert o["src"] == "od" and abs(o["px"] - 738.10) < 1e-9        # gap (-0.02) taken out
    o = SF.pick("SPY", (738.30, NOW - 2), (738.12, NOW - 300), NOW, gap)   # optionsdata frozen -> CVForge
    assert o["src"] == "cvforge" and o["px"] == 738.30
    o = SF.pick("QQQ", None, (667.0, NOW - 999), NOW, {})
    assert o["src"] == "stale"


def test_od_forward_nearest_expiry():
    rows = [{"record": "term", "forward": "7410", "tau_minutes": "5000", "calc_time": "2000000000"},
            {"record": "term", "forward": "7404", "tau_minutes": "100", "calc_time": "1000000000"},
            {"record": "underlying_analytics", "forward": "", "tau_minutes": ""}]
    assert SF.od_forward(rows) == (7404.0, 1.0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_overlay_draws_line_chip_and_stale(tmp_path):
    js = (ROOT / "scripts" / "cvxmap" / "test_cockpit" / "build" / "tg_spot.js").read_text(encoding="utf-8")
    harness = r"""
const ops=[]; const els={tgFsO:{}, tgFsHdr:{innerHTML:"",textContent:""}, tgFsBtn:{setAttribute(){},addEventListener(){}}};
const document={getElementById:id=>els[id]||null};
const ctx=new Proxy({},{get:(o,k)=>k in o?o[k]:(...a)=>ops.push([k,...a]),set:(o,k,v)=>{o[k]=v; return true;}});
function fitCanvas(){ return {ctx,w:800,h:400}; }
function polyline(c,pts){ ops.push(["poly",pts.length]); }
function load(k,d){ return d; } function save(){}
function fmtN(v,d){ return Number(v).toFixed(d); }
const st={sym:"SPX",tab:"flow",live:{SPX:{spot:7396.0}}};
function liveClock(){ return {date:"2026-12-01"}; }
let geo={padT:18,padB:22,padL:26,padR:56,w:800,h:400,t0:600,t1:900,X:t=>26+(t-600)/300*718,Yk:k=>18+(7420-k)*8};
""" + js + r"""
st.fsOn=true; const t=Date.now()/1000;
TG_FS.d={t:t-1,day:"2026-12-01",SPX:{px:7401.5,src:"cvforge",age:0.2}};
TG_FS.tail={tail:{SPX:[[780,7400],[781,7401.5]]}};
tgFsPaint();
const y=geo.Yk(7401.5);
const line=ops.find(o=>o[0]==="lineTo"&&Math.abs(o[2]-y)<1e-9);
const chip=els.tgFsHdr.innerHTML;
const out={line:!!line, poly:ops.some(o=>o[0]==="poly"&&o[1]===2), chip_px:chip.includes("7401.50"), gap:chip.includes("map 5.50 below")};
ops.length=0; TG_FS.d.t=t-60; tgFsPaint(); out.stale=els.tgFsHdr.innerHTML.includes("stale");
st.fsOn=false; ops.length=0; tgFsPaint(); out.off_clear=ops.every(o=>o[0]==="clearRect") && els.tgFsHdr.textContent==="";
console.log(JSON.stringify(out));
"""
    f = tmp_path / "h.js"
    f.write_text(harness, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    import json

    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"line": True, "poly": True, "chip_px": True, "gap": True, "stale": True, "off_clear": True}, got


def test_day_trade_names_from_todays_file_only_20261202(tmp_path):
    import json

    f = tmp_path / "daytrade.json"
    f.write_text(json.dumps({"day": "2026-12-02", "names": [{"symbol": s} for s in "BE SN XYZ LSCC WSM EXTRA".split()]}))
    SF._DT.update(at=0.0, names=[])
    assert SF.dt_names(str(f), "2026-12-02") == ["BE", "SN", "XYZ", "LSCC", "WSM"]          # max 5
    SF._DT.update(at=0.0)
    assert SF.dt_names(str(f), "2026-12-03") == []                                         # yesterday's file: none
    assert SF.od_only((229.5, NOW - 1), NOW) == {"px": 229.5, "src": "od", "age": 1.0}
    assert SF.od_only((229.5, NOW - 60), NOW)["src"] == "stale"
