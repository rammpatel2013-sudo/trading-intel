/* ── TEST 2026-12-17 (Mithil 23:19-23:40): ONE DEFINITION FOR EVERY MAP BOOK ──────────────────────────────────────
   "0 DTE: OI for today and today volume with their own clock · 0+1DTE: both days OI, volume for today n tomorrow with
   each their own clock · week: OI up to Friday and volume up to Friday with each volume their own clock" ... "Build this
   way on test. Same definition across board".
   Every book = OPEN INTEREST + TODAY'S VOLUME for the expiries in its window, each contract on its own clock:
     0DTE  today's expiry (the live chain, unchanged)
     0+1   today + the next listed date (AM monthly and PM weekly both, each on its own 09:30 / 16:00 clock)
     Week  today through this Friday (on a Friday: through next Friday - the same rule as Exposure > By index)
     All   today + every expiry in the morning book (1-7 days)
   Where the numbers come from:
     open interest  = the WIDE morning book (ti.json near_book, about 5,600-8,360 on SPX), exactly as now
     today's volume = book30_live.json (the minute pull, every expiry, about ±4.2%), matched contract by contract
                      (expiry + AM/PM + strike). Far strikes outside the pull get their volume in the next morning's OI.
   Never counted twice: today's expiry never comes from book30 (the week book has no same-day PM contract), and the old
   "+ next expiry vol" switch is ignored while these books are on (the next day's volume is already inside them).
   Basis as everywhere else: OI · Vol (volume only) · OI + vol (fixed naive sign) · OI + signed (measured buy / sell).
   Original switch = the main cockpit's MAP exactly (books OI only, 1-7 DTE week). MAP maths are not touched: only
   which contracts go in and with what position. */
const TGB={d:null,at:0,busy:false,m:null,mTs:null};
let TGB_CUR=null;
function tgbOn(){ return !!TG.bx; }
function tgbFetch(){ const now=Date.now(); if(TGB.busy||now-TGB.at<60e3) return; TGB.busy=true; TGB.at=now;
  fetch("book30_live.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).then(j=>{ TGB.busy=false;
    if(j&&(!TGB.d||j.ts!==TGB.d.ts)){ TGB.d=j; TGB.m=null; if(tgbOn()){ try{ _mapCaches.clear(); }catch(e){} try{ WK_CACHE.clear(); }catch(e){} if(st.tab==="map") render(); } } })
    .catch(()=>{ TGB.busy=false; }); }
function tgbVolMap(){ // e|set|k -> today's volume and its measured buy / sell split, for the symbol on screen
  const B=TGB.d&&TGB.d.syms&&TGB.d.syms[st.sym]; if(!B||!B.exps) return null;
  const key=TGB.d.ts+"|"+st.sym; if(TGB.m&&TGB.mTs===key) return TGB.m;
  const m=new Map(), at=(a,i)=>a?a[i]:undefined;
  for(const x of B.exps){ if(!(x.dte>=1)) continue;   // today's expiry never comes from here (the live chain owns it)
    (x.k||[]).forEach((k,i)=>m.set(x.e+"|"+(x.set||"PM")+"|"+k,{cV:+at(x.cV,i)||0,pV:+at(x.pV,i)||0,cb:at(x.cVb,i),cs:at(x.cVs,i),pb:at(x.pVb,i),ps:at(x.pVs,i)})); }
  TGB.m=m; TGB.mTs=key; return m; }
function tgbHasVol(r){ if(!tgbOn()||st.basis==="oi") return false; const M=tgbVolMap(); const v=M&&M.get(r.e+"|"+(r.set||"PM")+"|"+r.k); return !!(v&&(v.cV||v.pV)); }
function tgbWindow(book){ const w=TG.bxw||book||"all"; return ({p1:"p1",week:"week","0dte":"0dte"})[w]||"all"; }
function tgbKeep(rows,win){ // which morning-book expiries a book covers
  if(win==="all") return rows; if(win==="0dte") return [];
  const day=wkDayISO(), dates=[...new Set(rows.map(r=>r.e))].filter(e=>e>day).sort();
  if(win==="p1"){ const n=dates[0]; return rows.filter(r=>r.e===n); }
  const wd=new Date(day+"T12:00:00Z").getUTCDay(); let f=(5-wd+7)%7; if(f===0) f=7;
  const last=new Date(Date.parse(day+"T12:00:00Z")+f*864e5).toISOString().slice(0,10);
  return rows.filter(r=>r.e<=last); }
function tgbNear(rows){ // production near rows (OI positions) -> this book's window + today's volume by the basis
  if(!rows||!tgbOn()) return rows; tgbFetch();
  const kept=tgbKeep(rows,tgbWindow(TGB_CUR)); if(!kept.length) return null;
  if(st.basis==="oi"||(st.mapLed&&typeof ledBook==="function"&&ledBook())) return kept;
  const M=tgbVolMap(); if(!M) return kept;
  return kept.map(r=>{ const v=M.get(r.e+"|"+(r.set||"PM")+"|"+r.k); if(!v) return r; let cp=r.cp, pp=r.pp;
    if(st.basis==="vol"){ cp=v.cV; pp=v.pV; }
    else if(st.basis==="ois"&&v.cb!=null&&v.cs!=null&&v.pb!=null&&v.ps!=null){ cp+=v.cs-v.cb; pp+=v.pb-v.ps; }
    else { cp+=v.cV; pp+=v.pV; }
    return Object.assign({},r,{cp,pp}); }).filter(r=>r.cp||r.pp); }
function tgbLabel(book){ if(!tgbOn()) return null; const w=tgbWindow(book);
  return w==="0dte"?"0DTE":w==="p1"?"0DTE + next day (OI + today's volume)":w==="week"?"0DTE through Friday (OI + today's volume)":"0DTE + 1–7 DTE (OI + today's volume)"; }
function tgbSync(){ const show=tgbOn();
  if(!show){ if(st.mapBook==="p1"){ st.mapBook="all"; save("mapBook","all"); } if(st.mapBookR==="p1"){ st.mapBookR="all"; save("mapBookR","all"); } }   /* Original has no 0+1 book */
  for(const id of ["mapBookSeg","mapBookRSeg"]){ const b=document.querySelector("#"+id+' button[data-v="p1"]'); if(b) b.hidden=!show;
    const w=document.querySelector("#"+id+' button[data-v="week"]'); if(w) w.textContent=show?"Week":"Week";
    if(w) w.title=show?"Today through this Friday (on a Friday: through next Friday), OI + today's volume":"1–7 DTE book only (08:35 OI)"; }
  const v1=document.getElementById("mapVol1Seg"); if(v1) v1.style.opacity=show?"0.35":""; if(v1) v1.title=show?"TEST: not used - the 0+1 / Week / All books already carry the next days' volume":(v1.dataset.t0||v1.title); }
