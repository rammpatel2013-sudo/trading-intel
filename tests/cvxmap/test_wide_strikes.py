"""2026-12-22: 0DTE strikes out to 4.5 expected moves (cvx_live.wide_book -> TEST Map tg_wide.js) and the charm / vanna colour."""
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CV = ROOT / "scripts" / "cvxmap"
sys.path.insert(0, str(CV))
import cvx_live as L            # noqa: E402

WIDE = CV / "test_cockpit" / "build" / "tg_wide.js"
PAGE = CV / "test_cockpit" / "cvx_cockpit_test.html"
NODE = shutil.which("node")
S, T = 7340.0, 390 / 525600.0


def _book(iv=0.25, lo=7040, hi=7645, junk=None):
    b = {}
    for k in range(lo, hi, 5):
        c, p = (max(L.bs76(S, k, T, iv, x), 0.0) for x in "CP")
        if junk and k in junk:
            p = junk[k]
        q = lambda x, n: {"bid_price": x, "ask_price": x, "oi": n, "volm": 2 * n}      # noqa: E731
        b[float(k)] = (q(c, 10), q(p, 20))
    return b


def _wide(iv=0.25, **kw):
    b = _book(iv, **kw)
    m = {(k, x): L.implied(L.mid(b[k][i]), S, k, T, x) for k in L.window_strikes(S, 5.0) for i, x in enumerate("CP")}
    return L.wide_book(S, 5.0, b, S, T, iv, m)


def test_reach_is_the_vol_adjusted_rule_and_never_under_the_old_window():
    w = _wide(0.25)
    assert w["reach"] == round(4.5 * S * 0.25 * math.sqrt(T), 1) and 200 < w["reach"] < 260
    assert _wide(0.08)["reach"] == 100.0
    assert _wide(0.40)["reach"] > w["reach"]


def test_the_range_can_widen_but_never_narrows():
    st = {}
    assert L.held_reach(st, "SPX", "d1", "09:20", 500.0) == 0.0          # pre-open quotes do not count
    assert L.held_reach(st, "SPX", "d1", "09:32", 260.0) == 260.0
    assert L.held_reach(st, "SPX", "d1", "14:00", 100.0) == 260.0
    assert L.held_reach(st, "SPX", "d1", "14:01", 300.0) == 300.0
    assert L.held_reach(st, "SPY", "d1", "14:01") == 0.0
    assert L.held_reach(json.loads(json.dumps(st)), "SPX", "d1", "15:00") == 300.0      # survives a restart
    assert L.held_reach(st, "SPX", "d2", "09:32") == 0.0
    b = _book(0.08)
    m = {(k, x): 0.08 for k in L.window_strikes(S, 5.0) for x in "CP"}
    assert L.wide_book(S, 5.0, b, S, T, 0.08, m, 260.0)["reach"] == 260.0


def test_only_strikes_outside_the_41_and_all_kept_for_older_minutes():
    w = _wide()
    assert min(abs(k - S) for k in w["k"]) == 105 and w["k"] == sorted(w["k"])
    assert w["k"][0] == 7040 and w["co"][0] == 10 and w["pv"][0] == 40
    m = L.wide_minute(w, S)
    assert set(m) == {"k", "s", "cv", "pv"} and max(abs(k - S) for k in m["k"]) <= w["reach"]


def test_a_junk_far_quote_cannot_blow_up_the_iv():
    clean, junk = _wide(), _wide(junk={7200: 30.0, 7100: 5.0})
    edge = clean["s"][clean["k"].index(7235)]
    assert max(junk["s"]) <= 1.5 * edge + 1e-3
    a, b = junk["s"][junk["k"].index(7205)], junk["s"][junk["k"].index(7200)]
    assert b - a <= 0.1 / 100 * 5 + 1e-3


def test_no_iv_no_strikes():
    assert L.wide_book(S, 5.0, _book(), S, T, 0.0, {}) is None


HARNESS = r"""
let TG={wx:true,rc:true}, MAP_T1=960; const FEED_END=960; const tmin=t=>+t.slice(0,2)*60+ +t.slice(3); const liveTobs=()=>720, earlySg=x=>x;
const mapCP=(k,co,po,cv,pv)=>[co+cv,-(po+pv)];
__MOD__
const d={spot:100,rows:[{k:99,cOI:1,pOI:1},{k:100,cOI:1,pOI:1}],w0:{reach:3,k:[90,97,98,102],s:[.5,.3,.2,.2],co:[9,7,8,2],po:[0,0,0,0],cv:[0,0,0,1],pv:[0,0,0,0]}};
const live=new Map(d.rows.map(r=>[r.k,r])), look=tgWideLook(d,live), inner=[{k:99,cp:1,pp:-1},{k:100,cp:1,pp:-1}], out={};
out.live=tgWideAdd(inner.slice(),null,d,look,0).map(r=>[r.k,r.cp]);
out.hist=tgWideAdd([{k:98}],{t:"10:00",x:95,w0:{k:[90,97],s:[.5,.3],cv:[5,0],pv:[0,0]}},d,look,0).map(r=>[r.k,r.cp]);
out.oi=look.get(98).cOI; out.old=tgWideAdd([{k:98}],{t:"10:00",x:95},d,look,0).length;
TG.wx=false; out.off=[tgWideLook(d,live)===live,tgWideAdd(inner.slice(),null,d,live,0).length];
out.sc=tgRawScale([[100,50,-1],[100,60,-1]],[600,602]); console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_page_module():
    r = subprocess.run([NODE, "-e", HARNESS.replace("__MOD__", WIDE.read_text(encoding="utf-8"))],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["live"] == [[97, 7], [98, 8], [99, 1], [100, 1], [102, 3]]      # 90 is past the reach of 3
    assert o["hist"] == [[90, 14], [97, 7], [98, None]] or o["hist"][:2] == [[90, 14], [97, 7]]
    assert o["oi"] == 8 and o["old"] == 1 and o["off"] == [True, 2]
    assert o["sc"] == {"pos": 100, "neg": 25}


def test_both_fixes_are_in_the_standard_and_the_page():
    h = PAGE.read_text(encoding="utf-8")
    assert "bx:true,wx:true,rc:true}" in h and "tgWideAdd(out,snap,d,look,fb)" in h and "rawC=true" in h
    assert '["bx0w",' in h and "Map fixes (TEST standard, 12/22)" in h


TABLE = r"""
const TG={e2:true}; let SB={generated:"g",dte0:{edges_pct:[-2,-1,0,1,2],beta:[-3,-2.5,-2,-1.6,-1.2,-1]},multi:null}; const st={live:{}};
__FUNCS__
const old=(k,s0,S)=>{ const n=64,h=(S-s0)/n; let t=0; for(let i=0;i<=n;i++){ const x=s0+h*i,w=(i===0||i===n)?1:(i%2?4:2); t+=w*tgSmoothAt(100*(k/x-1),0)/x; } return t*h/3; };
let d=0,e=0; for(const k of [6900,7200,7390,7400,7600,8000]) for(const S of [7250,7399,7401,7500]){ d=Math.max(d,Math.abs(tgShadowSg({k,sg:9,s0:7400,dte:0},S)-9-old(k,7400,S)));
  e=Math.max(e,Math.abs(tgBetaSmooth(k,S,0)-tgSmoothAt(100*(k/S-1),0))); }
const a=tgBetaSmooth(7400,7400,0); SB={generated:"h",dte0:{edges_pct:[-2,-1,0,1,2],beta:[-6,-5,-4,-3.2,-2.4,-2]},multi:null};
console.log(JSON.stringify([d,e,tgBetaSmooth(7400,7400,0)/a]));
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_smile_path_table_gives_the_same_answer_as_the_slow_sum():
    src = (WIDE.parent / "tg_module.js").read_text(encoding="utf-8")
    a, b = src.index("function tgCentres("), src.index("/* D1: db/dS")
    c, d = src.index("function tgShadowSg("), src.index("function greekColTG(")
    r = subprocess.run([NODE, "-e", TABLE.replace("__FUNCS__", src[a:b] + src[c:d])],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    iv, beta, new_file = json.loads(r.stdout)
    assert iv < 1e-5 and beta < 1e-4 and abs(new_file - 2) < 1e-6       # a new beta file replaces the table
