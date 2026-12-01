/* TEST FS - Fast spot (2026-12-01, v2; rebuild of the lost 11/30 build). Display only: no map number changes.
   Mithil 11/30 "fast refresh spot price on map but use chain spot for calculation"; 12/01 "dont see any imp value to
   switch except spot price". Flow tab, button "Fast spot", OFF by default (off = nothing fetched, nothing drawn).
   Source: data/test/spot.json from scripts/cvxmap/spot_feed.py every 2 s (SPX = CVForge index quote, SPY / QQQ =
   optionsdata.ai; each backs the other up). On:
     - mint dashed line + right-edge tag at the fast price on the Flow map, with the last 10 minutes of 2-s ticks
     - header chip "⚡ 7,403.21 · 1s" and, when the map's chain price is > 3 SPX pts (0.30 SPY / QQQ) away from it,
       an amber "map 4.1 below" note
     - grey "fast spot stale" when spot.json is > 20 s old, from another day, or that symbol has no fresh source
   Drawn on its own canvas (tgFsO, under mapO so hover still works); renderMap repaints it after every redraw. */
st.fsOn=load("tgFsOn","0")==="1";
const TG_FS={d:null,tail:null,at:0,busy:false};
function tgFsFresh(){ const d=TG_FS.d; if(!d) return null; const o=d[st.sym]; if(!o||o.px==null) return null;
  const age=Date.now()/1000-d.t, today=liveClock().date;
  return {px:o.px,src:o.src,age:Math.max(0,age+(o.age||0)),ok:age<20&&o.src!=="stale"&&(!today||d.day===today)}; }
function tgFsGapLim(){ return st.sym==="SPX"?3:0.30; }
function tgFsHeader(){ const el=document.getElementById("tgFsHdr"); if(!el) return;
  if(!st.fsOn){ el.textContent=""; return; }
  const f=tgFsFresh(); if(!f){ el.innerHTML=` <span style="color:#8a94a3">⚡ waiting</span>`; return; }
  const live=st.live&&st.live[st.sym], cs=live&&live.spot;
  let g=""; if(f.ok&&cs>0){ const dv=cs-f.px; if(Math.abs(dv)>tgFsGapLim()) g=` <span style="color:#ffb347;font-weight:700">map ${fmtN(Math.abs(dv),2)} ${dv<0?"below":"above"}</span>`; }
  el.innerHTML=f.ok?` <span style="color:#3ff0c0;font-weight:800">⚡ ${fmtN(f.px,2)}</span> <span style="color:#c9d4e3">· ${Math.round(f.age)}s</span>${g}`
                   :` <span style="color:#8a94a3">⚡ fast spot stale</span>`; }
function tgFsPaint(){
  const cv=document.getElementById("tgFsO"); if(!cv) return;
  const {ctx,w,h}=fitCanvas(cv); ctx.clearRect(0,0,w,h); tgFsHeader();
  if(!st.fsOn||!geo||st.tab&&st.tab!=="flow") return;
  const f=tgFsFresh(); if(!f) return;
  const yMin=geo.padT, yMax=geo.h-geo.padB, x0=geo.padL, x1=geo.w-geo.padR, y=geo.Yk(f.px);
  const col=f.ok?"#3ff0c0":"#8a94a3";
  ctx.save(); ctx.beginPath(); ctx.rect(x0,yMin,x1-x0,yMax-yMin); ctx.clip();
  const tl=TG_FS.tail&&TG_FS.tail.tail&&TG_FS.tail.tail[st.sym];
  if(f.ok&&tl&&tl.length>1){ ctx.strokeStyle=col; ctx.lineWidth=2; ctx.globalAlpha=0.9;
    polyline(ctx,tl.filter(p=>p[0]>=geo.t0&&p[0]<=geo.t1).map(p=>[geo.X(p[0]),geo.Yk(p[1])])); ctx.globalAlpha=1; }
  if(y>=yMin&&y<=yMax){ ctx.setLineDash([6,4]); ctx.lineWidth=1.5; ctx.strokeStyle=col; ctx.beginPath(); ctx.moveTo(x0,y); ctx.lineTo(x1,y); ctx.stroke(); ctx.setLineDash([]);
    const last=tl&&tl.length?tl[tl.length-1]:null, xd=last&&last[0]<=geo.t1?geo.X(last[0]):x1-4;
    ctx.fillStyle=col; ctx.beginPath(); ctx.arc(Math.min(xd,x1-4),y,4,0,Math.PI*2); ctx.fill(); }
  ctx.restore();
  if(y>=yMin&&y<=yMax){ const txt="⚡"+fmtN(f.px,st.sym==="SPX"?1:2); ctx.font="bold 12px system-ui"; const tw=ctx.measureText(txt).width+8;
    ctx.fillStyle="#0b0f14"; ctx.fillRect(x1+1,y-9,Math.min(tw,geo.padR+20),18); ctx.fillStyle=col; ctx.fillText(txt,x1+5,y+4); }
  else { ctx.font="bold 12px system-ui"; ctx.fillStyle=col; ctx.fillText(`⚡${fmtN(f.px,2)} ${y<yMin?"↑ above view":"↓ below view"}`,x0+6,y<yMin?yMin+14:yMax-6); }
}
function tgFsTick(){ if(!st.fsOn||TG_FS.busy) return; TG_FS.busy=true;
  Promise.all([fetch("test/spot.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null),
               Date.now()-TG_FS.at>9000?fetch("test/spot_tail.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null):Promise.resolve(undefined)])
    .then(([d,t])=>{ if(d) TG_FS.d=d; if(t!==undefined){ TG_FS.at=Date.now(); if(t) TG_FS.tail=t; } tgFsPaint(); })
    .finally(()=>{ TG_FS.busy=false; }); }
function tgFsSync(){ const b=document.getElementById("tgFsBtn"); if(b) b.setAttribute("aria-pressed",st.fsOn); }
function tgFsInit(){ const b=document.getElementById("tgFsBtn"); if(!b||b._fs) return; b._fs=1;
  b.addEventListener("click",()=>{ st.fsOn=!st.fsOn; save("tgFsOn",st.fsOn?"1":"0"); tgFsSync(); if(st.fsOn){ TG_FS.at=0; tgFsTick(); } tgFsPaint(); });
  tgFsSync(); setInterval(tgFsTick,2000); if(st.fsOn) tgFsTick(); }
