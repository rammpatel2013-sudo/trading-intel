/* TEST GB1 - Building strike (2026-12-02, rule gb1-v0). Display only: no map number changes.
   Mithil 12/02: TholviGex-style "max change GEX" + build / unwind on our cockpit, plus a zero-gamma line he can see.
   Map tab, button "Building", OFF by default (off = nothing fetched, nothing drawn, card hidden).
   Source: data/test/gexchg_live.json (gexchg.py, a thread in serve_cvx_test.py, from live.json every minute; 0 vendor calls)
   and data/test/scores/gb1_scoreboard.json (nightly 17:25 ET). On:
     - orange trail = the 0DTE strike with the most NEW contracts in the last 5 min (within +-25 pts), dashed line + tag now
     - bold amber trail = zero gamma (naive OI book, the get_cockpit_live maths) with its value at the right edge
     - card under the map: building strike, distance, zero gamma, 1/5/15/30-min bars split new contracts (orange) vs
       re-pricing (grey = price moved, nobody traded), one plain-English read line, the nightly score
   Drawn on its own canvas (tgGbO, under mapO so hover still works); renderMap repaints it after every redraw. */
st.gbOn=load("tgGbOn","0")==="1";
const TG_GB={d:null,sb:null,busy:false,sbAt:0};
function tgGbMoney(x){ if(x==null) return "–"; const a=Math.abs(x), s=x<0?"−":"+";
  return a>=1000?`${s}$${fmtN(a/1000,1)}bn`:`${s}$${fmtN(a,0)}M`; }
function tgGbFresh(){ const d=TG_GB.d; if(!d) return null; const today=liveClock().date; return (!today||d.day===today)?d:null; }
function tgGbCard(){ const el=document.getElementById("tgGbCard"); if(!el) return;
  if(!st.gbOn||st.sym!=="SPX"||st.tab&&st.tab!=="flow"){ el.hidden=true; el.innerHTML=""; return; }
  el.hidden=false; const d=tgGbFresh();
  const box="border:2px dashed #ffcc00;margin:6px 0;padding:10px 12px;background:#0b0f14;color:#f2f5f8;font:15px system-ui,sans-serif";
  if(!d){ el.innerHTML=`<div style="${box}"><b>Building strike (TEST GB1)</b> · waiting for today's feed (starts 9:35 ET, SPX only)</div>`; return; }
  const W=(d.win||[]).filter(x=>x.new!=null); const mx=Math.max(1e-9,...W.map(x=>Math.max(0,x.new)+Math.abs(x.rep||0)));
  const bars=W.map(x=>{ const a=Math.max(0,x.new)/mx*100, b=Math.abs(x.rep||0)/mx*100;
    return `<div style="display:grid;grid-template-columns:62px minmax(0,1fr) 190px;gap:10px;align-items:center;padding:4px 0">
      <span style="color:#9DB0CA">${x.w} min</span>
      <div style="display:flex;height:14px;background:#16202f;border-radius:3px;overflow:hidden"><div style="width:${a.toFixed(0)}%;background:#EF9F27"></div><div style="width:${b.toFixed(0)}%;background:#4a5870"></div></div>
      <span style="text-align:right"><span style="color:#FAC775">${tgGbMoney(x.new)}</span> <span style="color:#9DB0CA">/ ${tgGbMoney(x.rep)}</span></span></div>`; }).join("");
  const side=d.dist==null?"":(Math.abs(d.dist)<3?"on price":`${fmtN(Math.abs(d.dist),1)} pts ${d.dist>0?"above":"below"}`);
  const zg=d.flip!=null?`zero γ <b style="color:#ffb000">${fmtN(d.flip,1)}</b> · price ${fmtN(Math.abs(d.spot-d.flip),1)} ${d.spot>=d.flip?"above (long γ)":"below (short γ)"}`:"zero γ –";
  const sb=TG_GB.sb; let sc="";
  if(sb&&sb.days&&sb.days.length){ const L=sb.days[sb.days.length-1], p=v=>v==null?"–":Math.round(v*100)+"%";
    sc=`<div style="margin-top:6px;font-size:14px;color:#c9d4e3">Score ${L.day.slice(4,6)}/${L.day.slice(6,8)}: reached ${p(L.reach_top)} vs ${p(L.reach_oth)} · held ${p(L.hold_top)} vs ${p(L.hold_oth)} ${L.scored?(L.pass?'<b style="color:#5DCAA5">pass</b>':'<b style="color:#F09595">no pass</b>'):""} · ${sb.scored} of 10 days scored, ${sb.passes_first10} passed · ${sb.verdict}</div>`; }
  el.innerHTML=`<div style="${box}">
    <div style="display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline"><b style="font-size:16px">Where gamma is building now</b>
      <span style="font-size:18px;color:#FAC775;font-weight:700">${d.k!=null?fmtN(d.k,0):"–"}</span><span>${side}</span><span>${zg}</span>
      <span style="color:#8a94a3;font-size:13px">${(d.ts||"").slice(11,16)} · TEST GB1</span></div>
    <div style="display:flex;gap:14px;font-size:13px;color:#9DB0CA;margin:6px 0 2px"><span><span style="display:inline-block;width:10px;height:10px;background:#EF9F27"></span> new contracts</span><span><span style="display:inline-block;width:10px;height:10px;background:#4a5870"></span> re-pricing (price moved, nobody traded)</span><span>$ of delta per 1% move</span></div>
    ${bars}
    <div style="margin-top:6px;color:#FAC775;font-size:16px;line-height:1.4">${d.read||""}</div>${sc}</div>`; }
function tgGbTrail(ctx,pts,col,lw,alpha){ if(!pts||pts.length<2) return; ctx.strokeStyle=col; ctx.lineWidth=lw; ctx.globalAlpha=alpha;
  const P=pts.filter(p=>p[0]>=geo.t0&&p[0]<=geo.t1&&p[1]!=null); let seg=[];
  for(let i=0;i<P.length;i++){ if(seg.length&&P[i][0]-P[i-1][0]>3){ polyline(ctx,seg); seg=[]; } seg.push([geo.X(P[i][0]),geo.Yk(P[i][1])]); }
  if(seg.length>1) polyline(ctx,seg); ctx.globalAlpha=1; }
function tgGbTag(ctx,y,txt,col,x1,yMin,yMax){ if(y<yMin||y>yMax) return; ctx.font="bold 12px system-ui"; const tw=ctx.measureText(txt).width+8;
  ctx.fillStyle="rgba(11,15,20,.85)"; ctx.fillRect(x1-tw-2,y-9,tw,18); ctx.fillStyle=col; ctx.fillText(txt,x1-tw+2,y+4); }   // 12/03: tag inside the plot (was cut at the right edge)
function tgGbPaint(){
  const cv=document.getElementById("tgGbO"); if(!cv) return;
  const {ctx,w,h}=fitCanvas(cv); ctx.clearRect(0,0,w,h); tgGbCard();
  if(!st.gbOn||!geo||st.sym!=="SPX"||st.tab&&st.tab!=="flow") return;
  const d=tgGbFresh(); if(!d) return;
  const yMin=geo.padT, yMax=geo.h-geo.padB, x0=geo.padL, x1=geo.w-geo.padR;
  ctx.save(); ctx.beginPath(); ctx.rect(x0,yMin,x1-x0,yMax-yMin); ctx.clip();
  tgGbTrail(ctx,d.flip_trail,"#ffb000",3.5,0.95);
  tgGbTrail(ctx,d.trail,"#EF9F27",5,0.5);
  if(d.k!=null){ const y=geo.Yk(d.k); ctx.setLineDash([8,4]); ctx.lineWidth=1.5; ctx.strokeStyle="#FAC775"; ctx.beginPath(); ctx.moveTo(x0,y); ctx.lineTo(x1,y); ctx.stroke(); ctx.setLineDash([]); }
  ctx.restore();
  if(d.flip!=null) tgGbTag(ctx,geo.Yk(d.flip),"zero γ "+fmtN(d.flip,1),"#ffb000",x1,yMin,yMax);
  if(d.k!=null) tgGbTag(ctx,geo.Yk(d.k)+(d.flip!=null&&Math.abs(geo.Yk(d.k)-geo.Yk(d.flip))<18?18:0),"building "+fmtN(d.k,0),"#FAC775",x1,yMin,yMax);
}
function tgGbTick(){ if(!st.gbOn||TG_GB.busy) return; TG_GB.busy=true;
  const wantSb=Date.now()-TG_GB.sbAt>300e3;
  Promise.all([fetch("test/gexchg_live.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null),
               wantSb?fetch("test/scores/gb1_scoreboard.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null):Promise.resolve(undefined)])
    .then(([d,sb])=>{ if(d) TG_GB.d=d; if(sb!==undefined){ TG_GB.sbAt=Date.now(); if(sb) TG_GB.sb=sb; } tgGbPaint(); })
    .finally(()=>{ TG_GB.busy=false; }); }
function tgGbSync(){ const b=document.getElementById("tgGbBtn"); if(b) b.setAttribute("aria-pressed",st.gbOn); }
function tgGbInit(){ const b=document.getElementById("tgGbBtn"); if(!b||b._gb) return; b._gb=1;
  b.addEventListener("click",()=>{ st.gbOn=!st.gbOn; save("tgGbOn",st.gbOn?"1":"0"); tgGbSync(); if(st.gbOn){ TG_GB.sbAt=0; tgGbTick(); } tgGbPaint(); });
  tgGbSync(); setInterval(tgGbTick,20000); if(st.gbOn) tgGbTick(); }
