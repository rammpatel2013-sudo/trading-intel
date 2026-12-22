"""TEST cockpit BX books (tg_books.js, 2026-12-17): one definition for every Map book = OI + today's volume for the
expiries in the window, never counting today's expiry or a contract twice. Runs the real module in Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MOD = ROOT / "scripts" / "cvxmap" / "test_cockpit" / "build" / "tg_books.js"
NODE = shutil.which("node")

HARNESS = r"""
let TG={bx:true,bxw:""}; const st={sym:"SPX",basis:"oiv",mapLed:false,tab:"map"}; let DAY="2026-12-17";
function wkDayISO(){ return DAY; } const _mapCaches=new Map(), WK_CACHE=new Map(); function render(){}
function load(k,d){ return d; } function dayNum(i){ return Date.parse(i+"T00:00:00Z")/864e5; }
__MOD__
TGB.at=Date.now();   // no fetch in the test
TGB.d={ts:"t1",syms:{SPX:{exps:[
  {e:"2026-12-17",set:"PM",dte:0,k:[7000],cV:[999],pV:[999]},                          // today: must never be used
  {e:"2026-12-18",set:"AM",dte:1,k:[7000],cV:[10],pV:[20],cVb:[4],cVs:[6],pVb:[15],pVs:[5]},
  {e:"2026-12-18",set:"PM",dte:1,k:[7000],cV:[1],pV:[2],cVb:[0],cVs:[1],pVb:[2],pVs:[0]},
  {e:"2026-12-21",set:"PM",dte:4,k:[7000,7005],cV:[3,7],pV:[4,0]}]}}};
const R=(e,set,k,cp,pp)=>({e,set,k,cp,pp,sg:0.2});
const rows=[R("2026-12-18","AM",7000,100,200),R("2026-12-18","PM",7000,30,40),R("2026-12-21","PM",7000,5,6),R("2026-12-23","PM",7000,1,1)];
const out={};
const pick=(book,basis)=>{ st.basis=basis; TGB_CUR=book; const r=tgbNear(rows); return r?r.map(x=>[x.e,x.set,x.k,x.cp,x.pp]):null; };
out.p1=pick("p1","oiv"); out.week=pick("week","oiv"); out.all=pick("all","oiv"); out.zero=pick("0dte","oiv");
out.oi=pick("all","oi"); out.ois=pick("p1","ois");
{ st.basis="vol"; TGB_CUR="all"; const z=rows.map(r=>Object.assign({},r,{cp:0,pp:0}));   // the page gives volume-only rows no OI
  out.vol=(tgbNear(z)||[]).map(x=>[x.e,x.set,x.k,x.cp,x.pp]); }
TG.bxw="week"; out.bxw=pick("all","oiv"); TG.bxw="";
TG.bx=false; st.basis="oiv"; TGB_CUR="p1"; out.off_same=tgbNear(rows)===rows; TG.bx=true;
DAY="2026-12-18"; TGB.m=null;
const fri=[R("2026-12-21","PM",7000,1,1),R("2026-12-24","PM",7000,1,1),R("2026-12-28","PM",7000,1,1)];
st.basis="oi"; TGB_CUR="week"; out.friday_week=(tgbNear(fri)||[]).map(x=>x.e);
DAY="2026-12-17"; out.oi_only={all:tgbOiOnly("all"),week:tgbOiOnly("week"),"0dte":tgbOiOnly("0dte")};
st.vol1="1"; st.basis="oiv"; out.v1={"0dte_oiv":tgbV1("0dte"),week:tgbV1("week"),all:tgbV1("all")}; st.basis="oi"; out.v1["0dte_oi"]=tgbV1("0dte");
st.ti={near_book:{SPX:{rows}}};
TGAB.d={ts:"a1",syms:{SPX:{spot:7000,exps:[{e:"2026-12-23",set:"PM",fb:1,k:[7000],c:[9],p:[9],iv:[0.1]},
  {e:"2027-01-15",set:"AM",fb:30.5,k:[7000,7100],c:[11,0],p:[22,0],iv:[0.15,0.14]}]}}};
out.far=tgbFarRows().map(r=>[r.e,r.set,r.k,r.cp,r.pp,r.exp_t,r.fb]);
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_books_windows_volume_and_no_double_count(tmp_path):
    js = tmp_path / "t.js"
    js.write_text(HARNESS.replace("__MOD__", MOD.read_text(encoding="utf-8")), encoding="utf-8")
    o = json.loads(subprocess.run([NODE, str(js)], capture_output=True, text=True, check=True).stdout)
    # Thursday 12/17: 0+1 = 12/18 AM + PM (separate contracts); Week = through Friday 12/18; All = whole morning book
    assert o["p1"] == [["2026-12-18", "AM", 7000, 110, 220], ["2026-12-18", "PM", 7000, 31, 42]]
    assert o["week"] == o["p1"]
    assert [r[0] for r in o["all"]] == ["2026-12-18", "2026-12-18", "2026-12-21", "2026-12-23"]
    assert o["all"][2][3:] == [8, 10] and o["all"][3][3:] == [1, 1]        # 12/23 has no volume in book30 -> OI only
    assert o["zero"] is None                                                 # 0DTE book: no week rows at all
    assert all(r[3] < 999 for r in o["all"])                                 # today's 999 never added anywhere
    assert [r[3:] for r in o["oi"]] == [[100, 200], [30, 40], [5, 6], [1, 1]]   # OI basis: no volume
    assert [r[3:] for r in o["vol"]] == [[10, 20], [1, 2], [3, 4]]          # Vol basis: today's volume only, no-volume rows drop
    assert o["ois"] == [["2026-12-18", "AM", 7000, 102, 210], ["2026-12-18", "PM", 7000, 31, 42]]   # + sells - buys / buys - sells
    assert o["bxw"] == o["week"]                                             # read-out window override
    assert o["off_same"] is True                                             # Original: production rows untouched
    assert o["friday_week"] == []                                            # 2026-12-21: last session -> Week = 0DTE
    # 2026-12-21 rules: All ignores the button (OI only), 0DTE and Week follow it; 0+1 volume only on the 0DTE book
    assert o["oi_only"] == {"all": True, "week": False, "0dte": False}
    assert o["v1"] == {"0dte_oiv": True, "0dte_oi": False, "week": False, "all": False}
    # far expiries: only past the morning book's last expiry, AM settles 09:30, OI kept per side
    assert o["far"] == [["2027-01-15", "AM", 7000, 11, 22, "2027-01-15T09:30", 30.5]]
