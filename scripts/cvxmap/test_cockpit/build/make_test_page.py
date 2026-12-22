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
2026-12-12 (Mithil 14:03-14:17): ONE "TEST" switch replaces the toggle bar. Kept candidates: Smile path (SG + E2), D4 real
charm, the vanna / charm zero line, New defs. REMOVED: D1, C2, F2/FX (section 11), B4a, V9, B30 (23), Delta map (14),
Strike lines (15 SL), Short strikes button (18; rail_score keeps scoring it nightly), VIX strike map (19), Ladder (28).
The 7 display buttons (Book read, Color, Day trade, Flow panel, GB1, Orbs+, Profile) are unchanged; Fast spot was
replaced 2026-12-12 by the always-on D18 header price (tg_price.js).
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
LN = open(os.path.join(HERE, "tg_lines.js"), encoding="utf-8").read()   # 2026-11-13 Strike lines + Zero line
PF = open(os.path.join(HERE, "tg_profile.js"), encoding="utf-8").read()   # 2026-11-13 (night) VS step 2: whole-book gamma profile
CO = open(os.path.join(HERE, "tg_color.js"), encoding="utf-8").read()   # 2026-11-13 (overnight) #87 Color strip
FP = open(os.path.join(HERE, "tg_flowpanel.js"), encoding="utf-8").read()   # 2026-11-19 Flow panel F1-F3
OP = open(os.path.join(HERE, "tg_orbsplus.js"), encoding="utf-8").read()   # 2026-11-21 Orbs+ (replay features live)
PX = open(os.path.join(HERE, "tg_price.js"), encoding="utf-8").read()   # 2026-12-12 D18 header price (replaced Fast spot)
DT = open(os.path.join(HERE, "tg_dtrade.js"), encoding="utf-8").read()   # 2026-12-02 Day trade tab (top 5, live price)
GB = open(os.path.join(HERE, "tg_gb1.js"), encoding="utf-8").read()   # 2026-12-02 GB1 building strike + zero gamma (display only)
BR = open(os.path.join(HERE, "tg_bookread.js"), encoding="utf-8").read()   # 2026-12-07 BR book read card (display only)
SD = open(os.path.join(HERE, "tg_sd.js"), encoding="utf-8").read()   # 2026-12-12 SD new definitions card (display only)
# 2026-12-21: tg_spyx.js (SPY/QQQ middle panel + Exposure expiries / basis) moved to production; the test page inherits it
BK = open(os.path.join(HERE, "tg_books.js"), encoding="utf-8").read()   # 2026-12-17 (night) one definition for every Map book
WX = open(os.path.join(HERE, "tg_wide.js"), encoding="utf-8").read()   # 2026-12-22 0DTE strikes by the vol-adjusted rule + colour change on the zero line
HOUSE = open(os.path.join(HERE, "..", "..", "house_consts.js"), encoding="utf-8").read()   # 2026-12-13 D19 constants (generated from defs.py)
MOD = MOD.replace("__TG_PAGE_V__", "test-" + hashlib.sha256((HOUSE + MOD + UI + LN + PF + CO + FP + OP + PX + DT + GB + BR + SD + BK + WX).encode("utf-8")).hexdigest()[:12])
H = P
def rep(old, new, count=1):
    global H
    n = H.count(old)
    assert n == count, "expected %d of %r, found %d" % (count, old[:90], n)
    H = H.replace(old, new)

CSS = """<style>
.app{grid-template-rows:auto auto auto 1fr}   /* TEST: the bar is the first row */
#vclockBtn{display:none!important}   /* TEST 2026-12-13 (Mithil 15:15): var clock always on in test - button hidden (the page code still finds it) */
.tgbar{background:#ffcc00;color:#000;padding:6px 10px;font:600 14px system-ui,sans-serif;border-bottom:3px solid #000;display:grid;gap:4px}
body.hmin #tgBar{display:none!important}   /* TEST 2026-12-03 (Mithil 10:13 "collapse that yellow on top and this all selector"): the top arrow also hides the yellow bar */
body.hmin main.tab .phead>*:not(h2):not(#liveBtn){display:none!important}   /* ... and every chart's option rows + hints (title stays; arrow again = all back) */
body.hmin main.tab .phead{padding-top:3px;padding-bottom:1px}
.tgbar .tg1{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px}
.tgbar .tg2{display:flex;flex-wrap:wrap;gap:4px}
.tgbar .tg3{font-weight:700;min-height:1em}
.tgb{font:600 13px system-ui,sans-serif;background:#fff;color:#000;border:2px solid #000;border-radius:4px;padding:3px 7px;cursor:pointer}
.tgb.on{background:#000;color:#ffcc00}
.tgb.tgmain{font-size:18px;padding:5px 18px;border-width:3px}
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
rep(anchor, anchor + HOUSE + "\n" + MOD + "\n" + LN + "\n" + PF + "\n" + CO + "\n" + FP + "\n" + OP + "\n" + PX + "\n" + DT + "\n" + GB + "\n" + BR + "\n" + SD + "\n" + BK + "\n" + WX + "\n")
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
# 13. (2026-11-08 evening) Density DN1-DN6 / VIX VX1-VX2 hooks: removed 2026-11-09 - they are production options now.
rep('const hh=document.getElementById("mapRightH");', 'tgZeroSync(); const hh=document.getElementById("mapRightH");')   # 2026-12-12: Delta map removed, zero line kept
# 15. (2026-11-13 afternoon) STRIKE LINES on the Flow map + ZERO LINE on the right Vanna / Charm map (tg_lines.js). Display only.
rep('<div class="seg" role="group" id="mapBookRSeg"',
    '<button class="btn" id="tgZeroBtn" aria-pressed="false" title="TEST Zero line: where vanna (or charm) changes sign, nearest to price each minute - the same rule and look as the Gamma Flip line. Off by default.">Zero line</button><div class="seg" role="group" id="mapBookRSeg"')
rep('    if(st.mapFlipLine&&m.kind==="gamma"&&id==="mapGammaC"){ zoneOverlay(ctx,m,X,Y,padL,padT,W,H,{band:false,legend:false}); if(MAP_VF) vannaFlipOverlay(ctx,MAP_VF,X,Y,padL,padT,W,H); } }   // 2026-11-12 Flip line · 2026-12-14 + vanna flip (pink)',
    '    if(st.mapFlipLine&&m.kind==="gamma"&&id==="mapGammaC"){ zoneOverlay(ctx,m,X,Y,padL,padT,W,H,{band:false,legend:false}); if(MAP_VF) vannaFlipOverlay(ctx,MAP_VF,X,Y,padL,padT,W,H); }   // 2026-11-12 Flip line · 2026-12-14 + vanna flip (pink)\n    if(st.zeroR&&id==="mapRightC"&&(m.kind==="vanna"||m.kind==="charm")) tgZeroOverlay(ctx,m,X,Y,padL,padT,W,H); }   // TEST ZR')
# 16. (2026-11-13 night) VS step 2: PROFILE - whole-book gamma profile, Full vs Ex-0DTE (tg_profile.js). Display only.
rep('<div class="seg" role="group" id="mapBookSeg"',
    '<button class="btn" id="tgProfBtn" aria-pressed="false" title="TEST Profile: dealer gamma of the WHOLE book (every expiry) re-priced at each SPX level, Full vs Ex-0DTE (without today\'s expiring options), with each flip and the percentile vs our past sessions. From profile_SPX.json (vs_profile_feed, 08:45 + 17:35). Off by default.">Profile</button><div class="seg" role="group" id="mapBookSeg"')
rep('<main id="tabMap" class="tab" hidden>\n    <section class="pane" id="mapGammaPane">',
    '<main id="tabMap" class="tab" hidden>\n    <div class="tgprof" id="tgProf" hidden><div id="tgProfHead"></div><canvas id="tgProfC"></canvas></div>\n    <section class="pane" id="mapGammaPane">')
rep("  hedgeDraw();\n", "  hedgeDraw(); tgProfDraw();   // TEST PF\n")
# 17. (2026-11-13 overnight) V9 Week IV = VIX9D (#21) inside weekIVShift (toggle v9, in TG_DEF / TG_CFGS of tg_module.js),
#     and the COLOR strip (#87, tg_color.js) under the gamma map. With v9 and Color off the maths and the page are production's.
rep('>VIX strip</button>', '>VIX strip</button><button class="btn" id="tgColorBtn" aria-pressed="false" style="border:1px dashed #ffcc00" title="TEST Color (off by default): how much dealer gamma TIME alone adds or takes away at each price over the next 30 minutes (bars) and to 15:45 (dotted), from this map&#39;s own projection (same book and buttons, no new trades). Green = the level strengthens, pink = it lets go.">Color</button>')
rep('<div class="vixstrip" id="vixStrip" hidden>', '<div class="tgcolor" id="tgColor" hidden><div id="tgColorHead"></div><canvas id="tgColorC"></canvas></div><div class="vixstrip" id="vixStrip" hidden>')
rep('if(st.vixStrip) drawVixStrip(g); }catch(e){ console.error(e); }', 'if(st.vixStrip) drawVixStrip(g); }catch(e){ console.error(e); } try{ tgColorDraw(gF); }catch(e){ console.error(e); }   /* TEST CO */')
# 20. (2026-11-19 night) FLOW PANEL F1-F3 (tg_flowpanel.js): live dealer gamma at spot (OI + measured trades), OVI by expiry,
#     price terrain badge (terrain.json). Flow tab, button "Flow panel" in the Flow by strike header, OFF by default, display only.
rep('      <div class="f2foot" id="f2Foot"></div>\n    </section>',
    '      <div class="f2foot" id="f2Foot"></div>\n      <div class="tgprof" id="tgFp" hidden><div id="tgFpHead"></div><canvas id="tgFpC"></canvas></div>\n    </section>')
rep('<div class="seg" role="group" aria-label="Layout" id="focusSeg">', '<button class="btn" id="tgFpBtn" aria-pressed="false" title="TEST Flow panel (off by default): F1 dealer gamma at spot through the day (OI + today\'s measured trades), F2 option volume imbalance 0DTE vs next expiry, F3 price terrain badge (HVN / LVN / NEW over the last 3 sessions). Display only.">Flow panel</button><div class="seg" role="group" aria-label="Layout" id="focusSeg">')   # 2026-12-12: SL / SM buttons removed
rep('function renderFlow2(se,d,book){\n', 'function renderFlow2(se,d,book){\n  try{ tgFpDraw(); }catch(e){ console.error(e); }   // TEST FP\n')
# 22. (2026-11-21) ORBS+ (tg_orbsplus.js): the replay-video features live on the Orbs tab - Ridge, Flip (OI + vol), Walls $
#     (OI + signed), Notes, Strip (charm + outside traders vs dealers forced). Five TEST buttons on the Orbs header, OFF by default.
rep('      `<button class="sxbtn" id="orReset" ', '      tgOpBtns()+`<button class="sxbtn" id="orReset" ')
rep('<div class="orread" id="orRead"></div>`;', '<div class="tgop" id="tgOp" hidden><div id="tgOpHead"></div><canvas id="tgOpC"></canvas></div><div class="orread" id="orRead"></div>`;')
rep('orDrawMain(document.getElementById("orMainC")); orDrawLadder', 'orDrawMain(document.getElementById("orMainC")); try{ tgOpDraw(document.getElementById("orMainC")); }catch(e){ console.error(e); } orDrawLadder')
# 24. (2026-12-12) HEADER PRICE by the D18 names (tg_price.js; replaced Fast spot v2 of 12/01, Mithil 16:34 "i dont
#     think we need that fast spot anymore"). From data/price.json (price_feed.py, every 2 s): Live price -> Calculated
#     live price -> Today's close -> Last close, with name / source / age chip and the map's Last pull price in grey.
#     Display only: the map maths keep the chain price (Last pull price). Always on.
rep('<div class="spot"><b id="spot">–</b><span class="chg" id="chg"></span></div>',
    '<div class="spot"><b id="spot">–</b><span id="tgPxChip"></span><span class="chg" id="chg"></span></div>')
rep('  const c=liveClock(), mtc=minsToClose(c);\n  document.getElementById("clk").textContent',
    '  try{ tgPxHdr(S,book); }catch(e){ console.error(e); }   // TEST PX\n  const c=liveClock(), mtc=minsToClose(c);\n  document.getElementById("clk").textContent')
# 25. (2026-12-02) DAY TRADE tab (tg_dtrade.js): the top 5 picked at 09:29 by scripts/daytrade_live.py
#     (data/test/daytrade.json, every minute) with the Live price from price_feed.py (price.json, every 2 s; was spot.json).
#     Own page in the Map & levels group, display only; production tabs untouched.
rep('">Focus</button>', '">Focus</button>\n        <button data-tab="dtrade" aria-pressed="false" title="TEST Day trade: the top 5 names picked at 09:29 (your focus picks first, then last night\'s best setups) - live price, 30-min opening range, yesterday\'s high / low, call / put wall read and today\'s break events">Day trade</button>')
rep('<main id="tabFocus" class="tab" hidden>', '<main id="tabDtrade" class="tab" hidden><div id="tgDtRoot"></div></main>\n  <main id="tabFocus" class="tab" hidden>')
rep('"compass","fuse","focus","desk"].includes(st.tab)', '"compass","fuse","focus","desk","dtrade"].includes(st.tab)')
rep('document.getElementById("tabFocus").hidden=st.tab!=="focus";',
    'document.getElementById("tabFocus").hidden=st.tab!=="focus"; document.getElementById("tabDtrade").hidden=st.tab!=="dtrade";   /* TEST DT */')
rep('  else if(st.tab==="focus"){ try{ renderFocusTab(se,d); }catch(e){ console.error(e); } }\n',
    '  else if(st.tab==="dtrade"){ try{ if(!TG_DT.d) tgDtTick(); tgDtRender(); }catch(e){ console.error(e); } }   // TEST DT\n  else if(st.tab==="focus"){ try{ renderFocusTab(se,d); }catch(e){ console.error(e); } }\n')
# 26. (2026-12-02) GB1 BUILDING STRIKE (tg_gb1.js): Map tab button "Building", OFF by default, display only. Orange trail =
#     0DTE strike with the most new contracts (5 min), bold amber = zero gamma, card under the map (new vs re-pricing).
#     Feed: data/test/gexchg_live.json from gexchg.py (thread in serve_cvx_test.py, reads live.json; 0 vendor calls).
rep('<button class="btn" id="tgFpBtn" ', '<button class="btn" id="tgGbBtn" aria-pressed="false" title="TEST GB1 Building strike (off by default): orange = the 0DTE strike where new contracts piled up in the last 5 minutes, bold amber = zero gamma, and a card under the map splitting each change into new contracts vs re-pricing. Display only.">Building</button><button class="btn" id="tgFpBtn" ')   # 2026-12-12: re-anchored (Fast spot removed)
rep('<div class="body" id="mapBody"><canvas id="mapC"></canvas><canvas id="mapO"></canvas>',
    '<div class="body" id="mapBody"><canvas id="mapC"></canvas><canvas id="tgGbO" style="pointer-events:none"></canvas><canvas id="mapO"></canvas>')
rep('      <div class="tip" id="mapTip"></div>\n', '      <div id="tgGbCard" hidden></div>\n      <div class="tip" id="mapTip"></div>\n')
rep('  docMapLabels(ctx,docL,w-padR-6,padT+10,h-padB,true);\n',
    '  docMapLabels(ctx,docL,w-padR-6,padT+10,h-padB,true);\n  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n')
# 27. (2026-12-03) COMPACT: the top-bar arrow (hdrMin, production 12/02) on the test page also hides the yellow test bar
#     and the option rows of every chart (CSS above, body.hmin). Title text says so. Display only.
rep('hb.title=on?"Show the full top bar":"Shrink the top bar";', 'hb.title=on?"Show the yellow bar, top bar and chart options":"Hide the yellow bar, top bar and chart options (more room for the charts)";   /* TEST compact */')
rep('aria-label="Shrink the top bar" title="Shrink the top bar">&#9650;</button>', 'aria-label="Hide the yellow bar, top bar and chart options" title="Hide the yellow bar, top bar and chart options (more room for the charts)">&#9650;</button>')
# 29. (2026-12-07) BR BOOK READ (tg_bookread.js): Map button "Book read" (OFF by default) + a card under the map from
#     data/test/book_reads.json (vs_reads job, morning): big-line badge, signed flip vs VolSignals, gamma at named levels,
#     calm-v0 check (Flow panel F1 series), Fed-day card. Display only: buildMap and every map number unchanged.
rep('<button class="btn" id="tgGbBtn" ', '<button class="btn" id="tgBrBtn" aria-pressed="false" title="TEST Book read (off by default): the one contract carrying the dealers\' short gamma, where the signed book flips (vs VolSignals), gamma at the 50 / 200-day and other levels, the afternoon calm check and the Fed-day card. Display only.">Book read</button><button class="btn" id="tgGbBtn" ')
rep('      <div id="tgGbCard" hidden></div>\n', '      <div id="tgGbCard" hidden></div>\n      <div id="tgBrCard" hidden></div>\n')
rep('  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n', '  try{ tgGbPaint(); }catch(e){ console.error(e); }   // TEST GB1\n  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n')
rep('<dt>Breakdown by strike</dt><dd>', '<dt>Book read (TEST, button next to Building)</dt><dd>One card under the map, built each morning from our <b>signed</b> position book. <b>Yellow pill</b> = the one contract dealers are most short and its share of their net short gamma (over 100% = everything else nets long; price near that strike matters more than usual). <b>Flip</b> = where the whole book (all expiries except tomorrow&rsquo;s) changes from short to long gamma, with the gap to VolSignals&rsquo; level when we have one (within 10 points = good). <b>Bar strip</b> = dealer gamma across price: red = their hedging speeds moves up, green = it slows them; dashed lines = 50 / 200-day averages, the flip (yellow), the biggest line and the biggest long strike; white = last close. Hover a line for its number. <b>Calm</b> (green pill) = after 1 pm today&rsquo;s options turned dealers from short to long gamma (customers sold them at the money) &mdash; expect a narrow afternoon; the score line says how often that held. <b>Fed</b> rows appear 5 sessions before a Fed day: what options price for the day vs how each 2026 Fed day moved (bar = move &divide; priced). Display only.</dd>\n          <dt>Breakdown by strike</dt><dd>')
# 30. (2026-12-12) SD NEW DEFINITIONS (tg_sd.js): Map button "New defs" (OFF by default) + a card under the map from
#     data/test/sd_live.json (sd_live.py, every minute): per book (0DTE / Week / Month / All, multi-select) the house
#     engine's gamma flip + vanna zero inside 3 expected moves, edge flag, flip zone, max gamma level. Display only.
rep('<button class="btn" id="tgBrBtn" ', '<button class="btn" id="tgSdBtn" aria-pressed="false" title="TEST New definitions (off by default): the house engine\'s gamma flip and vanna zero for each book you pick (0DTE, Week, Month, All) - nearest crossing inside 3 expected moves. The map itself is unchanged.">New defs</button><button class="btn" id="tgBrBtn" ')
rep('      <div id="tgBrCard" hidden></div>\n', '      <div id="tgBrCard" hidden></div>\n      <div id="tgSdCard" hidden></div>\n')
rep('  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n', '  try{ tgBrCard(); }catch(e){ console.error(e); }   // TEST BR\n  try{ tgSdCard(); }catch(e){ console.error(e); }   // TEST SD\n')
rep('<dt>Book read (TEST, button next to Building)</dt><dd>', '<dt>New defs (TEST, button next to Book read)</dt><dd>The new house definitions running live next to the map, for the books you tap: <b>0DTE</b> (today&rsquo;s expiry), <b>Week</b> (to this week&rsquo;s last trading day; on that day it is the same as 0DTE, shown once), <b>Month</b> (to the monthly expiry), <b>All</b> (every expiry; up to 31 days from the Convex minute pull at &plusmn;4.2% strikes &mdash; since 12/19, the optionsdata live feed had stopped &mdash; beyond that last night&rsquo;s full chain). Each book has its own <b>window</b> = 3 expected moves to its end, overnight included. <b>Gamma flip</b> = where the book&rsquo;s gamma changes sign, nearest to price inside the window; <b>EM away</b> = how many expected moves from price; <b>edge, not trusted</b> = we do not hold strikes far enough past it; <b>fine check</b> = the exact crossing when it differs by 1+ point; <b>FLIP ZONE</b> = two crossings within 1%. <b>Vanna zero</b> = the same for vanna. <b>Max gamma level</b> = the biggest gamma price in the window, not a pin. Contracts are weighted by OI + today&rsquo;s volume (&ldquo;activity&rdquo;, a proxy - not what dealers really hold); calls count +, puts &minus;. The map above is unchanged; the nightly old-vs-new score is on flip_compare.html. <b>Vanna zero, 0DTE: actual vs the 9:45 plan</b> (2026-12-19) = the chart at the top of the card: at the first minute after 9:45 the 0DTE book is frozen and only the clock moves, so the <b>dashed yellow line</b> is where the vanna zero should go by the close if nothing new trades; the <b>solid yellow line</b> is where it actually is, white is price. <b>ABOVE the plan</b> = new trades / IV pushed the vanna zero up since 9:45 (the early sign the flip zone is moving up); <b>ON the plan</b> (within a quarter of today&rsquo;s expected move) = the move so far is just the clock. The plan points are saved (sd_levels book 0dte_p945) so it can be scored. Display only.</dd>\n          <dt>Book read (TEST, button next to Building)</dt><dd>')
# 31. (2026-12-12) ONE TEST SWITCH + background scoring (Mithil 14:03 "just keep one toggle on and off" / "background
#     testing than visual"): Help entry for the yellow bar. The switch itself is drawn by tg_ui.js.
rep('<dt>New defs (TEST, button next to Book read)</dt><dd>', '<dt>Original switch (yellow bar)</dt><dd>The test map is the <b>standard</b> by default: Smile path (shadow greeks + smooth β), real 5-minute charm, the <b>var clock</b> (always on here: the projection to the close spends time like the market does, busy open and close, quiet lunch; the curve is the one in the house definitions file, so a change is made in one place), the vanna / charm zero line and the New defs card. <b>Original ON</b> = the main cockpit&rsquo;s MAP exactly (all of that off). The goal board scores standard vs original every night on the goal rules (reaction zone held, pin, close). Each candidate is still scored on its own in the background.</dd><dt>New defs (TEST, button next to Book read)</dt><dd>')
# 32. (2026-12-12) Help entry for the D18 header price (section 24).
rep('<dt>Original switch (yellow bar)</dt><dd>', '<dt>Header price (TEST, always on)</dt><dd>The big price at the top uses the house price names. <b>Live price</b> (mint) = the freshest quote under 2 minutes old from Schwab (CVForge index quote or optionsdata.ai only when Schwab is late or down), checked every 2 seconds. When there is no live price (SPX and NDX after 16:00 or before 09:30) it shows the <b>Calculated live price</b> (amber) = last close &times; how far ES / NQ futures moved since that close. Then <b>Today&rsquo;s close</b>, then <b>Last close</b>. The chip says which name, which source and how many seconds old. Grey <b>Last pull price</b> = the price in the last minute&rsquo;s option chain pull: the map and every number on it are calculated at that price, not at the header price. The % is vs Last close. Every live price is also saved to the database each minute (bars_1m, source price_feed) with each source&rsquo;s delay (price_source_age); day open / RTH / night / pre-market / day high-low are saved after the close (compass_daily).</dd><dt>Original switch (yellow bar)</dt><dd>')
# 33. (2026-12-13) VAR CLOCK from the house definitions (Mithil 15:12 / 15:15): the page's own curve is replaced by
#     houseVarW (house_consts.js, generated from trading_intel/greeks/defs.py D19). Always on in test (tg_ui.js).
rep("const VCW=(()=>{ const w=[]; for(let m=0;m<=960;m++){ const x=Math.max(0,Math.min(390,m-570)); w.push(m<570?1:1+1.5*Math.exp(-x/30)+Math.exp(-(390-x)/45)); }",
    "const VCW=(()=>{ const w=[]; for(let m=0;m<=960;m++){ w.push(houseVarW(m)); }   /* TEST 2026-12-13: curve from defs.py D19 */")
rep("<dt>Var clock</dt><dd>Lets the projection spend time like the market does (busy open and close, quiet lunch). Test view.</dd>",
    "<dt>Var clock</dt><dd>Lets the projection spend time like the market does (busy open and close, quiet lunch). <b>Test cockpit: always on</b> (button removed); the Original switch turns it off with the rest. Curve: house definitions file (one place).</dd>")
# 34. (2026-12-17) SPY / QQQ middle panel + Exposure expiries / basis: moved to production 2026-12-21 (inherited).
# 35. (2026-12-17 night, Mithil 23:19-23:40 "Same definition across board") ONE DEFINITION FOR EVERY MAP BOOK
#     (tg_books.js, TG flag bx, on in the standard): every book = OI (wide morning book) + today's volume (book30 minute
#     pull, contract by contract), each contract on its own clock. New "0+1" book button; Week = today through Friday
#     (with 0DTE); the "+ next expiry vol" switch is not used while the books carry volume. Original = production exactly.
rep('function nearRows(){ return nearRowsConvex(); }', 'function nearRows(){ return tgbNear(nearRowsConvex()); }   /* TEST BX */')
rep('if(!cp&&!pp) continue; out.push({k:r.k,sg,cp,pp,dte:r.dte,e:r.e,set:r.set||"PM",exp_t:r.exp_t||(r.e+"T16:00"),cal_ok:r.cal_ok!==false,fb,s0:S}); }',
    'if(!cp&&!pp&&!tgbHasVol(r)) continue; out.push({k:r.k,sg,cp,pp,dte:r.dte,e:r.e,set:r.set||"PM",exp_t:r.exp_t||(r.e+"T16:00"),cal_ok:r.cal_ok!==false,fb,s0:S}); }   /* TEST BX: a strike opened today has volume, no OI yet */')
rep('  const book=bookArg||st.mapBook||"all"; const near=book==="0dte"?null:nearRows(); const use0=book!=="week";',
    '  const book=bookArg||st.mapBook||"all"; TGB_CUR=book;\n  if(st.basis!=="oi"&&tgbOiOnly(book)){ const b0=st.basis; st.basis="oi"; try{ return buildMap(kind,se,d,bookArg,view); } finally{ st.basis=b0; } }   /* TEST 12/21: All = open interest only */\n  const near=book==="0dte"?null:nearRows(); const use0=book!=="week"||tgbOn();   /* TEST BX: Week includes today */')
rep('  if(book==="week"&&!near) return null;', '  if(book==="week"&&!near&&!tgbOn()) return null;')
rep('const nr=near||(book==="0dte"?nearRows():null);', 'const nr=near||(book==="0dte"?((TGB_CUR="raw"),nearRows()):null);')
rep('  const S=d.spot, dp=(d.step||5)/MAP_SUB, day=wkDayISO(), tC=MAP_T1-10, P=[];', '  if(st.basis!=="oi"&&tgbOiOnly(book)){ const b0=st.basis; st.basis="oi"; try{ return mfPinCalc(); } finally{ st.basis=b0; } }   /* TEST 12/21 */\n  const S=d.spot, dp=(d.step||5)/MAP_SUB, day=wkDayISO(), tC=MAP_T1-10, P=[];')
rep('  const col=P.map(p=>(live.length?greekCol("gamma",live,p,tyC):0)+(near.length?greekColWeek("gamma",near,p,tC,day):0));\n  const v=mfPinFrom(P,col,S);', '  const farP=tgbOiOnly(book)?tgbFarCol("gamma",P):null, col=P.map((p,i)=>(live.length?greekCol("gamma",live,p,tyC):0)+(near.length?greekColWeek("gamma",near,p,tC,day):0)+(farP?farP[i]:0));\n  const v=mfPinFrom(P,col,S);')
rep('      col=use0?col.map((v,i)=>v+nc[i]):nc.slice(); }\n    if(st.vol1==="1"){', '      col=use0?col.map((v,i)=>v+nc[i]):nc.slice(); }\n    if(farC) col=col.map((v,i)=>v+farC[i]);   /* TEST 12/21: All = every listed expiry */\n    if(st.vol1==="1"&&(!tgbOn()||tgbV1(book))){')
rep('  const liveRows=mapRowsAt(null,se,d); const byT=', '  const farC=tgbOiOnly(book)?tgbFarCol(kind,prices):null;   /* TEST 12/21 */\n  const liveRows=mapRowsAt(null,se,d); const byT=')
rep('    if(st.zeroR&&id==="mapRightC"&&(m.kind', '    if(id==="mapGammaC"&&tgbOiOnly(m.book)) tgbFlipOverlay(ctx,m,se,d,X,Y,padL,padT,W,H);   /* TEST 12/21: 0DTE + Week flips on All */\n    if(st.zeroR&&id==="mapRightC"&&(m.kind')
rep('  const live=book!=="week"?mapRowsAt(null,series(st.sym),d):[], near=book!=="0dte"?(nearRows()||[]):[];',
    '  const live=(book!=="week"||tgbOn())?mapRowsAt(null,series(st.sym),d):[], near=book!=="0dte"?((TGB_CUR=book),nearRows()||[]):[];   /* TEST BX */')
rep('near=nearRows()||[], ty=Math.max(MAP_T1-t0,1)/525600, step=d.step||5;', 'near=((TGB_CUR="raw"),nearRows()||[]), ty=Math.max(MAP_T1-t0,1)/525600, step=d.step||5;   /* TEST BX: Density keeps the morning OI book */')
rep('function v1On(){ return st.vol1==="1"&&', 'function v1On(){ return (!tgbOn()||tgbV1(st.mapBook))&&st.vol1==="1"&&')
rep('(st.mapBook||"0dte")==="0dte"?"0DTE":(st.mapBook==="week"?"1–7 DTE book":"0DTE + 1–7 DTE")',
    '(tgbLabel(st.mapBook)||((st.mapBook||"0dte")==="0dte"?"0DTE":(st.mapBook==="week"?"1–7 DTE book":"0DTE + 1–7 DTE")))')
rep('const bk=bookR; const bkTxt=bk==="0dte"?', 'const bk=bookR; const bkTxt=tgbLabel(bk)?tgbLabel(bk)+(bk==="0dte"?"":" · colour = above / below the average in view, NOT buy / sell"):bk==="0dte"?')   # 12/21: the right-hand map names its real book
rep('<button data-v="0dte" aria-pressed="false">0DTE</button><button data-v="week" aria-pressed="false">Week</button><button data-v="all" aria-pressed="true">All</button>',
    '<button data-v="0dte" aria-pressed="false">0DTE</button><button data-v="week" aria-pressed="false">Week</button><button data-v="all" aria-pressed="true">All</button></div><div class="seg" role="group" id="tgVolSeg" style="display:none" title="0DTE book, OI + vol: which volume. 0DTE vol = today&#39;s expiry. 0+1 vol = also the next expiry&#39;s volume, on its own clock."><button data-v="0" aria-pressed="true">0DTE vol</button><button data-v="1" aria-pressed="false">0+1 vol</button></div><div class="seg" role="group" id="tgFlSeg" style="display:none" title="All book: draw the 0DTE and Week flip lines. They follow the OI / OI + vol button."><button data-k="fl0" aria-pressed="true">0DTE flip</button><button data-k="flW" aria-pressed="true">Week flip</button>')
rep('<button data-v="0dte" aria-pressed="false">0DTE</button><button data-v="week" aria-pressed="false">Week</button><button data-v="all" aria-pressed="false">All</button>',
    '<button data-v="0dte" aria-pressed="false">0DTE</button><button data-v="week" aria-pressed="false">Week</button><button data-v="all" aria-pressed="false">All</button>')
rep('  syncSeg("mapBookSeg",st.mapBook||"all"); syncSeg("mapBookRSeg",bookR);', '  syncSeg("mapBookSeg",st.mapBook||"all"); syncSeg("mapBookRSeg",bookR); try{ tgbSync(); }catch(e){}   /* TEST BX */')
rep('<dt>Original switch (yellow bar)</dt><dd>', '<dt>Map books (TEST standard, 12/21)</dt><dd><b>0DTE</b> = today&rsquo;s expiry. On OI + vol choose <b>0DTE vol</b> or <b>0+1 vol</b> (adds the next expiry&rsquo;s volume). <b>Week</b> = today through the week&rsquo;s last session; on OI + vol it carries the volume of every one of those expiries, and on the last day it equals 0DTE. <b>All</b> = every listed expiry on <b>open interest only</b>: the basis button does not change it, so today&rsquo;s trading cannot move its flip. On All you can draw the <b>0DTE flip</b> (light blue) and the <b>Week flip</b> (orange); those two follow the OI / OI + vol button, and each label says which. Volume comes from the minute pull (about &plusmn;4.2% of price); strikes further out use open interest. Expiries past 7 days use the morning chain and are not re-priced during the day. The main cockpit&rsquo;s Map is unchanged: its All = today + 1&ndash;7 days.</dd>\n          <dt>Original switch (yellow bar)</dt><dd>')
# 36. (2026-12-22, Mithil 02:15) WX: 0DTE strikes out to 4.5 expected moves; RC: charm / vanna colour = the value itself
#     (tg_wide.js). Both in the standard; Original = production exactly.
rep('  const ks=snap?snap.k:[...live.keys()]; const out=[]; const isLive=snapIdx==null;',
    '  const ks=snap?snap.k:[...live.keys()]; const look=tgWideLook(d,live); const out=[]; const isLive=snapIdx==null;   /* TEST WX */')
rep('  ks.forEach((k,q)=>{ const lr=live.get(k); const oiC=lr?lr.cOI||0:0, oiP=lr?lr.pOI||0:0;',
    '  ks.forEach((k,q)=>{ const lr=look.get(k); const oiC=lr?lr.cOI||0:0, oiP=lr?lr.pOI||0:0;')
rep('  if(isLive) MF_STATS.fwd0=fb;\n  return out;\n', '  if(isLive) MF_STATS.fwd0=fb;\n  return tgWideAdd(out,snap,d,look,fb);   /* TEST WX */\n')
rep('if(d.x1) snap.n1=d.x1;', 'if(d.x1) snap.n1=d.x1; if(d.w0) snap.w0=d.w0;   /* TEST WX */')
rep('  // contours per column: zero crossings, local max (peak) and min (trough)\n',
    '  let rawC=false; if(TG.rc&&base&&kind!=="gamma"&&!st.gDet){ rawC=true; cgrid=grid; const q=tgRawScale(grid,times); dmax=q.pos; dneg=q.neg; }   /* TEST RC: vmax (peak / trough lines) unchanged */\n  // contours per column: zero crossings, local max (peak) and min (trough)\n')
rep('return {kind,prices,times,grid,cgrid,base,vmax,dmax,dneg,now,', 'return {kind,prices,times,grid,cgrid,base,rawC,vmax,dmax,dneg,now,')
rep('(m.kind==="gamma"&&m.dmax)?m.dmax:m.vmax;', '((m.kind==="gamma"||m.rawC)&&m.dmax)?m.dmax:m.vmax;')
rep('const SPLIT=!ZONE&&m.kind==="gamma"&&', 'const SPLIT=!ZONE&&(m.kind==="gamma"||m.rawC)&&')
rep('+", colour shows where it differs":""', '+(va.rawC?", colour = buy / sell":", colour shows where it differs"):""')
rep('" · colour = above / below the average in view, NOT buy / sell")', '(r&&r.rawC?" · colour = dealers buy / sell, it changes on the zero line":" · colour = above / below the average in view, NOT buy / sell"))')
rep('<dt>Original switch (yellow bar)</dt><dd>', '<dt>Map fixes (TEST standard, 12/22)</dt><dd><b>Strikes:</b> the 0DTE book now reaches 4.5 expected moves from price (set by today&rsquo;s at-the-money option volatility, about &plusmn;200 to &plusmn;300 SPX points) instead of a fixed &plusmn;100. It can widen during the day but never narrows, so strikes traded in the morning stay in. Applies to gamma, vanna and charm. <b>Colour:</b> on Charm and Vanna, orange = dealers buy, cyan = dealers sell, and the colour now changes exactly on the zero line in every book. Before, All and Week showed more or less than the average in view. The Original switch turns both off.</dd>\n          <dt>Original switch (yellow bar)</dt><dd>')
# 12. UI script before </body>
rep("\n})();\n</script>\n</body>", "\n" + UI + "\n})();\n</script>\n</body>")
open(out, "w", encoding="utf-8", newline="\n").write(H)
print("built", out, hashlib.sha256(H.encode("utf-8")).hexdigest()[:16], "from production", PROD_SHA[:16])
