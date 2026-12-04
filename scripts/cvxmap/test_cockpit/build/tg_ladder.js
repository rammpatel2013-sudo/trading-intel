/* TEST LAD - strike ladder in the Map tab's middle panel (2026-12-03, rule lad-v1). Display only: no map number changes.
   Mithil 12/03: keep the MAP maths as it is; the middle panel becomes a FZN Joe-style "dealer position strike profile"
   with a New / Old switch, New ON by default. The read-out text under it is hidden on the test page (he doesn't use it).
     New = data/test/ladder_live.json (ladder_feed.py, cvxmap-ladder container, from the tas_prints tape; 0 vendor calls):
           our sign rule (single legs at / near the bid or ask) + every decoded spread package (vertical, ratio, fly, condor,
           iron condor / fly) with one side per package; dealer = minus the customer; net = calls + puts (same gamma).
           Book follows the Gamma map's book: 0DTE = today's expiry only; Week / All = today's + the next expiry (1DTE).
           Bars = today's flow since 09:30 · ◇ = the net 30 minutes earlier · red ◆ + red tick = FADING (after 11:00: the
           net is down 20%+ from its peak today and lost 150+ contracts in the last 30 minutes). Tap / hover = numbers,
           including the open (yesterday's ledger, dealer side; still built from the raw chain, so shown as a number only).
     Old = the production "Breakdown by strike" (naive dealer book on the Map's basis), drawn by drawBreakdown unchanged.
   Test-page first-load defaults (Mithil 12/03, once; his later choices stick): Gamma map 0DTE book, right map Vanna on
   the All book, basis OI + vol, Smile ON. */
st.ladMode=load("tgLadMode","new");
if(load("tgDef1203","0")!=="1"){ st.mapBook="0dte"; save("mapBook","0dte"); st.mapBookR="all"; save("mapBookR","all");
  st.mapRight="vanna"; save("mapRight","vanna"); st.basis="oiv"; save("basis","oiv"); st.smileOn=true; save("smileOn","1"); save("tgDef1203","1"); }
const TG_LAD={d:null,at:0,busy:false,geo:null,sel:null,bound:false};
function tgLadFetch(force){ const now=Date.now(); if(TG_LAD.busy||(!force&&now-TG_LAD.at<30000)) return; TG_LAD.busy=true; TG_LAD.at=now;
  fetch("test/ladder_live.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null)
    .then(j=>{ TG_LAD.busy=false; if(j&&(!TG_LAD.d||j.asof!==TG_LAD.d.asof||j.day!==TG_LAD.d.day)){ TG_LAD.d=j; if(st.tab==="map"&&st.ladMode!=="old") render(); } }); }
function tgLadFresh(){ const d=TG_LAD.d; if(!d) return null; const c=liveClock(); return (!c||!c.date||d.day===c.date)?d:null; }
function tgLadBooks(d){ const bk=st.mapBook||"0dte"; return bk==="0dte"?d.books.slice(0,1):d.books; }
function tgLadAt(d,books,fi){ // per strike {c,p,net,open} at frame fi
  return d.k.map((k,j)=>{ let c=0,p=0,o=0; for(const b of books){ c+=b.c[fi][j]; p+=b.p[fi][j]; o+=b.open_c[j]+b.open_p[j]; } return {k,c,p,net:c+p,open:o}; }); }
function tgLadFading(d,books,j){ const n=d.t.length-1; if(n<6) return false; const tm=tmin(d.t[n]); if(tm<11*60) return false;
  let pk=0; for(let i=0;i<=n;i++){ let v=0; for(const b of books) v+=b.c[i][j]+b.p[i][j]; pk=Math.max(pk,Math.abs(v)); }
  let now=0,ago=0; for(const b of books){ now+=b.c[n][j]+b.p[n][j]; ago+=b.c[n-6][j]+b.p[n-6][j]; }
  return pk>=300&&Math.abs(now)<0.8*pk&&Math.abs(ago)-Math.abs(now)>=150; }
function tgLadBind(){ if(TG_LAD.bound) return; TG_LAD.bound=true;
  document.querySelectorAll("#tgLadSeg button").forEach(b=>b.addEventListener("click",()=>{ st.ladMode=b.dataset.v; save("tgLadMode",st.ladMode); syncSeg("tgLadSeg",st.ladMode); if(st.ladMode==="new") tgLadFetch(true); render(); }));
  const cv=document.getElementById("mapBreakC"), tip=document.getElementById("tgLadTip"); if(!cv||!tip) return;
  const pick=e=>{ const g=TG_LAD.geo; if(!g||st.ladMode==="old") return null; const r=cv.getBoundingClientRect(), y=e.clientY-r.top; let best=null,bd=1e9;
    for(const row of g.rows){ const dd=Math.abs(g.Y(row.k)-y); if(dd<bd){ bd=dd; best=row; } } return bd<=Math.max(8,g.rowH)?best:null; };
  const show=(e)=>{ const row=pick(e); if(!row){ tip.hidden=true; return; } TG_LAD.sel=row.k; const g=TG_LAD.geo, f=v=>v==null?"–":(v>0?"+":v<0?"−":"")+fmtN(Math.abs(Math.round(v)));
    tip.innerHTML=`<div style="font:700 17px system-ui;margin-bottom:4px">${fmtN(row.k)} <span style="font-weight:400;color:#9DB0CA;font-size:13px">${g.asof} · ${g.bookTxt}</span></div>
      <div style="display:grid;grid-template-columns:auto auto;gap:2px 14px;font-size:15px">
      <span style="color:#9DB0CA">calls</span><b style="color:#8f93ff;text-align:right">${f(row.c)}</b>
      <span style="color:#9DB0CA">puts</span><b style="color:#f0a050;text-align:right">${f(row.p)}</b>
      <span style="color:#9DB0CA">net</span><b style="text-align:right">${f(row.net)}</b>
      <span style="color:#9DB0CA">30 min ago</span><b style="text-align:right">${f(row.ago)}</b>
      <span style="color:#9DB0CA">open</span><b style="text-align:right">${f(row.open)}</b>
      <span style="color:#9DB0CA">status</span><b style="text-align:right;color:${row.fade?"#ff4d6d":"#cfd8e3"}">${row.fade?"fading":"–"}</b></div>`;
    const pr=cv.parentElement.getBoundingClientRect(); tip.hidden=false; const tw=tip.offsetWidth||170;
    tip.style.left=Math.max(4,Math.min(pr.width-tw-4,e.clientX-pr.left+12))+"px"; tip.style.top=Math.max(4,e.clientY-pr.top-60)+"px"; };
  cv.addEventListener("mousemove",show); cv.addEventListener("click",show); cv.addEventListener("mouseleave",()=>{ tip.hidden=true; }); }
function tgLadDraw(id,se,d,m){
  tgLadBind(); syncSeg("tgLadSeg",st.ladMode); tgLadFetch(false);
  const cv=document.getElementById(id); if(!cv) return; const {ctx,w,h}=fitCanvas(cv); ctx.clearRect(0,0,w,h); TG_LAD.geo=null;
  if(!m) return;
  const padL=46,padR=10,padT=8,padB=20, W=w-padL-padR, H=h-padT-padB;      // same frame as drawBreakdown = rows line up with the maps
  const p0=m.prices[0], p1=m.prices[m.prices.length-1], Y=p=>padT+H*(1-(p-p0)/(p1-p0));
  ctx.font="13px system-ui"; ctx.fillStyle="#cfd8e3";
  if(st.sym!=="SPX"){ ctx.fillText("New ladder: SPX only (Old shows this symbol)",padL,padT+16); return; }
  const L=tgLadFresh(); if(!L||!L.t||!L.t.length){ ctx.fillText("New ladder: waiting for today's tape (starts 9:31 ET)",padL,padT+16); return; }
  const books=tgLadBooks(L), n=L.t.length-1, cur=tgLadAt(L,books,n), ago=n>=6?tgLadAt(L,books,n-6):null;
  const rows=[]; cur.forEach((r,j)=>{ if(r.k<p0-1e-9||r.k>p1+1e-9) return; r.ago=ago?ago[j].net:null; r.fade=tgLadFading(L,books,j); rows.push(r); });
  if(!rows.length) return;
  let mx=1; for(let i=0;i<=n;i++){ const fr=tgLadAt(L,books,i); for(const r of fr) if(r.k>=p0&&r.k<=p1) mx=Math.max(mx,Math.abs(r.c),Math.abs(r.p),Math.abs(r.net)); }
  const mid=padL+W/2, half=W/2-6, rowH=H/Math.max(1,(p1-p0)/5), bh=Math.max(2,Math.min(9,rowH*0.38)), sx=v=>half*v/mx;
  ctx.strokeStyle=C("--rule"); ctx.beginPath(); ctx.moveTo(mid,padT); ctx.lineTo(mid,padT+H); ctx.stroke();
  for(const r of rows){ const y=Y(r.k);
    if(TG_LAD.sel===r.k){ ctx.fillStyle="#6b6ff733"; ctx.fillRect(padL,y-bh-2,W,2*bh+4); }
    ctx.fillStyle="#6b6ff7"; ctx.fillRect(Math.min(mid,mid+sx(r.c)),y-bh,Math.abs(sx(r.c)),bh);      // calls, dealer side
    ctx.fillStyle="#f0902e"; ctx.fillRect(Math.min(mid,mid+sx(r.p)),y,Math.abs(sx(r.p)),bh);         // puts, dealer side
    if(r.ago!=null){ const gx=mid+sx(r.ago); ctx.strokeStyle="#ffffffaa"; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(gx,y-4); ctx.lineTo(gx+4,y); ctx.lineTo(gx,y+4); ctx.lineTo(gx-4,y); ctx.closePath(); ctx.stroke(); }
    const nx=mid+sx(r.net); ctx.fillStyle=r.fade?"#ff4d6d":"#ffffff"; ctx.beginPath(); ctx.moveTo(nx,y-5); ctx.lineTo(nx+5,y); ctx.lineTo(nx,y+5); ctx.lineTo(nx-5,y); ctx.closePath(); ctx.fill();
    if(r.fade){ ctx.fillStyle="#ff4d6d"; ctx.fillRect(padL+W+2,y-bh,4,2*bh); } }
  const ys=Y(m.S); ctx.strokeStyle="#e74c3c"; ctx.setLineDash([3,3]); ctx.beginPath(); ctx.moveTo(padL,ys); ctx.lineTo(padL+W,ys); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle=C("--mute"); ctx.font="10px system-ui"; const pstep=(d&&d.step||5)*2; for(let p=Math.ceil(p0/pstep)*pstep;p<=p1;p+=pstep) ctx.fillText(fmtN(p),4,Y(p)+3);
  ctx.font="12px system-ui"; ctx.fillStyle="#cfd8e3"; ctx.fillText("− dealer short",padL+2,h-5); ctx.textAlign="right"; ctx.fillText(`${L.t[n]} · ${books.length>1?"0+1DTE":"0DTE"} · long +`,padL+W,h-5); ctx.textAlign="left";
  TG_LAD.geo={Y,rows,rowH,asof:L.t[n],bookTxt:books.length>1?"0DTE + 1DTE":"0DTE"};
}
