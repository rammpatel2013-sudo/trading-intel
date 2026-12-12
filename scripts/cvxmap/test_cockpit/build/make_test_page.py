"""Build scripts/cvxmap/test_cockpit/cvx_cockpit_test.html from the production cockpit (2026-11-08).
Every edit is an exact, single-occurrence replacement; the script stops if production text is not as expected.
2026-11-09: MAP toggles only. 2026-11-13: + the Delta map (tg_delta.js, right pane "Delta", section 14). 2026-11-13 (afternoon): + Strike lines on the Flow map and the Zero line on the right Vanna / Charm map (tg_lines.js, section 15). The Density (DN1-DN6) and VIX (VX1/VX2) toggles moved to the production page as options
(OFF by default), so the test page simply inherits them from production; tg_den.js / tg_vix.js are gone.
2026-11-13 (evening): production gained the Map > Gamma "Hedge" curve (OFF by default, display only); the test page inherits it - no test-side edit.
2026-11-13 (night): production read-out fix (Change on the right: the read uses the real charm map; a blocked Change map is never read) - inherited, no test-side edit.
2026-11-13 (night, later): + Short strikes marker sm-v0 (tg_strike.js, section 18). 2026-11-13 (night): + the Map > Gamma Profile button (tg_profile.js, section 16): whole-book gamma profile, Full vs Ex-0DTE, from profile_SPX.json; + the ES hedge table under it (VS step 3); + the tape-signed line (VS step 4); + charm by expiry + red flag (VS step 5); + close odds + 3 calibration checks (VS step 6).
2026-11-14 (O3, code audit A1/A2/A4): production page loading changed (no-cache "changed?" polls, minute log merged from
flow_tail.json, polls paused while the tab is hidden) - data loading only, inherited, no test-side edit.
2026-11-14 (later): production VIX tab gained the "Vol board" option (vf-v2 fade signal card, vol across markets as
cards, VIX curve, vol funds; OFF by default, display only, reads volx.json) - inherited, no test-side edit.
2026-11-14 (evening): the Vol board gained the day tells ("Calm drop", "Rally + fear up") and the VIX futures basis
line under the VIX curve (cheap to enter / normal / crowded & expensive; volx.json board.tells) - inherited, no
test-side edit.
2026-11-19: production promoted the A5 half-day clock (earlyCloseMin / clockSync / earlySg); the test page
keeps its own A5 + B2 toggles, so production's two clockSync() calls are removed here and mapRowsAt keeps tgRowSg.
2026-11-19 (night): + the VIX map STRIKE MAP, redesign C1 + C2 (tg_vixmap.js, section 19): rows = listed VIX strikes, strike book
every 30 min, role labels, hover card, 5-min candles, price tag, contours + pills. VIX tab, OFF by default, display only.
2026-11-19 (night, later): + the Flow panel F1-F3 (tg_flowpanel.js, section 20), Flow tab, OFF by default, display only.
2026-11-20: + BQ Book clean (tg_book.js, toggle bq in tg_module.js, section 21): 08:35 Week book IV cleaned with provenance.
2026-11-21: + ORBS+ (tg_orbsplus.js, section 22): Ridge / Flip (OI + vol) / Walls $ (OI + signed) / Notes / Strip (charm + push bars) on the Orbs tab, OFF by default.
Usage: python make_test_page.py <production cvx_cockpit.html> <out.html>2026-11-28: production 0DTE book at its forward (build-queue 0a, mf0Basis in mapRowsAt) - inherited; step 6 matches the
push line only.
2026-12-03: + LAD strike ladder (tg_ladder.js, section 28): Map middle panel New / Old, test defaults.
2026-12-07: + BR Book read (tg_bookread.js, section 29): button "Book read" next to Building, card under the map (big-line badge, signed
flip vs VolSignals, gamma at named levels, calm-v0 check, Fed-day card). OFF by default, display only.
2026-11-21: + C3 + C4 in the same file (no new hooks): 60-session demand / supply zones + dated naked POCs from the vixmap
file's "zones", per-minute VIX option volume bars, and a whales-vs-crowd pane (lots) + tape box from vix_whales_live.json
(whales feed). Only while the Strike map is ON; off = nothing drawn or fetched.
"""
import sys, hashlib, os, json
src, out = sys.argv[1], sys.argv[2]
P = open(src, encoding="utf-8").read()
PROD_SHA = hashlib.sha256(P.encode("utf-8")).hexdigest()
# 2026-12-02: the expected hash is read from LOCK.json (was a hard-coded prefix that every re-lock had to move by hand)
LOCKED = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "LOCK.json"), encoding="utf-8"))["files"]["scripts/cvxmap/cvx_cockpit.html"]
assert PROD_SHA == LOCKED, "production page is not the locked version: " + PROD_SHA[:16] + " vs LOCK.json " + LOCKED[:16]
HERE = os.path.dirname(os.path.abspath(__file__))
MOD = open(os.path.join(HERE, "tg_module.js"), encoding="utf-8").read()
UI = open(os.path.join(HERE, "tg_ui.js"), encoding="utf-8").read()
DL = open(os.path.join(HERE, "tg_delta.js"), encoding="utf-8").read()   # 2026-11-13 Delta map
LN = open(os.path.join(HERE, "tg_lines.js"), encoding="utf-8").read()   # 2026-11-13 Strike lines + Zero line
PF = open(os.path.join(HERE, "tg_profile.js"), encoding="utf-8").read()   # 2026-11-13 (night) VS step 2: whole-book gamma profile
CO = open(os.path.join(HERE, "tg_color.js"), encoding="utf-8").read()   # 2026-11-13 (overnight) #87 Color strip
SM = open(os.path.join(HERE, "tg_strike.js"), encoding="utf-8").read()   # 2026-11-13 (night) Short strikes marker sm-v0
VS = open(os.path.join(HERE, "tg_vixmap.js"), encoding="utf-8").read()   # 2026-11-19 VIX map Strike map (C1 + C2)
FP = open(os.path.join(HERE, "tg_flowpanel.js"), encoding="utf-8").read()   # 2026-11-19 Flow panel F1-F3
OP = open(os.path.join(HERE, "tg_orbsplus.js"), encoding="utf-8").read()   # 2026-11-21 Orbs+ (replay features live)
BK = open(os.path.join(HERE, "tg_books.js"), encoding="utf-8").read()   # 2026-11-25 Books 30d (MAP +-300, Week 1-7, All to 31 days)
FS = open(os.path.join(HERE, "tg_spot.js"), encoding="utf-8").read()   # 2026-12-01 Fast spot v2 (display only)
DT = open(os.path.join(HERE, "tg_dtrade.js"), encoding="utf-8").read()   # 2026-12-02 Day trade tab (top 5, live price)
GB = open(os.path.join(HERE, "tg_gb1.js"), encoding="utf-8").read()   # 2026-12-02 GB1 building strike + zero gamma (display only)
LD = open(os.path.join(HERE, "tg_ladder.js"), encoding="utf-8").read()   # 2026-12-03 LAD strike ladder, middle panel (display only)
BR = open(os.path.join(HERE, "tg_bookread.js"), encoding="utf-8").read()   # 2026-12-07 BR book read card (display only)
SD = open(os.path.join(HERE, "tg_sd.js"), encoding="utf-8").read()   # 2026-12-12 SD new definitions card (display only)
MOD = MOD.replace("__TG_PAGE_V__", "test-" + hashlib.sha256((MOD + UI + DL + LN + PF + CO + SM + VS + FP + OP + BK + FS + DT + GB + LD + BR + SD).encode("utf-8")).hexdigest()[:12])
H = P
def rep(old, new, count=1):
    global H
    n = H.count(old)
    assert n == count, "expected %d of %r, found %d" % (count, old[:90], n)
    H = H.replace(old, new)

CSS = """<style>
.app{grid-template-rows:auto auto auto 1fr}   /* TEST: the bar is the first row */
.tgbar{background:#ffcc00;color:#000;padding:6px 10px;font:600 14px system-ui,sans-serif;border-bottom:3px solid #000;display:grid;gap:4px}
body.hmin #tgBar{display:none!important}   /* TEST 2026-12-03 (Mithil 10:13 "collapse that yellow on top and this all selector"): the top arrow also hides the yellow bar */
body.hmin main.tab .phead>*:not(h2):not(#liveBtn){display:none!important}   /* ... and every chart's option rows + hints (title stays; arrow again = all back) */
body.hmin main.tab .phead{padding-top:3px;padding-bottom:1px}
.tgbar .tg1{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px}
.tgbar .tg2{display:flex;flex-wrap:wrap;gap:4px}
.tgbar .tg3{font-weight:700;min-height:1em}
.tgb{font:600 13px system-ui,sans-serif;background:#fff;color:#000;border:2px solid #000;border-radius:4px;padding:3px 7px;cursor:pointer}
.tgb.on{background:#000;color:#ffcc00}
.tgb .tid{font-family:ui-monospace,Consolas,monospace;font-weight:800}
.tgb .v0{background:#c00;color:#fff;border-radius:3px;padding:0 3px;font-size:11px}
.tgall{background:#c00;color:#fff;border:2px solid #000;font:800 14px system-ui,sans-serif;padding:4px 10px;border-radius:4px;cursor:pointer}
.tgprod{color:#000;font-weight:800;text-decoration:underline}
.tgt{font-size:17px;letter-spacing:.05em}
.tgnote{display:inline-flex;gap:4px;align-items:center}
#tgRead{width:min(340px,60vw);font:14px system-ui,sans-serif;padding:3px 6px;border:2px solid #000;background:#fff;color:#000}
#tgReadBtn{font:700 13px system-ui,sans-serif;border:2px solid #000;background:#fff;color:#000;border-radius:4px;padding:3px 8px;cursor:pointer}
.tgsec{border:2px dashed #ffcc00 !important}
.tgprof{border:2px dashed #ffcc00;margin:6px 0;padding:8px 10px;background:#0b0f14;color:#f2f5f8;font:16px system-ui,sans-serif}
.tgprof .pf1{font-size:17px;margin-bottom:3px} .tgprof .pf2{font-size:17px;margin:2px 0} .tgprof .pf3{font-size:15px;color:#dfe6ee;margin-top:4px}
.tgprof .pfS{color:#3ddc84;font-weight:800} .tgprof .pfF{color:#3fd0ff;font-weight:800} .tgprof .pfE{color:#ffa64d;font-weight:800} #tgProfC{width:100%;display:block;margin-top:6px;cursor:crosshair}
#tgProfOdds{margin-top:8px} #tgProf .pfob{display:flex;gap:2px;margin:5px 0;height:54px} #tgProf .pfobb{display:flex;flex-direction:column;justify-content:center;align-items:center;color:#000;border-radius:3px;overflow:hidden;min-width:0} #tgProf .pfobb b{font-size:18px} #tgProf .pfobb span{font-size:13px;white-space:nowrap} #tgProf .pfcal{font-size:16px;line-height:1.5;margin-top:3px} #tgProfCharm{margin-top:8px} #tgProfCharmC{width:100%;display:block;margin-top:4px;cursor:crosshair} #tgProf .pfrf{color:#ff8080;font-weight:600} #tgProf .pfok{color:#7be3a6} #tgProf .pfclk{font-size:15px;margin-top:3px} #tgProf .pfck{display:inline-block;margin-right:10px} #tgProfHedge{margin-top:6px} #tgProfHedge .pfht{font-size:16px} #tgProfHedge .pfhrow{display:flex;flex-wrap:wrap;gap:6px;margin:5px 0} #tgProfHedge .pfh{border:1px solid #556;border-radius:5px;padding:5px 9px;min-width:150px;background:#111820} #tgProfHedge .pfhm{font-size:15px;color:#e8edf2} #tgProfHedge .pfhv{font-size:20px;font-weight:800} #tgProfHedge .pfhx{font-size:15px;font-weight:600} #tgProfHedge .pfhs{font-size:17px}
#tgProf{grid-column:1/-1} #tabMap.pfon{grid-template-rows:auto minmax(0,1fr)} body.phone #tabMap.pfon{grid-template-rows:auto 420px 300px 420px}
#tgFp{margin-top:8px} #tgFpC{width:100%;height:340px;display:block;margin-top:6px}
.tgcolor{border:2px dashed #ffcc00;margin:4px 6px;padding:6px 8px;background:#0b0f14;color:#f2f5f8;font:15px system-ui,sans-serif} .tgcolor #tgColorHead{line-height:1.4} .tgcolor i{font-style:normal;color:#C9D4E3} #tabMap #tgColorC{width:100%;height:110px;display:block;margin-top:4px;cursor:crosshair}
.tgopseg{display:inline-flex;gap:2px;background:var(--pane);border:1px solid var(--rule);border-radius:7px;padding:2px}
.tgopseg button{border:0;background:transparent;color:#C9D6E6;font:600 16px var(--font);padding:5px 11px;border-radius:5px;cursor:pointer}
.tgopseg button[aria-pressed=true]{background:#1F8FC4;color:#fff}
.tgop{border:1px dashed #ffcc00;border-radius:8px;margin-top:8px;padding:6px 8px;font-size:16px;line-height:1.5;color:#fff;background:var(--pane)}
.tgop canvas{display:block;width:100%;height:260px;margin-top:4px}
#tabDtrade{overflow-y:auto;padding:8px 10px;color:#f2f5f8;font:15px system-ui,sans-serif}
#tabDtrade .dthead{font-size:16px;margin:2px 0 8px} #tabDtrade .dthead span{color:#c9d4e3}
#tabDtrade .dtgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(440px,1fr));gap:10px}
body.phone #tabDtrade .dtgrid{grid-template-columns:1fr}
#tabDtrade .dtcard{background:var(--pane);border:1px solid var(--rule);border-radius:9px;padding:8px 10px}
#tabDtrade .dtc1{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap} #tabDtrade .dtsym{font-size:22px;letter-spacing:.03em}
#tabDtrade .dtpx{font-size:24px;font-variant-numeric:tabular-nums} #tabDtrade .dtchg{font-size:16px;font-weight:700} #tabDtrade .dtage{font-size:13px;color:#8a94a3}
#tabDtrade .dtwhy{font-size:13px;color:#9aa6b6;margin:2px 0 4px} #tabDtrade .dtc2{display:flex;flex-wrap:wrap;gap:5px;align-items:center;font-size:14px}
#tabDtrade .dtchip{border:1px solid #556;border-radius:5px;padding:1px 6px;font-weight:600} #tabDtrade .dtwall{margin-left:4px;font-weight:600}
#tabDtrade canvas.dtc{display:block;width:100%;height:230px;margin-top:6px}
#tabDtrade .dtev{margin-top:12px} #tabDtrade .dtev ul{list-style:none;padding:0;margin:4px 0;columns:2 360px} #tabDtrade .dtev li{margin:2px 0;break-inside:avoid}
#tabDtrade .dtt{color:#8a94a3;font-variant-numeric:tabular-nums} #tabDtrade .dtsub{color:#8a94a3;font-size:13px}
</style>"""

# 1. title + bar
rep("<title>SPX Cockpit</title>", "<title>TEST · SPX Cockpit</title>")
rep('<body>\n<div class="app">', '<body>\n' + CSS + '\n<div class="app">\n<div id="tgBar" class="tgbar">TEST COCKPIT loading…</div>')
# 2. map clock: MAP_T1 becomes the axis end (A5 may move it); TG_GEND = greek clock end
rep("let MAP_T1 = 16*60; const MAP_T0 = 8*60, MAP_STEP = 2, MAP_SUB = 2, MAP_OPEN = 9*60+30;   // MAP_T1 is let: A5 half-day clock (2026-11-19)",
    "let MAP_T1 = 16*60; const MAP_T0 = 8*60, MAP_STEP = 2, MAP_SUB = 2, MAP_OPEN = 9*60+30;   // TEST: MAP_T1 is let (A5)")
# 3. module after PHI
anchor = "const PHI = x => Math.exp(-x*x/2)*0.398942280401433;\n"
rep(anchor, anchor + MOD + "\n" + DL + "\n" + LN + "\n" + PF + "\n" + CO + "\n" + SM + "\n" + VS + "\n" + FP + "\n" + OP + "\n" + BK + "\n" + FS + "\n" + DT + "\n" + GB + "\n" + LD + "\n" + BR + "\n" + SD + "\n")
# 4. E2 inside smileBeta
rep("function smileBeta(k,S,dte){ if(!SB) return null; ",
    "function smileBeta(k,S,dte){ if(!SB) return null; if(TG.e2){ const bs=tgBetaSmooth(k,S,dte); if(bs!=null) return bs; } ")
# 5. greekCol dispatch
rep("function greekCol(kind, rows, S, ty, cm){ // one price point: sum over strikes\n",
    "function greekCol(kind, rows, S, ty, cm){ // one price point: sum over strikes\n  if(TG_ANYG||kind===\"delta\") return greekColTG(kind,rows,S,ty,cm);   // TEST toggles C2 / D1 / D4 / SG + the Delta map\n")
# 6. mapRowsAt + Week rows carry s0 (C2 needs it). 2026-11-21: 0DTE IV clean, Week IV + forward, the 16:00 feed clock,
#    Data check and Close pin are PRODUCTION now (Mithil 11/21 Q2/Q3/Q5/Q6) - their test toggles are retired.
# 2026-11-28 (0a): production mapRowsAt now ends with the 0DTE forward (fb per minute) - match only the push line.
rep("    out.push({k,sg,cp,pp}); });\n  if(isLive) MF_STATS.rej=MF_STATS._rej||0; mfGapFill(out,isLive);\n",
    "    out.push({k,sg,cp,pp,s0:S}); });\n  if(isLive) MF_STATS.rej=MF_STATS._rej||0; mfGapFill(out,isLive);\n")
rep("cal_ok:r.cal_ok!==false,fb}); }", "cal_ok:r.cal_ok!==false,fb,s0:S}); }")
# 8. Week fast path off when a greek toggle is on
rep("function greekColWeek(kind,rows,S,t,day){ let tot=0;\n  if(st.smileOn){",
    "function greekColWeek(kind,rows,S,t,day){ let tot=0;\n  if(st.smileOn||TG_ANYG||kind===\"delta\"){")
# 9. Week field cache key
rep("wkHash(rows),prices.length,prices[0],prices[prices.length-1]].join(\"|\");",
    "wkHash(rows),tgKey(),prices.length,prices[0],prices[prices.length-1]].join(\"|\");")
# 10. buildMap: clock sync, greek clock end, cache key, level threshold
rep("function buildMap(kind,se,d,bookArg,view){\n", "function buildMap(kind,se,d,bookArg,view){\n  tgClockSync();   // TEST: TG_GEND = the map clock\n")
# 2026-11-21: production owns the clock (A5 half day + 16:00 feed clock); test pages keep production's clockSync
rep("  const _mapCache=mapCacheFor(key);", "  const _mapCache=mapCacheFor(key+\"|TG\"+tgKey());")
# (2026-11-21: the TG_GEND swaps for MAP_T1 were dropped - TG_GEND == MAP_T1 since B2 retired)
rep("  const feats=grid.map(col=>{ const z=[],pk=[],tr=[];",
    "  const vsel=TG.f2?tgRawP95(grid):vmax;   // TEST F2: level threshold from the raw field\n  const feats=grid.map(col=>{ const z=[],pk=[],tr=[];")
rep("if(col[i]>col[i-1]&&col[i]>=col[i+1]&&col[i]>0.08*vmax) pk.push(i); if(col[i]<col[i-1]&&col[i]<=col[i+1]&&col[i]<-0.08*vmax) tr.push(i); }",
    "if(col[i]>col[i-1]&&col[i]>=col[i+1]&&col[i]>0.08*vsel) pk.push(i); if(col[i]<col[i-1]&&col[i]<=col[i+1]&&col[i]<-0.08*vsel) tr.push(i); }")
# 11. FX display (viz candidate 7fd6345a, reapplied onto 824a06c; modelCheck uses the per-contract clock at 'now')
VIZFN = r'''/* TEST FX (viz candidate 2026-11-07, reapplied 2026-11-08). Display only — no maths changed. Active only with the FX toggle.
   mapZone(): flat zone around a trough/peak (contiguous rows within 5% of its value). colZeros(): same zero rule as the lines.
   modelCheck(): this minute's gamma column with Smile OFF and ON, same book and clock, for the read-out only. */
function mapZone(m,j,price){ if(price==null) return null; const col=m.grid[j], i=Math.round((price-m.prices[0])/m.dp); if(!(i>=0&&i<col.length)) return null;
  const v=col[i]; if(!v) return null; let a=i,b=i; const ok=x=>x!=null&&(v<0?x<=0.95*v:x>=0.95*v);
  while(a>0&&ok(col[a-1])) a--; while(b<col.length-1&&ok(col[b+1])) b++; return {lo:m.prices[a],hi:m.prices[b],w:(b-a)*m.dp}; }
function mapZoneTxt(z,dp){ return z&&z.w>=4*dp?` <i>(flat zone ${fmtN(z.lo)}–${fmtN(z.hi)})</i>`:""; }
function colZeros(prices,col){ const z=[]; for(let i=1;i<col.length;i++) if((col[i-1]<0&&col[i]>=0)||(col[i-1]>0&&col[i]<=0)) z.push(prices[i-1]+(prices[i]-prices[i-1])*(0-col[i-1])/((col[i]-col[i-1])||1)); return z; }
function modelCheck(g,se,d){ if(!g||!d||!d.rows) return null; const keep=st.smileOn;
  try{ const book=g.book||"all", near=book==="0dte"?null:nearRows(), use0=book!=="week"; const c=liveClock(), now=Math.max(MAP_OPEN,c.h*60+c.m), ty=Math.max(TG_GEND-now,1)/525600;
    const out={}; for(const sm of [false,true]){ st.smileOn=sm; const rows=mapRowsAt(null,se,d);
      const col=g.prices.map(p=>(use0?greekCol("gamma",rows,p,ty):0)+(near?greekColNear("gamma",near,p,now):0)); const z=colZeros(g.prices,col);
      out[sm?"on":"off"]={below:nearest(z,g.S,-1),above:nearest(z,g.S,1),n:z.length}; }
    return out; } finally { st.smileOn=keep; } }
'''
rep("function nearest(arr,S,dir){ let b=null; for(const v of arr){ if(dir>0&&v>S&&(b==null||v<b)) b=v; if(dir<0&&v<S&&(b==null||v>b)) b=v; } return b; }\n",
    "function nearest(arr,S,dir){ let b=null; for(const v of arr){ if(dir>0&&v>S&&(b==null||v<b)) b=v; if(dir<0&&v<S&&(b==null||v>b)) b=v; } return b; }\n" + VIZFN)
rep("""  L.push(`<div class="l">Above: ${pkA!=null?`peak <b>${f(pkA)}</b>${pct(pkA)} = ceiling / pin candidate`:"no peak"}${trA!=null?`; trough ${f(trA)} = acceleration zone`:""}. Below: ${trB!=null?`trough <b>${f(trB)}</b>${pct(trB)} = where chasing is strongest`:"no trough"}${pkB!=null?`; peak ${f(pkB)} = cushion`:""}.</div>`);""",
"""  const zPkA=TG.fx?mapZone(g,jN,pkA):null, zTrB=TG.fx?mapZone(g,jN,trB):null;
  L.push(`<div class="l">Above: ${pkA!=null?`peak <b>${f(pkA)}</b>${pct(pkA)} = ceiling / pin candidate${mapZoneTxt(zPkA,g.dp)}`:"no peak"}${trA!=null?`; trough ${f(trA)} = acceleration zone`:""}. Below: ${trB!=null?`trough <b>${f(trB)}</b>${pct(trB)} = where chasing is strongest${mapZoneTxt(zTrB,g.dp)}`:"no trough"}${pkB!=null?`; peak ${f(pkB)} = cushion`:""}.</div>`);
  let mcDiff=false; if(TG.fx){
  L.push(`<div class="l"><i>How the lines are found (this minute's column, raw values — never the colours): zero line = the raw value changes sign between two price rows ${g.dp} pts apart (linear in between); the flip quoted = the nearest zero below / above spot; ${gN.z.length} zero line${gN.z.length===1?"":"s"} in the window now${gN.z.length?": "+gN.z.map(f).join(", "):""}. Peak / trough = a local high / low beyond 8% of the ${TG.f2?"raw field's":"colour"} scale; the flat zone = rows within 5% of it.</i></div>`);
  const MC=modelCheck(g,se,d); const mcTxt=o=>o?(o.n?`${o.below!=null?f(o.below)+" below":""}${o.below!=null&&o.above!=null?" · ":""}${o.above!=null?f(o.above)+" above":""}${o.n>2?` (${o.n} zero lines)`:""}`:"no zero line in the window"):"–";
  const df=(a,b)=>a==null||b==null?(a==null)!==(b==null):Math.abs(a-b)>=10; mcDiff=MC?df(MC.off.below,MC.on.below)||df(MC.off.above,MC.on.above):false;
  if(MC) L.push(`<div class="l">Model check, gamma zero lines this minute (same book and clock): Smile OFF ${mcTxt(MC.off)} · Smile ON ${mcTxt(MC.on)}${mcDiff?" — <b>model-sensitive</b> (≥10 pts apart or one has none)":" — agree within 10 pts"}. The map draws the selected model only (Smile ${st.smileOn?"ON":"OFF"}).</div>`); }""")
rep("""  if(pkA!=null) B.push(`<div class="bl"><b>Ceiling ${f(pkA)}</b> — price tends""",
    """  if(pkA!=null) B.push(`<div class="bl"><b>Ceiling ${f(pkA)}</b>${mapZoneTxt(zPkA,g.dp)} — price tends""")
rep("""  if(lg) B.push(zB!=null?`<div class="bl"><b>Flip line ${f(zB)}</b> — below""",
    """  const ms=mcDiff?` <i>(model-sensitive — see Details)</i>`:"";
  if(lg) B.push(zB!=null?`<div class="bl"><b>Flip line ${f(zB)}</b>${ms} — below""")
rep("""  else B.push(zA!=null?`<div class="bl"><b>Flip line ${f(zA)}</b> — above""",
    """  else B.push(zA!=null?`<div class="bl"><b>Flip line ${f(zA)}</b>${ms} — above""")
rep("""  if(trB!=null) B.push(`<div class="bl"><b>Downside magnet ${f(trB)}</b> — ${lg""",
    """  if(trB!=null) B.push(`<div class="bl"><b>Downside magnet ${f(trB)}</b>${mapZoneTxt(zTrB,g.dp)} — ${lg""")
# B4a flag on the map read
rep("""  { const wi=WEEK_CLOCK_V2&&g&&g.book!=="0dte"?wkBookInfo():null; if(wi&&wi.warn.length) B.push(`<div class="bl"><b>⚠ Week book:</b> ${wi.warn.join(" · ")}.</div>`); }""",
    """  { const wi=WEEK_CLOCK_V2&&g&&g.book!=="0dte"?wkBookInfo():null; if(wi&&wi.warn.length) B.push(`<div class="bl"><b>⚠ Week book:</b> ${wi.warn.join(" · ")}.</div>`); }
  if(TG.b4&&g&&g.book!=="0dte"){ const bc=tgBookCheck(); if(bc&&bc.bad) B.push(`<div class="bl"><b>⚠ TEST B4a — morning book may be bad:</b> ${bc.txt}. Nothing is replaced unless B5 is on.</div>`); }
""")
# legends
GOLD = """drawHeat("mapGammaC",g,se,d,`Dealer Δ per 2.5 pts · ${(st.mapBook||"0dte")==="0dte"?"0DTE":(st.mapBook==="week"?"1–7 DTE book":"0DTE + 1–7 DTE")}${v1On()?" + next expiry's volume":""} · ${st.gDet?"DE-TRENDED: blue/red = above/below the column average, NOT long/short":"blue long / red short"} · green peak · yellow trough · dotted zero · ±1σ from 9:35`);"""
GNEW = """drawHeat("mapGammaC",g,se,d,TG.fx?`Dealer Δ per 2.5 pts · ${(st.mapBook||"0dte")==="0dte"?"0DTE":(st.mapBook==="week"?"1–7 DTE book":"0DTE + 1–7 DTE")}${v1On()?" + next expiry's volume":""} · ${st.gDet?"DE-TRENDED: blue/red = above/below the column median, NOT long/short":"colour = raw modeled value, blue long / red short"} · ${st.mapScale==="col"?"COLUMN scale: brightness is NOT comparable across times":"one colour scale for the whole map"} · green peak · yellow trough · dotted = raw zero${st.gDet?" (not the colour edge)":""} · ±1σ from 9:35`:`Dealer Δ per 2.5 pts · ${(st.mapBook||"0dte")==="0dte"?"0DTE":(st.mapBook==="week"?"1–7 DTE book":"0DTE + 1–7 DTE")}${v1On()?" + next expiry's volume":""} · ${st.gDet?"DE-TRENDED: blue/red = above/below the column average, NOT long/short":"blue long / red short"} · green peak · yellow trough · dotted zero · ±1σ from 9:35`);"""
rep(GOLD, GNEW)
ROLD = """:(st.mapRight==="vanna"?"Dealer Δ per +1 vol pt":"Dealer Δ per 5 min")+" · orange = dealer buys · cyan = sells · green peak · yellow trough · dotted zero · "+(bk!=="0dte"&&!(r&&r.near)?"week book not loaded (am_feed near_book)":bkTxt));"""
RNEW = """:(st.mapRight==="vanna"?"Dealer Δ per +1 vol pt":"Dealer Δ per 5 min")+(TG.fx?((r&&r.base?" · colour = vs this column's median, NOT buy/sell":" · orange = dealer buys · cyan = sells")+" · "+(st.mapScale==="col"?"COLUMN scale: brightness not comparable across times":"one scale for the whole map")+" · green peak · yellow trough · dotted = raw zero"+(r&&r.base?" (not the colour edge)":"")+" · "):" · orange = dealer buys · cyan = sells · green peak · yellow trough · dotted zero · ")+(bk!=="0dte"&&!(r&&r.near)?"week book not loaded (am_feed near_book)":bkTxt));"""
rep(ROLD, RNEW)
# 13. (2026-11-08 evening) Density DN1-DN6 / VIX VX1-VX2 hooks: removed 2026-11-09 - they are production options now.
# 14. (2026-11-13) DELTA map - right pane "Delta" (tg_delta.js). Display only; the read-out keeps Charm as when Charm is selected.
rep('title="Change in gamma over the last 30 minutes - where the book has been built. Needs the Vol or OI + vol basis.">Change</button></div>',
    'title="Change in gamma over the last 30 minutes - where the book has been built. Needs the Vol or OI + vol basis.">Change</button><button data-v="delta" aria-pressed="false" title="TEST Delta map: ES contracts dealers would buy (green) or sell (red) on the way if SPX went from that minute&#39;s price to each level - built from the gamma map of the same book. #1-#6 = where they hedge the most per 5 pts now.">Delta</button></div><div class="seg" role="group" id="tgDlModeSeg" style="display:none" title="TEST Delta view: From here = all strikes, dealer buy/sell to reach each level from the price at that minute; By strike = each strike\'s own buy/sell as price reaches it (QuantNug-style bands)."><button data-v="here" aria-pressed="true">From here</button><button data-v="strike" aria-pressed="false">By strike</button></div>')
rep("""  const g=buildMap("gamma",se,d,undefined,V), r=st.mapRight==="chg"?changeMap(se,d,bookR,V):buildMap(st.mapRight||"charm",se,d,bookR,V);
  const gF=V?buildMap("gamma",se,d):g, rF=V?(st.mapRight==="chg"?changeMap(se,d,bookR):buildMap(st.mapRight||"charm",se,d,bookR)):r;   // the read always uses the full map""",
    """  const DL=st.mapRight==="delta";   // TEST DL: the pane shows Delta; the read-out keeps Charm (as when Charm is selected)
  const g=buildMap("gamma",se,d,undefined,V), r=DL?tgDeltaMap(se,d,bookR,V):st.mapRight==="chg"?changeMap(se,d,bookR,V):buildMap(st.mapRight||"charm",se,d,bookR,V);
  const gF=V?buildMap("gamma",se,d):g, rF=DL?buildMap("charm",se,d,bookR):V?(st.mapRight==="chg"?changeMap(se,d,bookR):buildMap(st.mapRight||"charm",se,d,bookR)):r;   // the read always uses the full map""")
rep("""  if(st.mapRight==="chg"&&r&&r.blocked){ drawChgBlocked("mapRightC"); }
  else drawHeat("mapRightC",r,se,d,st.mapRight==="chg\"""",
    """  if(st.mapRight==="chg"&&r&&r.blocked){ drawChgBlocked("mapRightC"); }
  else if(DL) drawHeat("mapRightC",r,se,d,tgDeltaLegend(r,bkTxt));
  else drawHeat("mapRightC",r,se,d,st.mapRight==="chg\"""")
rep('if(hh) hh.textContent=st.mapRight==="chg"?', 'if(hh) hh.textContent=DL?(st.dlMode==="strike"?"Delta by strike (each strike\'s own buy / sell)":"Delta (dealer buy / sell to reach each level)")+(TG.sg&&SB?" · shadow":""):st.mapRight==="chg"?')
rep('const hh=document.getElementById("mapRightH");', 'tgDlSeg(); tgZeroSync(); const hh=document.getElementById("mapRightH");')
rep('const R=kind==="gamma"?(x>=0?HRAMP.pos_g:HRAMP.neg_g)', 'const R=kind==="delta"?(x>=0?TG_DL_RAMP.pos:TG_DL_RAMP.neg):kind==="gamma"?(x>=0?HRAMP.pos_g:HRAMP.neg_g)')
rep('  const c = kind!=="gamma" ? (x>=0?[245,166,35]:[64,196,232])', '  const c = kind==="delta" ? (x>=0?[46,204,113]:[214,52,52]) : kind!=="gamma" ? (x>=0?[245,166,35]:[64,196,232])')
rep('  if(typeof premOverlay==="function"){ ctx.save(); ctx.beginPath(); ctx.rect(padL,padT,W,H); ctx.clip(); premOverlay(ctx,{id,m,X,Y,padL,padT,W,H}); ctx.restore(); }',
    '  if(m.kind==="delta"){ ctx.save(); ctx.beginPath(); ctx.rect(padL,padT,W,H); ctx.clip(); tgDlOverlay(ctx,{id,m,X,Y,padL,padT,W,H}); ctx.restore(); }   // TEST DL\n  if(typeof premOverlay==="function"){ ctx.save(); ctx.beginPath(); ctx.rect(padL,padT,W,H); ctx.clip(); premOverlay(ctx,{id,m,X,Y,padL,padT,W,H}); ctx.restore(); }')
# 15. (2026-11-13 afternoon) STRIKE LINES on the Flow map + ZERO LINE on the right Vanna / Charm map (tg_lines.js). Display only.
rep('<div class="seg" role="group" aria-label="Layout" id="focusSeg">',
    '<button class="btn" id="tgSlBtn" aria-pressed="false" title="TEST Strike lines: the 10 biggest strikes NOW as full-width lines with a value label at the right edge (star = biggest). Delta = each strike\'s own dealer buy / sell if price goes there (the Delta map By strike); Gamma = dealer gamma at the strike, $ per 1% (Orbs). Map book + basis. Off by default.">Strike lines</button><div class="seg" role="group" id="tgSlSrcSeg" style="display:none" title="TEST Strike lines source"><button data-v="delta" aria-pressed="true">Delta</button><button data-v="gamma" aria-pressed="false">Gamma</button></div>\n        <div class="seg" role="group" aria-label="Layout" id="focusSeg">')
rep("  const docL=docMapLines(ctx,Yk,padL,w-padR,padT,h-padB);\n",
    "  const docL=docMapLines(ctx,Yk,padL,w-padR,padT,h-padB);\n  tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},\"lines\");   // TEST SL\n")
rep("  docMapLabels(ctx,docL,w-padR-6,padT+10,h-padB,true);\n",
    "  docMapLabels(ctx,docL,w-padR-6,padT+10,h-padB,true);\n  tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},\"labels\");   // TEST SL\n")
rep('  document.getElementById("mapLegend").innerHTML += fbLegend(fbD) + seqLegend(sqR);',
    '  document.getElementById("mapLegend").innerHTML += fbLegend(fbD) + seqLegend(sqR) + tgSlLegend();   // TEST SL')
rep('<div class="seg" role="group" id="mapBookRSeg"',
    '<button class="btn" id="tgZeroBtn" aria-pressed="false" title="TEST Zero line: where vanna (or charm) changes sign, nearest to price each minute - the same rule and look as the Gamma Flip line. Off by default.">Zero line</button><div class="seg" role="group" id="mapBookRSeg"')
rep('    if(st.mapFlipLine&&m.kind==="gamma"&&id==="mapGammaC") zoneOverlay(ctx,m,X,Y,padL,padT,W,H,{band:false,legend:false}); }   // 2026-11-12 Flip line',
    '    if(st.mapFlipLine&&m.kind==="gamma"&&id==="mapGammaC") zoneOverlay(ctx,m,X,Y,padL,padT,W,H,{band:false,legend:false});   // 2026-11-12 Flip line\n    if(st.zeroR&&id==="mapRightC"&&(m.kind==="vanna"||m.kind==="charm")) tgZeroOverlay(ctx,m,X,Y,padL,padT,W,H); }   // TEST ZR')
# 16. (2026-11-13 night) VS step 2: PROFILE - whole-book gamma profile, Full vs Ex-0DTE (tg_profile.js). Display only.
rep('<div class="seg" role="group" id="mapBookSeg"',
    '<button class="btn" id="tgProfBtn" aria-pressed="false" title="TEST Profile: dealer gamma of the WHOLE book (every expiry) re-priced at each SPX level, Full vs Ex-0DTE (without today\'s expiring options), with each flip and the percentile vs our past sessions. From profile_SPX.json (vs_profile_feed, 08:45 + 17:35). Off by default.">Profile</button><div class="seg" role="group" id="mapBookSeg"')
rep('<main id="tabMap" class="tab" hidden>\n    <section class="pane" id="mapGammaPane">',
    '<main id="tabMap" class="tab" hidden>\n    <div class="tgprof" id="tgProf" hidden><div id="tgProfHead"></div><canvas id="tgProfC"></canvas></div>\n    <section class="pane" id="mapGammaPane">')
rep("  hedgeDraw();\n", "  hedgeDraw(); tgProfDraw();   // TEST PF\n")
# 17. (2026-11-13 overnight) V9 Week IV = VIX9D (#21) inside weekIVShift (toggle v9, in TG_DEF / TG_CFGS of tg_module.js),
#     and the COLOR strip (#87, tg_color.js) under the gamma map. With v9 and Color off the maths and the page are production's.
rep('  if(v&&v.v9d>0){ const k="v9d0_"+today;',
    '  if(TG.v9&&v&&v.v9dq>0){ const k="tg_v9dq0_"+today; let b=+load(k,0); if(!(b>0)){ b=v.v9dq; save(k,String(b)); } return {dv:(v.v9dq-b)/100, src:"TEST VIX9D "+b.toFixed(2)+"→"+v.v9dq.toFixed(2)}; }   // TEST V9\n  if(v&&v.v9d>0){ const k="v9d0_"+today;')
rep('>VIX strip</button>', '>VIX strip</button><button class="btn" id="tgColorBtn" aria-pressed="false" style="border:1px dashed #ffcc00" title="TEST Color (off by default): how much dealer gamma TIME alone adds or takes away at each price over the next 30 minutes (bars) and to 15:45 (dotted), from this map&#39;s own projection (same book and buttons, no new trades). Green = the level strengthens, pink = it lets go.">Color</button>')
rep('<div class="vixstrip" id="vixStrip" hidden>', '<div class="tgcolor" id="tgColor" hidden><div id="tgColorHead"></div><canvas id="tgColorC"></canvas></div><div class="vixstrip" id="vixStrip" hidden>')
rep('if(st.vixStrip) drawVixStrip(g); }catch(e){ console.error(e); }', 'if(st.vixStrip) drawVixStrip(g); }catch(e){ console.error(e); } try{ tgColorDraw(gF); }catch(e){ console.error(e); }   /* TEST CO */')
# 18. (2026-11-13 night) SHORT STRIKES marker sm-v0 (tg_strike.js): first absorbing 0DTE strike cluster outside the 1.5x (calls) /
#     1.75x (puts) straddle rail, short one strike behind it. Flow map + Map gamma pane, one switch, OFF by default. Display only.
rep('<button class="btn" id="tgSlBtn"', '<button class="btn" id="tgSmBtn" aria-pressed="false" title="TEST Short strikes (sm-v0, off by default): where to sell credit spreads. From the 1.5x straddle rail (calls) / 1.75x (puts) out to 3x, the first 0DTE strike cluster where dealers ABSORB (positive gamma, start-of-day OI) = green reaction zone; the short goes one strike behind it (amber). No such strike = red = transition, stand aside. Live; the nightly replay freezes it at 09:45 and scores held / broke.">Short strikes</button><button class="btn" id="tgSlBtn"')
rep('<button class="btn" id="tgProfBtn"', '<button class="btn" id="tgSmBtn2" aria-pressed="false" title="TEST Short strikes (sm-v0, off by default) - same switch as on the Flow tab: green = first absorbing 0DTE strike cluster outside the 1.5x / 1.75x straddle rail, amber = short strike behind it, red = no absorbing strike (transition).">Short strikes</button><button class="btn" id="tgProfBtn"')
rep('tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"lines");   // TEST SL\n',
    'tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"lines");   // TEST SL\n  tgSmDraw(ctx,{Y:Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"lines");   // TEST SM\n')
rep('tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"labels");   // TEST SL\n',
    'tgStrikeLines(ctx,{Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"labels");   // TEST SL\n  tgSmDraw(ctx,{Y:Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"labels");   // TEST SM\n')
rep('+ tgSlLegend();   // TEST SL', '+ tgSlLegend() + tgSmLegend();   // TEST SL')
rep('tgDlOverlay(ctx,{id,m,X,Y,padL,padT,W,H}); ctx.restore(); }   // TEST DL\n',
    'tgDlOverlay(ctx,{id,m,X,Y,padL,padT,W,H}); ctx.restore(); }   // TEST DL\n  if(st.smOn&&id==="mapGammaC"){ ctx.save(); ctx.beginPath(); ctx.rect(padL,padT,W,H); ctx.clip(); tgSmDraw(ctx,{Y,x0:padL,x1:padL+W,yMin:padT,yMax:padT+H},"all"); ctx.restore(); }   // TEST SM\n')
# 19. (2026-11-19 night) VIX map STRIKE MAP, C1 + C2 (tg_vixmap.js). VIX tab "Strike map (TEST)" button, OFF by default.
#     Off = production's vxmDraw / scale / hover exactly; on (and the file has v3 "books") = the strike-row drawing.
rep('`<span class="orgrp vxmcus"', 'tgVxsBtn()+`<span class="orgrp vxmcus"')
rep('VXM.cmax,W,VXM.err].join("|");', 'VXM.cmax,W,VXM.err,tgVxsKey()].join("|");')
rep('  const sc=g=>{ const a=[];', '  const sc=tgVxsOn()&&J.books&&J.books.length?(g=>tgVxsLim(J,g,R)):g=>{ const a=[];')
rep('const geoG=vxmDraw(document.getElementById("vxmGC"),J,kG,limG,true,R), geoV=vxmDraw(document.getElementById("vxmVC"),J,kV,limV,false,R);',
    'const _vd=tgVxsOn()&&J.books&&J.books.length?tgVxsDraw:vxmDraw;   // TEST VS\n  const geoG=_vd(document.getElementById("vxmGC"),J,kG,limG,true,R), geoV=_vd(document.getElementById("vxmVC"),J,kV,limV,false,R);')
rep('function vxmHover(e){ const g=VXM.geo', 'function vxmHover(e){ if(tgVxsOn()&&tgVxsHover(e)) return; const g=VXM.geo')
rep('(VIX ≈ ${vxN(top.put-basis,2)})`:""}.</div>`;\n}\nfunction vxmBind(el){', '(VIX ≈ ${vxN(top.put-basis,2)})`:""}.</div>`; tgVxsRead();   // TEST VS\n}\nfunction vxmBind(el){')
# 20. (2026-11-19 night) FLOW PANEL F1-F3 (tg_flowpanel.js): live dealer gamma at spot (OI + measured trades), OVI by expiry,
#     price terrain badge (terrain.json). Flow tab, button "Flow panel" in the Flow by strike header, OFF by default, display only.
rep('      <div class="f2foot" id="f2Foot"></div>\n    </section>',
    '      <div class="f2foot" id="f2Foot"></div>\n      <div class="tgprof" id="tgFp" hidden><div id="tgFpHead"></div><canvas id="tgFpC"></canvas></div>\n    </section>')
rep('<button class="btn" id="tgSmBtn" ', '<button class="btn" id="tgFpBtn" aria-pressed="false" title="TEST Flow panel (off by default): F1 dealer gamma at spot through the day (OI + today\'s measured trades), F2 option volume imbalance 0DTE vs next expiry, F3 price terrain badge (HVN / LVN / NEW over the last 3 sessions). Display only.">Flow panel</button><button class="btn" id="tgSmBtn" ')
rep('function renderFlow2(se,d,book){\n', 'function renderFlow2(se,d,book){\n  try{ tgFpDraw(); }catch(e){ console.error(e); }   // TEST FP\n')
# 22. (2026-11-21) ORBS+ (tg_orbsplus.js): the replay-video features live on the Orbs tab - Ridge, Flip (OI + vol), Walls $
#     (OI + signed), Notes, Strip (charm + outside traders vs dealers forced). Five TEST buttons on the Orbs header, OFF by default.
rep('      `<button class="sxbtn" id="orReset" ', '      tgOpBtns()+`<button class="sxbtn" id="orReset" ')
rep('<div class="orread" id="orRead"></div>`;', '<div class="tgop" id="tgOp" hidden><div id="tgOpHead"></div><canvas id="tgOpC"></canvas></div><div class="orread" id="orRead"></div>`;')
rep('orDrawMain(document.getElementById("orMainC")); orDrawLadder', 'orDrawMain(document.getElementById("orMainC")); try{ tgOpDraw(document.getElementById("orMainC")); }catch(e){ console.error(e); } orDrawLadder')
# 23. (2026-11-25) BOOKS 30d (tg_books.js, toggle b30, OFF by default): Week = 1-7 days, All = 0DTE + to 31 days, every
#     book OI + live volume, price axis +-300. Off = production rows and axis exactly.
rep('const near=book==="0dte"?null:nearRows(); const use0=book!=="week";',
    'const near=book==="0dte"?null:((TG.b30&&tgB30Rows(book))||nearRows()); /* TEST b30 */ const use0=book!=="week";')
rep('const S=d.spot, step=d.step||5, ks=d.rows.map(r=>r.k).sort((a,b)=>a-b); if(ks.length<5) return null;',
    'const S=d.spot, step=d.step||5, ks=tgB30Ks(d); if(ks.length<5) return null;   // TEST b30: +-300 axis')
# 24. (2026-12-01) FAST SPOT v2 (tg_spot.js): fast price line + header chip on the Flow map from data/test/spot.json
#     (spot_feed.py: SPX CVForge index quote, SPY / QQQ optionsdata.ai). Flow tab button, OFF by default, display only;
#     the map maths keep the chain spot.
rep('<button class="btn" id="tgFpBtn" ', '<button class="btn" id="tgFsBtn" aria-pressed="false" title="TEST Fast spot (off by default): the price every 2 s (SPX = CVForge index quote, SPY / QQQ = optionsdata.ai) as a mint line on the Flow map + header chip; amber when the map price is behind. Display only - the map is still calculated at the chain price.">Fast spot</button><button class="btn" id="tgFpBtn" ')
rep('<div class="body" id="mapBody"><canvas id="mapC"></canvas><canvas id="mapO"></canvas>',
    '<div class="body" id="mapBody"><canvas id="mapC"></canvas><canvas id="tgFsO" style="pointer-events:none"></canvas><canvas id="mapO"></canvas>')
rep('<div class="spot"><b id="spot">–</b><span class="chg" id="chg"></span></div>',
    '<div class="spot"><b id="spot">–</b><span id="tgFsHdr"></span><span class="chg" id="chg"></span></div>')
rep('tgSmDraw(ctx,{Y:Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"labels");   // TEST SM\n',
    'tgSmDraw(ctx,{Y:Yk,x0:padL,x1:w-padR,yMin:padT,yMax:h-padB},"labels");   // TEST SM\n  try{ tgFsPaint(); }catch(e){ console.error(e); }   // TEST FS\n')
# 25. (2026-12-02) DAY TRADE tab (tg_dtrade.js): the top 5 picked at 09:29 by scripts/daytrade_live.py
#     (data/test/daytrade.json, every minute) with the live price from spot_feed.py (spot.json .dt, every 2 s).
#     Own page in the Map & levels group, display only; production tabs untouched.
rep('">Focus</button>', '">Focus</button>\n        <button data-tab="dtrade" aria-pressed="false" title="TEST Day trade: the top 5 names picked at 09:29 (your focus picks first, then last night\'s best setups) - live price, 30-min opening range, yesterday\'s high / low, call / put wall read and today\'s break events">Day trade</button>')
rep('<main id="tabFocus" class="tab" hidden>', '<main id="tabDtrade" class="tab" hidden><div id="tgDtRoot"></div></main>\n  <main id="tabFocus" class="tab" hidden>')
rep('"compass","fuse","focus"].includes(st.tab)', '"compass","fuse","focus","dtrade"].includes(st.tab)')
rep('document.getElementById("tabFocus").hidden=st.tab!=="focus";',
    'document.getElementById("tabFocus").hidden=st.tab!=="focus"; document.getElementById("tabDtrade").hidden=st.tab!=="dtrade";   /* TEST DT */')
rep('  else if(st.tab==="focus"){ try{ renderFocusTab(se,d); }catch(e){ console.error(e); } }\n',
    '  else if(st.tab==="dtrade"){ try{ if(!TG_DT.d) tgDtTick(); tgDtRender(); }catch(e){ console.error(e); } }   // TEST DT\n  else if(st.tab==="focus"){ try{ renderFocusTab(se,d); }catch(e){ console.error(e); } }\n')
# 26. (2026-12-02) GB1 BUILDING STRIKE (tg_gb1.js): Map tab button "Building", OFF by default, display only. Orange trail =
#     0DTE strike with the most new contracts (5 min), bold amber = zero gamma, card under the map (new vs re-pricing).
#     Feed: data/test/gexchg_live.json from gexchg.py (thread in serve_cvx_test.py, reads live.json; 0 vendor calls).
rep('<button class="btn" id="tgFsBtn" ', '<button class="btn" id="tgGbBtn" aria-pressed="false" title="TEST GB1 Building strike (off by default): orange = the 0DTE strike where new contracts piled up in the last 5 minutes, bold amber = zero gamma, and a card under the map splitting each change into new contracts vs re-pricing. Display only.">Building</button><button class="btn" id="tgFsBtn" ')
rep('<canvas id="tgFsO" style="pointer-events:none"></canvas>', '<canvas id="tgFsO" style="pointer-events:none"></canvas><canvas id="tgGbO" style="pointer-events:none"></canvas>')
rep('      <div class="tip" id="mapTip"></div>\n', '      <div id="tgGbCard" hidden></div>\n      <div class="tip" id="mapTip"></div>\n')
rep('  try{ tgFsPaint(); }catch(e){ console.error(e); }   // TEST FS\n', '  try{ tgFsPaint(); }catch(e){ console.error(e); }   // TEST FS\n  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n')
# 27. (2026-12-03) COMPACT: the top-bar arrow (hdrMin, production 12/02) on the test page also hides the yellow test bar
#     and the option rows of every chart (CSS above, body.hmin). Title text says so. Display only.
rep('hb.title=on?"Show the full top bar":"Shrink the top bar";', 'hb.title=on?"Show the yellow bar, top bar and chart options":"Hide the yellow bar, top bar and chart options (more room for the charts)";   /* TEST compact */')
rep('aria-label="Shrink the top bar" title="Shrink the top bar">&#9650;</button>', 'aria-label="Hide the yellow bar, top bar and chart options" title="Hide the yellow bar, top bar and chart options (more room for the charts)">&#9650;</button>')
# 28. (2026-12-03) LAD STRIKE LADDER (tg_ladder.js): the Map tab's middle panel becomes a FZN Joe-style dealer position
#     strike profile with a New / Old switch (New ON by default). New = data/test/ladder_live.json (ladder_feed.py, rule lad-v1:
#     our sign rule + decoded spread packages, dealer side, 0DTE or 0+1DTE by the Gamma book); Old = production drawBreakdown,
#     unchanged. The read-out text under it is hidden on the test page. First-load defaults (once): Gamma 0DTE, right map
#     Vanna on All, basis OI + vol, Smile ON. Display only: buildMap and every map number are unchanged.
rep('<section class="pane" id="mapBreakPane"><div class="phead"><h2>Breakdown by strike</h2><span class="sp"></span>',
    '<style>#mapBreakPane{grid-template-rows:auto minmax(0,1fr)!important}#mapBreakPane .mapread{display:none!important}#mapBreakPane .body{position:relative}#tgLadTip{position:absolute;z-index:6;background:#0b0f14f2;border:1px solid #39465a;border-radius:8px;padding:8px 11px;color:#f2f5f8;pointer-events:none;min-width:150px}</style>'
    '<section class="pane" id="mapBreakPane"><div class="phead"><h2>Strikes</h2><div class="seg" role="group" id="tgLadSeg" title="TEST LAD: New = dealer position by strike from the tape (our sign rule + decoded spreads; calls blue, puts orange, white diamond = net, outline = net 30 min ago, red = fading). Old = the production breakdown (naive OI / volume book). Tap a strike for numbers."><button data-v="new" aria-pressed="true">New</button><button data-v="old" aria-pressed="false">Old</button></div><span class="sp"></span>')
rep('<div class="body"><canvas id="mapBreakC"></canvas></div>', '<div class="body"><canvas id="mapBreakC"></canvas><div id="tgLadTip" hidden></div></div>')
rep('  drawBreakdown("mapBreakC",se,d,g);\n', '  if(st.ladMode==="old") drawBreakdown("mapBreakC",se,d,g); else tgLadDraw("mapBreakC",se,d,g);   // TEST LAD\n')
rep('<dt>Breakdown by strike</dt><dd>', '<dt>Strikes (TEST, New / Old)</dt><dd><b>New</b> (default): dealer position at each strike from today&rsquo;s trades &mdash; blue = calls, orange = puts, white diamond = net (calls + puts carry the same gamma), outline diamond = the net 30 minutes ago, red diamond + red tick on the right = <b>fading</b> (after 11:00 the net is down 20%+ from its peak and lost 150+ contracts in 30 minutes, usually credit spreads being bought back). Signs come from our rule: single trades at or near the bid / ask, plus spread packages (verticals, flies, condors, iron condors) read as one trade. Right of the middle line = dealers long, left = short. 0DTE book on the Gamma map = today&rsquo;s expiry only; Week / All = today&rsquo;s + tomorrow&rsquo;s. Tap a strike for calls / puts / net / 30 min ago / open. <b>Old</b> = the production breakdown below. The text read-out is hidden on the test page.</dd>\n          <dt>Breakdown by strike</dt><dd>')
# 29. (2026-12-07) BR BOOK READ (tg_bookread.js): Map button "Book read" (OFF by default) + a card under the map from
#     data/test/book_reads.json (vs_reads job, morning): big-line badge, signed flip vs VolSignals, gamma at named levels,
#     calm-v0 check (Flow panel F1 series), Fed-day card. Display only: buildMap and every map number unchanged.
rep('<button class="btn" id="tgGbBtn" ', '<button class="btn" id="tgBrBtn" aria-pressed="false" title="TEST Book read (off by default): the one contract carrying the dealers\' short gamma, where the signed book flips (vs VolSignals), gamma at the 50 / 200-day and other levels, the afternoon calm check and the Fed-day card. Display only.">Book read</button><button class="btn" id="tgGbBtn" ')
rep('      <div id="tgGbCard" hidden></div>\n', '      <div id="tgGbCard" hidden></div>\n      <div id="tgBrCard" hidden></div>\n')
rep('  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n', '  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n')
rep('<dt>Strikes (TEST, New / Old)</dt><dd>', '<dt>Book read (TEST, button next to Building)</dt><dd>One card under the map, built each morning from our <b>signed</b> position book. <b>Yellow pill</b> = the one contract dealers are most short and its share of their net short gamma (over 100% = everything else nets long; price near that strike matters more than usual). <b>Flip</b> = where the whole book (all expiries except tomorrow&rsquo;s) changes from short to long gamma, with the gap to VolSignals&rsquo; level when we have one (within 10 points = good). <b>Bar strip</b> = dealer gamma across price: red = their hedging speeds moves up, green = it slows them; dashed lines = 50 / 200-day averages, the flip (yellow), the biggest line and the biggest long strike; white = last close. Hover a line for its number. <b>Calm</b> (green pill) = after 1 pm today&rsquo;s options turned dealers from short to long gamma (customers sold them at the money) &mdash; expect a narrow afternoon; the score line says how often that held. <b>Fed</b> rows appear 5 sessions before a Fed day: what options price for the day vs how each 2026 Fed day moved (bar = move &divide; priced). Display only.</dd>\n          <dt>Strikes (TEST, New / Old)</dt><dd>')
# 30. (2026-12-12) SD NEW DEFINITIONS (tg_sd.js): Map button "New defs" (OFF by default) + a card under the map from
#     data/test/sd_live.json (sd_live.py, every minute): per book (0DTE / Week / Month / All, multi-select) the house
#     engine's gamma flip + vanna zero inside 3 expected moves, edge flag, flip zone, max gamma level. Display only.
rep('<button class="btn" id="tgBrBtn" ', '<button class="btn" id="tgSdBtn" aria-pressed="false" title="TEST New definitions (off by default): the house engine\'s gamma flip and vanna zero for each book you pick (0DTE, Week, Month, All) - nearest crossing inside 3 expected moves. The map itself is unchanged.">New defs</button><button class="btn" id="tgBrBtn" ')
rep('      <div id="tgBrCard" hidden></div>\n', '      <div id="tgBrCard" hidden></div>\n      <div id="tgSdCard" hidden></div>\n')
rep('  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n', '  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n  try{ tgSdCard(); }catch(e){ console.error(e); }   // TEST SD\n')
rep('<dt>Book read (TEST, button next to Building)</dt><dd>', '<dt>New defs (TEST, button next to Book read)</dt><dd>The new house definitions running live next to the map, for the books you tap: <b>0DTE</b> (today&rsquo;s expiry), <b>Week</b> (to this week&rsquo;s last trading day; on that day it is the same as 0DTE, shown once), <b>Month</b> (to the monthly expiry), <b>All</b> (every expiry; up to 60 days from optionsdata.ai every minute at &plusmn;10% strikes, beyond that last night&rsquo;s full chain). Each book has its own <b>window</b> = 3 expected moves to its end, overnight included. <b>Gamma flip</b> = where the book&rsquo;s gamma changes sign, nearest to price inside the window; <b>EM away</b> = how many expected moves from price; <b>edge, not trusted</b> = we do not hold strikes far enough past it; <b>fine check</b> = the exact crossing when it differs by 1+ point; <b>FLIP ZONE</b> = two crossings within 1%. <b>Vanna zero</b> = the same for vanna. <b>Max gamma level</b> = the biggest gamma price in the window, not a pin. Contracts are weighted by OI + today&rsquo;s volume (&ldquo;activity&rdquo;, a proxy - not what dealers really hold); calls count +, puts &minus;. The map above is unchanged; the nightly old-vs-new score is on flip_compare.html. Display only.</dd>\n          <dt>Book read (TEST, button next to Building)</dt><dd>')
# 12. UI script before </body>
rep("\n})();\n</script>\n</body>", "\n" + UI + "\n})();\n</script>\n</body>")
open(out, "w", encoding="utf-8", newline="\n").write(H)
print("built", out, hashlib.sha256(H.encode("utf-8")).hexdigest()[:16], "from production", PROD_SHA[:16])
