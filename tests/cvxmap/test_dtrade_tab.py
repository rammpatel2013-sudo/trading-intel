"""Day trade tab (2026-12-02): tg_dtrade.js cards, chart and events from daytrade.json + price.json (node harness;
price.json replaced spot.json 2026-12-12 with the D18 price owner)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_tab_cards_live_price_chart_and_events(tmp_path):
    js = (ROOT / "scripts" / "cvxmap" / "test_cockpit" / "build" / "tg_dtrade.js").read_text(encoding="utf-8")
    harness = r"""
const ops=[]; const els={};
function mk(id){ return els[id]||(els[id]={id,innerHTML:"",textContent:"",style:{},_key:null}); }
const document={getElementById:id=>id==="tgDtRoot"||els[id]?mk(id):(id.startsWith("dt")?mk(id):null)};
const window={addEventListener(){}};
const ctx=new Proxy({},{get:(o,k)=>k in o?o[k]:(...a)=>ops.push([k,...a]),set:(o,k,v)=>{o[k]=v; return true;}});
function fitCanvas(){ return {ctx,w:600,h:230}; }
function polyline(c,pts){ ops.push(["poly",pts.length]); }
const st={tab:"dtrade"};
""" + js + r"""
const t=Date.now()/1000;
TG_DT.d={day:"2026-12-02",ts:"2026-12-02T14:30",names:[
  {symbol:"BE",why:"bo20 score 11.2",price:229.3,prev_close:220,prev_high:228,prev_low:214,or30:[226,221],relvol:1.8,
   cw_k:230,cw_read:"test",pw_k:225,pw_read:"-",bars:[[570,222],[600,224],[700,229],[869,229.3]]},
  {symbol:"WSM",why:"bd20 score 7.8",price:180,prev_close:185,prev_high:190,prev_low:181,or30:[186,182],relvol:1.1,bars:[[570,184],[860,180]]}],
  events:[{ts:"2026-12-02T10:40",symbol:"BE",kind:"or30_bo",price:226.1,detail:"above 30-min range 226"},
          {ts:"2026-12-02T11:02",symbol:"WSM",kind:"pdl_bd",price:180.9,detail:"below yesterday's low 181"}]};
TG_DT.s={t:t-1,day:"2026-12-02",syms:{BE:{live:{px:229.55,src:"schwab",age:0.8,fresh:true}},WSM:{live:{px:179.9,src:"schwab",age:400,fresh:false}}}};
tgDtRender();
const out={cards:(els.tgDtRoot.innerHTML.match(/class="dtcard"/g)||[]).length,
  be_px:els.dtPx_BE.textContent, be_fast:els.dtAge_BE.textContent.startsWith("Live · Schwab"), be_chg:els.dtChg_BE.textContent,
  wsm_px:els.dtPx_WSM.textContent, wsm_slow:els.dtAge_WSM.textContent,
  be_tags:els.dtTags_BE.innerHTML.includes("above OR")&&els.dtTags_BE.innerHTML.includes("above PDH")&&els.dtTags_BE.innerHTML.includes("CW 230 test"),
  wsm_tags:els.dtTags_WSM.innerHTML.includes("below OR")&&els.dtTags_WSM.innerHTML.includes("below PDL"),
  polys:ops.filter(o=>o[0]==="poly").map(o=>o[1]),
  ev_first:els.dtEv.innerHTML.indexOf("WSM")<els.dtEv.innerHTML.indexOf("BE"),
  head:els.dtHead.innerHTML.includes("Live price")};
TG_DT.s.t=t-60; ops.length=0; tgDtRender(); out.stale_px=els.dtPx_BE.textContent; out.stale_age=els.dtAge_BE.textContent;
console.log(JSON.stringify(out));
"""
    f = tmp_path / "h.js"
    f.write_text(harness, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got == {"cards": 2, "be_px": "229.55", "be_fast": True, "be_chg": "+4.34%", "wsm_px": "180.00",
                   "wsm_slow": "1-min", "be_tags": True, "wsm_tags": True, "polys": [4, 2],
                   "ev_first": True, "head": True, "stale_px": "229.30", "stale_age": "1-min"}, got
