/* ── TEST 2026-12-17 (Mithil 13:46-13:59): SPY / QQQ strike view + Exposure expiry and basis choice ──────────────
   Why: SPY 718 (27k OI, almost all puts) was the put edge of the 716-718 pin on Convex's gxoi panel but hard to see on
   the cockpit. (1) Map middle panel: with SPY or QQQ picked it said "SPX only" -> now draws net gamma x contracts by
   strike (Convex gxoi style), re-priced at the live price, centred on price, ±1 expected move shaded, call / put walls
   labelled. (2) Exposure "By index" was today's expiry + start-of-day OI only -> pick the expiries (0DTE · 1DTE · Week ·
   All 0-31 days) and the basis (OI · OI + vol · Vol). (3) Its put wall was "biggest positive net gamma below price";
   now the house wall rule (greeks/wall_def.py): biggest CALL gamma x OI at or above price, biggest PUT gamma x OI at or
   below, on the expiries picked. Source: book30_live.json (the same minute pull the By greek view reads; no new feed,
   no vendor call); today's IV from live.json, other expiries the vendor IV re-timed (as exGreekCalc). Display only:
   the MAP maths are not touched. Dealer sign = naive (dealers long calls, short puts), not cleared positioning. */
const TGX_BOOKS={"0dte":"0DTE","1dte":"1DTE","week":"Week","all":"All (0–31 d)"}, TGX_BASIS={oi:"OI",oiv:"OI + vol",vol:"Vol"};
const TGX={book:null,basis:null,mBook:null,mBasis:null};
function tgxInit(){ if(TGX.book) return;
  TGX.book=load("tgxBook","0dte"); if(!TGX_BOOKS[TGX.book]) TGX.book="0dte";
  TGX.basis=load("tgxBasis","oi"); if(!TGX_BASIS[TGX.basis]) TGX.basis="oi";
  TGX.mBook=load("tgxMBook","next"); if(!["0dte","next"].includes(TGX.mBook)) TGX.mBook="next";
  TGX.mBasis=load("tgxMBasis","oi"); if(!TGX_BASIS[TGX.mBasis]) TGX.mBasis="oi"; }
function tgxToday(){ try{ return liveClock().date; }catch(e){ return new Date().toISOString().slice(0,10); } }
/* which listed expiries a choice covers: "0dte" today · "1dte" the next listed date · "next" today + the next date ·
   "week" today to this Friday (on a Friday: to next Friday) · "all" 0-31 days */
function tgxPick(exps,book){
  const live=exps.filter(x=>x.dte>=0&&x.dte<=31), dates=[...new Set(live.map(x=>x.e))].sort(), today=tgxToday();
  const nxt=dates.find(e=>e>today);
  if(book==="0dte") return live.filter(x=>x.dte===0);
  if(book==="1dte") return live.filter(x=>x.e===nxt);
  if(book==="next") return live.filter(x=>x.dte===0||x.e===nxt);
  if(book==="week"){ const wd=new Date(today+"T12:00:00Z").getUTCDay(); let f=(5-wd+7)%7; if(f===0) f=7; return live.filter(x=>x.dte<=f); }
  return live; }
/* per strike, on the picked expiries and basis: gamma $ per 1% (gc / gp), delta $ (dc / dp), contracts (qc / qp),
   vanna $ per vol pt (vc / vp); walls on gamma x OI (house rule) over the whole strike range of those expiries */
function tgxCalc(sym,book,basis,half){
  const B=EXG.d&&EXG.d.syms&&EXG.d.syms[sym], L=st.live&&st.live[sym];
  if(!B||!B.exps) return {err:"no 30-day book for "+sym+" yet (book30_live.json)"};
  const S=(L&&L.spot)||B.spot; if(!(S>0)) return {err:"no price"};
  const step=B.step||(sym==="SPX"?5:1), lo=S-half, hi=S+half, ts=(st.live&&st.live.ts)||EXG.d.ts, now=Date.parse(ts);
  const ivm=new Map(((L&&L.rows)||[]).map(r=>[r.k,r])), T0=Math.max((L&&L.T_greeks)||0,10/525600), iv0=(L&&L.iv>0)?Math.min(L.iv,3):0.2;
  const X=tgxPick(B.exps,book); if(!X.length) return {err:"no "+(TGX_BOOKS[book]||book)+" expiry in the book"};
  const acc=new Map(), wk=new Map(), used=new Set();
  for(const x of X){
    let T, re=1;
    if(x.dte===0) T=T0;
    else { const tau=(Date.parse(x.exp_t||(x.e+"T16:00"))-now)/60000; if(!(tau>0)) continue; T=tau/525600; re=Math.sqrt(x.dte*1440/tau); }
    used.add(x.e); const sT=Math.sqrt(T);
    for(let i=0;i<x.k.length;i++){ const k=x.k[i], cO=x.cOI[i]||0, pO=x.pOI[i]||0, cV=x.cV[i]||0, pV=x.pV[i]||0;
      const qc=basis==="oi"?cO:basis==="vol"?cV:cO+cV, qp=basis==="oi"?pO:basis==="vol"?pV:pO+pV;
      if(!cO&&!pO&&!qc&&!qp) continue;
      let sg;
      if(x.dte===0){ const r=ivm.get(k); const ci=r&&r.cIV>0?r.cIV:0, pi=r&&r.pIV>0?r.pIV:0; sg=k>=S?(ci||pi):(pi||ci); if(!(sg>0)) sg=iv0; }
      else { const ci=x.cIVv[i]||0, pi=x.pIVv[i]||0, v=k>=S?(ci||pi):(pi||ci); sg=v>0?v*re:0; }
      if(!(sg>0)) continue; sg=Math.min(3,Math.max(0.02,sg));
      const d1=(Math.log(S/k)+0.5*sg*sg*T)/(sg*sT), ph=trPhi(d1), gx=ph/(S*sg*sT);
      const w=wk.get(k)||{c:0,p:0}; w.c+=gx*cO; w.p+=gx*pO; wk.set(k,w);   // walls: gamma x OI, house rule
      if(k<lo-1e-9||k>hi+1e-9) continue;
      let a=acc.get(k); if(!a){ a={k,gc:0,gp:0,dc:0,dp:0,qc:0,qp:0,vc:0,vp:0}; acc.set(k,a); }
      const g=gx*S*S*0.01*100, dc=trCdf(d1), v=-ph*(d1-sg*sT)/sg*0.01*S*100;
      a.gc+=g*qc; a.gp-=g*qp; a.dc+=dc*S*100*qc; a.dp+=(dc-1)*S*100*qp; a.qc+=qc; a.qp+=qp; a.vc+=v*qc; a.vp-=v*qp; } }
  const rows=[]; for(let k=Math.ceil((lo-1e-9)/step)*step;k<=hi+1e-9;k+=step){ const kk=+k.toFixed(4); rows.push(acc.get(kk)||{k:kk,gc:0,gp:0,dc:0,dp:0,qc:0,qp:0,vc:0,vp:0}); }
  let cw=null,cwv=0,pw=null,pwv=0; for(const [k,o] of wk){ if(k>=S&&o.c>cwv){ cwv=o.c; cw=k; } if(k<=S&&o.p>pwv){ pwv=o.p; pw=k; } }
  let flip=null; for(let i=1;i<rows.length;i++){ const a=rows[i-1].gc+rows[i-1].gp, b=rows[i].gc+rows[i].gp;
    if(a&&b&&Math.sign(a)!==Math.sign(b)){ const z=rows[i-1].k+(rows[i].k-rows[i-1].k)*(-a)/(b-a); if(flip==null||Math.abs(z-S)<Math.abs(flip-S)) flip=z; } }
  const em=(L&&L.straddle>0)?L.straddle:S*((L&&L.iv>0)?L.iv:0.2)*Math.sqrt(T0);
  return {S,step,rows,cw,pw,flip,em,exps:[...used].sort()}; }
function tgxSeg(attr,opts,cur){ return `<span class="tgxseg">`+Object.entries(opts).map(([v,l])=>`<button data-${attr}="${v}" aria-pressed="${v===cur}" class="${v===cur?"active":""}">${l}</button>`).join("")+`</span>`; }
function tgxK(k){ return k==null?"–":fmtN(k,Math.abs(k-Math.round(k))<1e-9?0:1); }
function tgxLbl(e){ return e.slice(5).replace("-","/"); }

/* (1) Map middle panel for SPY / QQQ: net gamma x contracts by strike, highest strike on top */
function tgMpIdx(el){
  tgxInit(); exFetch(EXG,"book30_live.json",60e3); const sym=st.sym, dp=sym==="SPX"?0:2;
  const bar=`<div class="mphd">${tgxSeg("tmb",{"0dte":"0DTE",next:"+ next expiry"},TGX.mBook)} ${tgxSeg("tms",TGX_BASIS,TGX.mBasis)}</div>`;
  if(!EXG.d){ el.innerHTML=bar+`<div class="mpnote">${EXG.err?esc(EXG.err):"Loading the 30-day book …"}</div>`; return; }
  const L=st.live&&st.live[sym], S0=(L&&L.spot)||0, half=Math.max(S0*0.012,(L&&L.straddle>0?L.straddle:0)*2.5);
  const R=tgxCalc(sym,TGX.mBook,TGX.mBasis,half);
  if(R.err){ el.innerHTML=bar+`<div class="mpnote">${esc(R.err)}</div>`; return; }
  const A=[...R.rows].reverse(), net=r=>r.gc+r.gp;
  const Wd=Math.max(260,el.clientWidth||320), rh=Math.max(9,Math.min(18,Math.floor(((el.clientHeight||520)-70)/A.length))), top=16, H=top+A.length*rh+22, Lx=52, mid=Lx+(Wd-Lx)/2, hf=(Wd-Lx)/2-8;
  let mx=1; for(const r of A) mx=Math.max(mx,Math.abs(net(r))); const x=v=>mid+v/mx*hf;
  const yAt=v=>{ const k0=A[0].k; return top+(k0-v)/R.step*rh+rh/2; };
  let h="";
  { const y1=yAt(R.S+R.em), y2=yAt(R.S-R.em); h+=`<rect x="${Lx}" y="${Math.max(top,y1).toFixed(1)}" width="${Wd-Lx}" height="${Math.max(0,Math.min(H-22,y2)-Math.max(top,y1)).toFixed(1)}" fill="#FFD23F" opacity=".07"><title>±1 expected move (today's straddle ${fmtN(R.em,2)})</title></rect>`; }
  h+=`<line x1="${mid}" y1="${top-4}" x2="${mid}" y2="${H-18}" stroke="#30363d"/>`;
  const every=R.step<5?(A.length>30?2:1):(A.length>30?20:10);
  A.forEach((r,i)=>{ const y=top+i*rh, v=net(r), wall=r.k===R.cw?"CW":r.k===R.pw?"PW":"";
    if(wall||Math.abs(Math.round(r.k/every)*every-r.k)<1e-9) h+=`<text x="${Lx-4}" y="${y+rh-2}" fill="${wall==="CW"?EX_UP:wall==="PW"?EX_DN:"#C9D3E0"}" font-size="${wall?12:11}" font-weight="${wall?700:400}" text-anchor="end">${wall?wall+" ":""}${fmtN(r.k,R.step<5?0:0)}</text>`;
    if(v) h+=`<rect x="${Math.min(x(0),x(v)).toFixed(1)}" y="${y+1}" width="${Math.max(1,Math.abs(x(v)-x(0))).toFixed(1)}" height="${rh-2}" fill="${v>0?EX_UP:EX_DN}"><title>${sym} ${tgxK(r.k)}: net ${exUsd(v)} per 1% (calls ${exUsd(r.gc)} · puts ${exUsd(r.gp)}) · ${exCnt(r.qc)} calls / ${exCnt(r.qp)} puts</title></rect>`;
    if(wall) h+=`<line x1="${Lx}" x2="${Wd}" y1="${y+rh/2}" y2="${y+rh/2}" stroke="${wall==="CW"?EX_UP:EX_DN}" stroke-dasharray="4 3" opacity=".8"/>`; });
  { const y=yAt(R.S); h+=`<line x1="${Lx}" x2="${Wd}" y1="${y}" y2="${y}" stroke="#fff" stroke-width="1.5"/><text x="${Wd-14}" y="${y-3}" fill="#fff" font-size="12" text-anchor="end">now ${fmtN(R.S,dp)}</text>`; }
  if(R.flip!=null&&R.flip>=A[A.length-1].k&&R.flip<=A[0].k){ const y=yAt(R.flip); h+=`<line x1="${Lx}" x2="${Wd}" y1="${y}" y2="${y}" stroke="#FFD23F" stroke-dasharray="2 3"/><text x="${Lx+3}" y="${y-3}" fill="#FFD23F" font-size="11">sign flips ${fmtN(R.flip,dp)}</text>`; }
  h+=`<text x="${mid}" y="${H-5}" fill="#C9D3E0" font-size="11" text-anchor="middle">dealers short ← | → long gamma · biggest bar ${exUsd(mx)} per 1%</text>`;
  const out=(k,t)=>k!=null&&(k>A[0].k||k<A[A.length-1].k)?` · ${t} ${tgxK(k)} (off chart)`:"";
  el.innerHTML=bar+`<div class="mphd"><b>${sym}</b> net gamma × ${TGX_BASIS[TGX.mBasis]} · ${R.exps.map(tgxLbl).join(" + ")} · CW ${tgxK(R.cw)} · PW ${tgxK(R.pw)}${out(R.cw,"CW")}${out(R.pw,"PW")} <span style="color:#ffcc00">TEST</span></div><svg width="${Wd}" height="${H}" style="display:block">${h}</svg>`; }

/* (2) Exposure "By index": same four columns, now with expiries + basis; walls by the house rule */
function tgExIdx(){
  tgxInit(); exFetch(EXG,"book30_live.json",60e3); const sym=st.sym, dp=sym==="SPX"?0:2;
  const tog=`<button data-ex="total" aria-pressed="${exMode==="total"}">Total (call | put)</button><button data-ex="net" aria-pressed="${exMode==="net"}">Net</button>`
    +`<span class="tgxsep"></span>`+tgxSeg("txb",TGX_BOOKS,TGX.book)+`<span class="tgxsep"></span>`+tgxSeg("txs",TGX_BASIS,TGX.basis);
  exSet("exToggle",tog);
  if(!EXG.d){ exSet("exHead",`<h2>Exposure Board — ${esc(sym)}</h2>`); exSet("exSummary",`<div class="exnote">${EXG.err?esc(EXG.err):"Loading the 30-day book …"}</div>`); exSet("exDesc",""); exSet("exButterfly",""); exSet("exFoot",""); return; }
  const L=st.live&&st.live[sym], step=(EXG.d.syms&&EXG.d.syms[sym]&&EXG.d.syms[sym].step)||(sym==="SPX"?5:1);
  const R=tgxCalc(sym,TGX.book,TGX.basis,20*step);
  if(R.err){ exSet("exHead",`<h2>Exposure Board — ${esc(sym)}</h2>`); exSet("exSummary",`<div class="exnote">${esc(R.err)}</div>`); exSet("exDesc",""); exSet("exButterfly",""); exSet("exFoot",""); return; }
  const rows=R.rows, gT=rows.reduce((a,r)=>a+r.gc+r.gp,0), dT=rows.reduce((a,r)=>a+r.dc+r.dp,0);
  exSet("exHead",`<h2>Exposure Board — ${esc(sym)} @ ${fmtN(R.S,dp)} <span style="color:#ffcc00;font-size:14px">TEST</span></h2>`);
  const lv=(l,v,c)=>`<div class="exlv"><span class="exlvlbl">${l}</span><span class="exlvval" style="color:${c}">${v}</span></div>`;
  exSet("exSummary",`<div class="exlvl">${lv("Call wall",tgxK(R.cw),EX_UP)}${R.flip!=null?lv("Sign flips",fmtN(R.flip,dp),"#FFD23F"):""}${lv("Put wall",tgxK(R.pw),EX_DN)}${lv("Net gamma",exUsd(gT),gT>=0?EX_UP:EX_DN)}${lv("Net delta",exUsd(dT),dT>=0?EX_UP:EX_DN)}</div>`
    +`<div style="text-align:center;font-size:14px;color:${gT>=0?EX_UP:EX_DN}">${gT>=0?"Long gamma — dealers damp moves":"Short gamma — dealers chase moves"}</div>`);
  const qName=TGX.basis==="oi"?"Open interest":TGX.basis==="vol"?"Today's volume":"OI + today's volume";
  exSet("exDesc",`<b>${TGX_BOOKS[TGX.book]}: ${R.exps.map(tgxLbl).join(", ")}</b> · <b>${qName}</b> · ${rows.length} strikes around ${fmtN(R.S,dp)}, every ${fmtN(step,0)} · gamma at the live price. `
    +(exMode==="total"?`<b>Total</b>: puts left (red), calls right (green).`:`<b>Net</b>: calls + puts at each strike; right/green = dealers long, left/red = short.`)
    +` Walls = biggest call gamma × OI at or above price / put gamma × OI at or below, on these expiries (house rule; always OI). Dealer side assumed (long calls, short puts), not measured. Description only.`);
  const mk=r=>[r.k===R.cw?{c:EX_UP,t:"CW"}:null,r.k===R.pw?{c:EX_DN,t:"PW"}:null].filter(Boolean);
  const cols=[["Delta ($)","dp","dc",exUsd],["Gamma ($ per 1%)","gp","gc",exUsd],[TGX.basis==="oi"?"Open interest":TGX.basis==="vol"?"Volume today":"OI + volume","qp","qc",exCnt],["Vanna ($ per vol pt)","vp","vc",exUsd]];
  const near=rows.reduce((a,r)=>Math.abs(r.k-R.S)<Math.abs(a.k-R.S)?r:a,rows[0]).k;
  let html="";
  for(const [title,pk,ck,fmt] of cols){
    const isQ=pk==="qp", nv=r=>isQ?r.qc-r.qp:r[ck]+r[pk];
    const mx=Math.max(1e-12,...rows.map(r=>exMode==="net"?Math.abs(nv(r)):Math.max(Math.abs(r[pk]),Math.abs(r[ck]))));
    let rh="";
    for(const r of [...rows].reverse()){
      let lp=0,rp=0,lv2="",rv2="";
      if(exMode==="net"){ const v=nv(r); if(v<0){ lp=-v/mx*100; lv2=fmt(v); } else { rp=v/mx*100; rv2=v?fmt(v):""; } }
      else { lp=Math.abs(r[pk])/mx*100; rp=Math.abs(r[ck])/mx*100; lv2=r[pk]?fmt(r[pk]):""; rv2=r[ck]?fmt(r[ck]):""; }
      const m=mk(r), sp=r.k===near;
      rh+=`<div class="bfrow${sp?" bfspot":""}"${m.length?` style="border-top:1px dashed ${m[0].c}"`:""} title="${esc(sym)} ${tgxK(r.k)}: calls ${fmt(r[ck])} · puts ${fmt(r[pk])}">`
        +`<div class="bf-left">${lv2?`<span class="bfval">${lv2}</span>`:""}<div class="bfbar" style="width:${lp.toFixed(1)}%;background:${EX_DN}"></div></div>`
        +`<div class="bf-strike"${m.length?` style="color:${m[0].c};font-weight:800"`:""}>${m.length?m.map(z=>z.t).join("/")+" ":""}${sp?"▶":""}${tgxK(r.k)}</div>`
        +`<div class="bf-right"><div class="bfbar" style="width:${rp.toFixed(1)}%;background:${EX_UP}"></div>${rv2?`<span class="bfval">${rv2}</span>`:""}</div></div>`; }
    const lab=exMode==="net"?["Negative","Positive"]:["Put","Call"];
    html+=`<section class="exsec" style="position:relative;overflow:hidden"><div class="bfcol-title">${title}</div><div style="display:flex;justify-content:space-between;font-size:13px;color:#ddd;margin-bottom:4px"><span style="color:${EX_DN}">&larr; ${lab[0]}</span><span style="color:${EX_UP}">${lab[1]} &rarr;</span></div>${rh}</section>`; }
  exSet("exButterfly",html);
  exSet("exFoot",`30-day book ${esc((EXG.d.ts||"").slice(11,16))} ET · live price ${esc(((st.live&&st.live.ts)||"").slice(11,16))} ET · TEST view (production By index = 0DTE + OI only)`); }

document.addEventListener("click",e=>{ const b=e.target.closest&&e.target.closest("button[data-txb],button[data-txs],button[data-tmb],button[data-tms]"); if(!b) return; tgxInit();
  if(b.dataset.txb){ TGX.book=b.dataset.txb; save("tgxBook",TGX.book); }
  if(b.dataset.txs){ TGX.basis=b.dataset.txs; save("tgxBasis",TGX.basis); }
  if(b.dataset.tmb){ TGX.mBook=b.dataset.tmb; save("tgxMBook",TGX.mBook); }
  if(b.dataset.tms){ TGX.mBasis=b.dataset.tms; save("tgxMBasis",TGX.mBasis); }
  if(b.dataset.txb||b.dataset.txs){ if(st.tab==="exposure") exRender(); } else { try{ mapPosRender(); }catch(err){ console.error(err); } } });
