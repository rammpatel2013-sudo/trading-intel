/* TEST COCKPIT bar (2026-11-08): toggles, ALL OFF, link back to production, live stats, "My read" notes,
   and the 15-minute read-outs (proof test + per-toggle forward scoring). Everything posts to the TEST server only. */
(function(){
const bar=document.getElementById("tgBar"); if(!bar) return;
const prodURL=location.protocol+"//"+location.hostname+":8899/cvx_cockpit.html";
function post(path,obj){ try{ fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(obj)}).catch(()=>{}); }catch(e){} }
function ctx(){ const d=st.live&&st.live[st.sym]; return {live_ts:st.live&&st.live.ts||null,sym:st.sym,spot:d&&d.spot||null,smile:!!st.smileOn,basis:st.basis,book:st.mapBook||"all",toggles:Object.assign({},TG),page:"test-v1"}; }
function clearCaches(){ try{ _mapCaches.clear(); }catch(e){} try{ WK_CACHE.clear(); }catch(e){} }
function setTG(id,v){ TG[id]=v; tgApply(); tgSave(); clearCaches(); post("note",Object.assign({type:"toggle",id,value:v},ctx())); render(); draw(); }
/* 2026-12-12 (Mithil 14:03 "just keep one toggle on and off"): ONE switch. ON = every goal candidate together
   (Smile path = SG shadow + E2 smooth beta, D4 real 5-min charm, the vanna / charm zero line, the New defs card);
   OFF = production maths exactly. Each candidate is still scored on its own in the background (TG_CFGS read-outs,
   goal_board.py), whether or not the switch is on. */
/* 2026-12-13 (Mithil 14:23 "on test cockpit we should change and replaced with new with ? toggle to switch to old or
   original"; 15:15 "var clock, remove that button in test and make it on by default"): the test MAP is the STANDARD by
   default = every agreed candidate (Smile path, real 5-min charm, zero line, New defs card) + the var clock (curve from
   trading_intel/greeks/defs.py via house_consts.js). The one switch is now "Original": ON = the main cockpit's MAP
   exactly (all candidates off, var clock off). Saved per browser; a new browser starts on the standard. */
function testOn(){ return Object.entries(TG_TEST_SET).every(([k,v])=>TG[k]===v); }
function setTest(on){ for(const [id] of TG_DEF) TG[id]=false; if(on) Object.assign(TG,TG_TEST_SET); tgApply(); tgSave(); clearCaches();
  st.clockVar=!!on&&!!HOUSE.VAR_CLOCK_ON.test; save("clockVar",st.clockVar?"1":"0"); save("tgMode",on?"std":"orig");
  st.zeroR=!!on; save("tgZeroR",on?"1":"0"); try{ tgZeroSync(); }catch(e){}
  st.sdOn=!!on; save("tgSdOn",on?"1":"0"); try{ tgSdSync(); TG_SD.at=0; tgSdTick(); }catch(e){}
  post("note",Object.assign({type:"test_switch",value:!!on,mode:on?"standard":"original"},ctx())); render(); draw(); }
if(load("tgMode","std")==="std"&&!testOn()) setTest(true); else if(load("tgMode","std")==="std") { st.clockVar=!!HOUSE.VAR_CLOCK_ON.test; }
function allOff(){ setTest(false); }
function stats(){ const p=[];
  if(testOn()) p.push("STANDARD: Smile path (shadow + smooth β) · real 5-min charm · var clock · vanna / charm zero line · New defs card · books: 0DTE and Week on the basis button, All = every expiry on OI only · 0DTE strikes to 4.5 expected moves · charm / vanna colour changes on the zero line");
  else p.push("ORIGINAL: the main cockpit's MAP exactly");
  p.push("every candidate is scored in the background every 15 min, switch on or off");
  return p.join(" · "); }
function draw(){ const on=testOn();
  bar.innerHTML=`<div class="tg1"><b class="tgt">TEST COCKPIT</b>
    <button class="tgb tgmain${on?"":" on"}" id="tgMain" title="Original OFF (default) = the STANDARD map: Smile path (shadow + smooth β), real 5-min charm, the var clock, the vanna / charm zero line and the New defs card. Original ON = the main cockpit's MAP exactly.">Original <b>${on?"OFF":"ON"}</b></button>
    <span>${on?"standard maths":"original maths (= main cockpit)"}</span>
    <a class="tgprod" href="test/board.html" target="_blank">Goal board</a> <a class="tgprod" href="${prodURL}">Open production page (8899)</a>
    <span class="tgnote"><input id="tgRead" type="text" maxlength="400" placeholder="My read now (saved with the time and the switch)"><button id="tgReadBtn">Save read</button><span id="tgReadOk"></span></span></div>
    <div class="tg3" id="tgStats">${stats()}</div>`;
  document.getElementById("tgMain").addEventListener("click",()=>setTest(!testOn()));
  const saveRead=()=>{ const el=document.getElementById("tgRead"); const t=(el.value||"").trim(); if(!t) return; post("note",Object.assign({type:"read",text:t},ctx())); el.value="";
    const ok=document.getElementById("tgReadOk"); const c=liveClock(); ok.textContent=" saved "+tlabel(c.h*60+c.m); };
  document.getElementById("tgReadBtn").addEventListener("click",saveRead);
  document.getElementById("tgRead").addEventListener("keydown",e=>{ if(e.key==="Enter") saveRead(); e.stopPropagation(); }); }
draw(); setInterval(()=>{ const s=document.getElementById("tgStats"); if(s){ const h=stats(); if(s.innerHTML!==h) s.innerHTML=h; } },3000);

/* SCORING v1 read-outs (tracker §0.6): one per 15-minute slot 09:45–15:45 ET while this page is open. Each config is
   computed in its own task (the page stays responsive) and the record is posted once, append-only, to the test server. */
const done=new Set(); let busy=false;
async function readout(){ if(busy||!st.live||!st.live.SPX) return; const c=liveClock(), m=c.h*60+c.m;
  const close=tgSessionClose(); if(m<MAP_OPEN+15||m>Math.min(close,16*60)-15+3) return; const slot=Math.floor(m/15)*15; if(m-slot>3) return;
  const key=c.date+" "+tlabel(slot); if(done.has(key)) return; done.add(key); busy=true;
  try{ const rec=tgReadoutMeta(); if(!rec) return; rec.slot=tlabel(slot); rec.cfgs={}; const t0=performance.now();
    for(const [name,cfg] of TG_CFGS) for(const sm of [false,true]){ await new Promise(r=>setTimeout(r,0)); rec.cfgs[name+(sm?"|S":"|P")]=tgReadoutCfg(cfg,sm); }
    rec.ms=Math.round(performance.now()-t0); rec.current_toggles=Object.assign({},TG); rec.test_on=testOn(); rec.runner=/HeadlessChrome/.test(navigator.userAgent); rec.user_smile=!!st.smileOn; post("readout",rec); }
  finally{ busy=false; } }
setInterval(readout,20000); setTimeout(readout,5000);
try{ tgZeroSync(); }catch(e){}   // 2026-11-13 Zero line button
try{ tgPxInit(); }catch(e){}   // 2026-12-12 D18 header price (replaced Fast spot)
try{ tgGbInit(); }catch(e){}   // 2026-12-02 GB1 building strike
try{ tgBrInit(); }catch(e){}   // 2026-12-07 BR book read
try{ tgSdInit(); }catch(e){}   // 2026-12-12 SD new definitions
try{ tgDtInit(); }catch(e){}   // 2026-12-02 Day trade tab
})();
