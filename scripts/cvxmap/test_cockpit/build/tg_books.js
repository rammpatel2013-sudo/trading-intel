/* ── TEST 2026-12-21 (Mithil 18:28-18:40), replaces the 12/17 windows below where they differ ─────────────────────
     0DTE  today's expiry. OI button = open interest; OI + vol = + today's volume, and the volume choice "0DTE vol" or
           "0+1 vol" (= also the next expiry's volume, on its own clock). The separate 0+1 book button is gone.
     Week  today through the week's last session. OI = open interest; OI + vol = + the volume of EVERY expiry in it.
           On the week's last day Week = 0DTE.
     All   every listed expiry, OPEN INTEREST ONLY whatever the button says. Expiries past the morning book come from
           all_book.json (sd_live.py: the house chain behind the stored "all" flip) and are priced without the smile path.
   "All: only OI based. As flip matters most for this". On All the 0DTE and Week flips can be drawn as lines; those two
   follow the OI / OI + vol button. ─────────────────────────────────────────────────────────────────────────────────
   ── TEST 2026-12-17 (Mithil 23:19-23:40): ONE DEFINITION FOR EVERY MAP BOOK ──────────────────────────────────────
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
  const wd=new Date(day+"T12:00:00Z").getUTCDay(); const f=(5-wd+7)%7;   // 2026-12-21: on the last session nothing is left, so Week = 0DTE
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
function tgbBasisTxt(){ return st.basis==="oi"?"OI only":st.basis==="vol"?"today's volume only":st.basis==="ois"?"OI + signed volume":"OI + volume"; }
function tgbLabel(book){ if(!tgbOn()) return null; const w=tgbWindow(book);
  return w==="0dte"?"0DTE · "+tgbBasisTxt()+(tgbV1("0dte")?" (0+1)":""):w==="p1"?"0DTE + next day · "+tgbBasisTxt():w==="week"?"Week, today to the last session · "+tgbBasisTxt()
    :"ALL expiries · OI only"+(TGAB.d&&TGAB.d.syms&&TGAB.d.syms[st.sym]?"":" (far expiries not loaded: 0–7 days)"); }
/* All book: far expiries */
const TGAB={d:null,at:0,busy:false,rows:null,key:null,col:new Map()};
function tgbOiOnly(book){ return tgbOn()&&tgbWindow(book)==="all"; }
function tgbV1(book){ return tgbOn()&&st.vol1==="1"&&st.basis!=="oi"&&(book||"all")==="0dte"; }   // the 0+1 volume choice belongs to the 0DTE book
function tgabFetch(){ const now=Date.now(); if(TGAB.busy||now-TGAB.at<300e3) return; TGAB.busy=true; TGAB.at=now;
  fetch("all_book.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).then(j=>{ TGAB.busy=false; if(j&&(!TGAB.d||j.ts!==TGAB.d.ts)){ TGAB.d=j; TGAB.rows=null; TGAB.col.clear();
    try{ _mapCaches.clear(); }catch(e){} if(tgbOn()&&st.tab==="map") render(); } }).catch(()=>{ TGAB.busy=false; }); }
function tgbFarRows(){ // expiries after the last one the morning book holds, as Week rows (e, set, k, sg, cp, pp, fb)
  const A=TGAB.d&&TGAB.d.syms&&TGAB.d.syms[st.sym]; if(!A) return [];
  const nb=st.ti&&st.ti.near_book&&st.ti.near_book[st.sym], have=((nb&&nb.rows)||[]).reduce((m,r)=>r.e>m?r.e:m,wkDayISO()), key=TGAB.d.ts+"|"+st.sym+"|"+have;
  if(TGAB.rows&&TGAB.key===key) return TGAB.rows;
  const out=[], d0=dayNum(wkDayISO());
  for(const x of A.exps){ if(!(x.e>have)) continue; const dte=dayNum(x.e)-d0, exp_t=x.e+(x.set==="AM"?"T09:30":"T16:00");
    x.k.forEach((k,i)=>{ const cp=x.c[i]||0, pp=x.p[i]||0, sg=x.iv[i]; if(sg>0&&(cp||pp)) out.push({k,sg,cp,pp,dte,e:x.e,set:x.set,exp_t,cal_ok:true,fb:x.fb||0}); }); }
  TGAB.rows=out; TGAB.key=key; return out; }
function tgbFarCol(kind,prices){ // far expiries: smooth in price and over one day -> every 0.35% of price, straight line between, noon clock
  tgabFetch(); const rows=tgbFarRows(); if(!rows.length||!prices.length) return null;
  const lo=prices[0], hi=prices[prices.length-1], ck=[TGAB.key,kind,lo,hi,prices.length,TG.d4?1:0].join("|"); let c=TGAB.col.get(ck); if(c) return c;
  const n=Math.max(4,Math.ceil((hi/lo-1)/0.0035)), keep=[TG.sg,st.smileOn]; let v; TG.sg=false; st.smileOn=false;
  try{ v=Array.from({length:n+1},(_,i)=>greekColWeek(kind,rows,lo+(hi-lo)*i/n,765,wkDayISO())); } finally{ TG.sg=keep[0]; st.smileOn=keep[1]; }
  c=prices.map(p=>{ const f=(p-lo)/((hi-lo)||1)*n, i=Math.min(n-1,Math.max(0,Math.floor(f))); return v[i]+(v[i+1]-v[i])*(f-i); });
  if(TGAB.col.size>40) TGAB.col.clear(); TGAB.col.set(ck,c); return c; }
/* 0DTE and Week flip lines on the All map (gamma pane). Each is that book's own zero line, on the basis button. */
st.fl0=load("tgFl0","1")==="1"; st.flW=load("tgFlW","1")==="1";
const TGB_FL=[["fl0","0dte","0DTE flip","#7DF9FF"],["flW","week","Week flip","#FFB454"]];
function tgbFlips(m,se,d){ if(!tgbOiOnly(m.book)||m.kind!=="gamma") return []; const out=[];
  for(const [k,bk,nm,c] of TGB_FL){ if(!st[k]) continue; const q=buildMap("gamma",se,d,bk); if(!q) continue; const Z=zoneLines(q); let jn=0; q.times.forEach((t,j)=>{ if(t<=Math.max(q.now,MAP_OPEN)) jn=j; });
    out.push({k,nm,c,times:q.times,p:Z.map(o=>o?q.prices[0]+o.z*q.dp:null),now:Z[jn]?q.prices[0]+Z[jn].z*q.dp:null,jn}); }
  return out; }
function tgbFlipOverlay(ctx,m,se,d,X,Y,padL,padT,W,H){ let F=[]; try{ F=tgbFlips(m,se,d); }catch(e){ return; } finally{ TGB_CUR=m.book; }
  const b=st.basis==="oi"?"OI":st.basis==="vol"?"vol":st.basis==="ois"?"OI + signed":"OI + vol", lab=[];
  ctx.save(); ctx.beginPath(); ctx.rect(padL,padT,W,H); ctx.clip();
  for(const f of F){ for(const [w,c] of [[6,"rgba(0,0,0,0.75)"],[3,f.c]]){ ctx.strokeStyle=c; ctx.lineWidth=w; ctx.setLineDash(w===3?[10,5]:[]); ctx.beginPath(); let on=false, last=null;
      f.times.forEach((t,j)=>{ const p=f.p[j]; if(p==null||(last!=null&&Math.abs(p-last)>6*m.dp)){ on=false; } if(p!=null){ on?ctx.lineTo(X(t),Y(p)):ctx.moveTo(X(t),Y(p)); on=true; } last=p; }); ctx.stroke(); }
    lab.push([f,f.now==null?`${f.nm} · ${b}: none in view`:`${f.nm} · ${b} ${fmtN(Math.round(f.now))}`]); }
  ctx.setLineDash([]); ctx.font="bold 14px system-ui"; let used=[];
  lab.forEach(([f,t],i)=>{ const tw=ctx.measureText(t).width; let y=f.now==null?padT+H-10-20*i:Math.max(padT+16,Math.min(padT+H-8,Y(f.now)-7)); while(used.some(u=>Math.abs(u-y)<19)) y+=19; used.push(y);
    ctx.fillStyle="#000000d8"; ctx.fillRect(padL+4,y-14,tw+10,19); ctx.fillStyle=f.c; ctx.fillText(t,padL+9,y); });
  ctx.restore(); }
function tgbSync(){ const show=tgbOn();
  if(st.mapBook==="p1"){ st.mapBook="0dte"; save("mapBook","0dte"); syncSeg("mapBookSeg","0dte"); } if(st.mapBookR==="p1"){ st.mapBookR="0dte"; save("mapBookR","0dte"); }   /* 2026-12-21: 0+1 is a volume choice now, not a book */
  for(const id of ["mapBookSeg","mapBookRSeg"]){ const w=document.querySelector("#"+id+' button[data-v="week"]'); if(w) w.textContent=show?"Week":"Week";
    if(w) w.title=show?"Today through the week's last session. OI + vol = the volume of every expiry in it. On the last day Week = 0DTE.":"1–7 DTE book only (08:35 OI)";
    const a=document.querySelector("#"+id+' button[data-v="all"]'); if(a) a.title=show?"Every listed expiry, open interest only - the OI / OI + vol button does not change it":""; }
  if(show) tgabFetch(); const bk=st.mapBook||"all", seg=document.getElementById("tgVolSeg"), fl=document.getElementById("tgFlSeg");
  if(seg){ seg.style.display=show&&bk==="0dte"&&st.basis!=="oi"?"":"none"; syncSeg("tgVolSeg",st.vol1); if(!seg._w){ seg._w=1; seg.querySelectorAll("button").forEach(b=>b.addEventListener("click",()=>{ st.vol1=b.dataset.v; save("vol1",st.vol1); render(); })); } }
  if(fl){ fl.style.display=show&&bk==="all"?"":"none"; fl.querySelectorAll("button").forEach(b=>{ const k=b.dataset.k; b.setAttribute("aria-pressed",!!st[k]); if(!b._w){ b._w=1; b.addEventListener("click",()=>{ st[k]=!st[k]; save(k==="fl0"?"tgFl0":"tgFlW",st[k]?"1":"0"); render(); }); } }); }
}
