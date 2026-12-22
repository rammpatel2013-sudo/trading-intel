/* TEST SD - New definitions (2026-12-12, Single Definition Plan). Display only: the map and every map number are unchanged.
   Mithil 12/12: "Currently MAP: OI + volume ... work very well ... make sure there will be improvement than worsening";
   books 0DTE / Week (to Friday) / Month (to the monthly expiry) / All, OI + volume labelled "activity"; multi-select books.
   Map tab button "New defs" (OFF by default; off = nothing fetched, card hidden). Source: data/test/sd_live.json (sd_live.py,
   every minute): per book the gamma flip and vanna zero from the house engine (nearest crossing inside 3 expected moves),
   Brent check, edge flag, flip zone, max gamma level, GEX at spot. Old = the map itself; the nightly flip_compare page
   (flip_compare.html) scores old vs new. */
st.sdOn=load("tgSdOn","0")==="1";
st.sdBooks=(load("tgSdBooks","0dte,all")||"0dte,all").split(",").filter(Boolean);
const TG_SD={d:null,busy:false,at:0};
const TG_SD_BOOKS=[["0dte","0DTE"],["week","Week"],["month","Month"],["all","All"]];
function tgSdBn(x){ if(x==null) return "–"; const s=x<0?"−":"+"; return s+"$"+Math.abs(x).toFixed(Math.abs(x)>=10?0:2)+"bn"; }
function tgSdLine(name,c,note){
  if(!c) return `<span style="color:#9DB0CA">${name}: <b>no crossing</b> inside the window</span>`;
  const bad=c.edge, tag=bad?`<span style="color:#F09595"> · edge, not trusted</span>`:"";
  const br=(c.brent!=null&&Math.abs(c.brent-c.price)>=1)?` <span style="color:#9DB0CA">(fine check ${fmtN(c.brent,1)})</span>`:"";
  return `${name} <b style="font-size:19px;color:${bad?"#F09595":"#FFD166"}">${fmtN(c.price,1)}</b>${br} <span style="color:#c9d4e3">${c.dist_em.toFixed(1)} EM away</span>${tag}`; }
function tgSdRow(key,label,r,S){
  if(!r) return `<div style="padding:6px 0;border-top:1px solid #27313f"><b>${label}</b> · waiting</div>`;
  if(r.same_as) return `<div style="padding:6px 0;border-top:1px solid #27313f"><b>${label}</b> · same as 0DTE today (the week's last day)</div>`;
  if(r.note) return `<div style="padding:6px 0;border-top:1px solid #27313f"><b>${label}</b> · ${esc(r.note)}</div>`;
  const g=r.gex_at_spot_bn, mg=r.max_gamma||{};
  return `<div style="padding:7px 0;border-top:1px solid #27313f;font-size:16px;line-height:1.5">
    <div><b style="font-size:17px">${label}</b> <span style="color:#9DB0CA">to ${esc(r.last_expiry)} · window ${fmtN(r.window[0],0)}–${fmtN(r.window[1],0)} (3 × ${fmtN(r.em,0)} pts${r.iv_how&&r.iv_how!=="interp"?", IV "+esc(r.iv_how):""})</span></div>
    <div>${tgSdLine("Gamma flip",r.gamma_flip)}${r.flip_zone?` <span style="color:#FFB000">· FLIP ZONE (2 crossings within 1%)</span>`:""}</div>
    <div>${tgSdLine("Vanna zero",r.vanna_zero)}</div>
    <div style="color:#c9d4e3">At ${fmtN(S,0)}: <b style="color:${(g||0)<0?"#F09595":"#5DCAA5"}">${tgSdBn(g)}</b> per 1% · max gamma level ${mg.max_abs!=null?fmtN(mg.max_abs,0):"–"} (not a pin)${(r.other_flips||[]).length?` · other crossings ${r.other_flips.map(x=>fmtN(x,0)).join(", ")}`:""}</div></div>`; }
/* 2026-12-19 view 2 (Mithil 04:10 "agree to view 2"): the 9:45 plan for the 0DTE vanna zero. sd_live holds the
   9:45 0DTE book fixed and moves only the clock (same house maths as the live line): dashed = where the vanna zero
   should be at each minute if nothing new traded; solid = where it actually is; white = price. The gap = new trades,
   IV and price since 9:45 (the clock part was known at 9:45). Display only. */
function tgSdMin(hm){ return +hm.slice(0,2)*60 + +hm.slice(3,5); }
function tgSdPlan(d,sym,em){
  const P=d.proj&&d.proj[sym], A=(d.path&&d.path[sym])||[];
  if(!P||!(P.pts||[]).length) return `<div style="padding:6px 0;color:#c9d4e3;font-size:16px"><b>9:45 plan</b> · made at the first minute after 9:45 (needs the 0DTE book)</div>`;
  const W=760,H=190,L=58,R=12,T=10,Bm=26, x=m=>L+(m-570)/(390)*(W-L-R);
  const rth=p=>tgSdMin(p[0])>=570&&tgSdMin(p[0])<=960, pl=P.pts.filter(p=>p[1]!=null&&rth(p)), ac=A.filter(p=>p[1]!=null&&rth(p)), sp=A.filter(p=>p[2]!=null&&rth(p));   // 9:30-16:00 only
  const vals=[...pl.map(p=>p[1]),...ac.map(p=>p[1]),...sp.map(p=>p[2])]; if(!vals.length) return "";
  let lo=Math.min(...vals),hi=Math.max(...vals); const g=Math.max(2,(hi-lo)*0.08); lo-=g; hi+=g;
  const y=v=>T+(hi-v)/(hi-lo)*(H-T-Bm), path=(a,i)=>a.map((p,k)=>(k?"L":"M")+x(tgSdMin(p[0])).toFixed(1)+" "+y(p[i]).toFixed(1)).join(" ");
  const tk=[]; const st=Math.pow(10,Math.floor(Math.log10((hi-lo)/3))); const step=[1,2,5,10].map(k=>k*st).find(k=>(hi-lo)/k<=4)||st*10;
  for(let v=Math.ceil(lo/step)*step;v<=hi;v+=step) tk.push(v);
  const now=ac.at(-1), nowM=now?tgSdMin(now[0]):null;
  const planNow=nowM==null?null:(pl.filter(p=>tgSdMin(p[0])<=nowM).at(-1)||null);
  const gap=now&&planNow?now[1]-planNow[1]:null, cut=Math.max(3,(em||0)*0.25);
  const word=gap==null?"waiting for the first plan point":gap>=cut?`<b style="color:#5DCAA5">ABOVE the 9:45 plan by ${fmtN(gap,0)}</b> - new trades / IV pushed the vanna zero up since 9:45`:gap<=-cut?`<b style="color:#F09595">BELOW the 9:45 plan by ${fmtN(-gap,0)}</b> - new trades / IV pushed it down since 9:45`:`<b style="color:#FFD166">ON the 9:45 plan</b> (${gap>=0?"+":"−"}${fmtN(Math.abs(gap),0)}) - the move so far is mostly the clock`;
  const mm=tgSdMin(P.made||"09:45");
  return `<div style="padding:6px 0 2px;border-top:1px solid #27313f">
    <div style="font-size:17px"><b>Vanna zero, 0DTE: actual vs the 9:45 plan</b></div>
    <div style="font-size:16px;margin:2px 0 4px">${word}${now?` · now <b>${fmtN(now[1],0)}</b>`:""}${planNow?` · plan for ${esc(planNow[0])} <b>${fmtN(planNow[1],0)}</b>`:""} · last plan point ${esc(pl.length?pl.at(-1)[0]:"–")} <b>${pl.length?fmtN(pl.at(-1)[1],0):"–"}</b></div>
    <svg viewBox="0 0 ${W} ${H}" style="width:100%;max-height:220px;display:block" role="img" aria-label="vanna zero actual vs 9:45 plan">
      ${tk.map(v=>`<line x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}" stroke="#27313f"/><text x="${L-6}" y="${y(v)+5}" fill="#c9d4e3" font-size="14" text-anchor="end">${fmtN(v,0)}</text>`).join("")}
      ${[600,660,720,780,840,900,960].map(m=>`<text x="${x(m)}" y="${H-6}" fill="#c9d4e3" font-size="14" text-anchor="middle">${m/60%12||12}${m>=720?"pm":"am"}</text>`).join("")}
      <line x1="${x(mm)}" x2="${x(mm)}" y1="${T}" y2="${H-Bm}" stroke="#9DB0CA" stroke-dasharray="2 4"/><text x="${x(mm)+4}" y="${T+14}" fill="#9DB0CA" font-size="13">plan made ${esc(P.made||"")}</text>
      ${sp.length?`<path d="${path(sp,2)}" fill="none" stroke="#FFFFFF" stroke-width="1.6" opacity=".85"/>`:""}
      ${pl.length?`<path d="${path(pl,1)}" fill="none" stroke="#FFD166" stroke-width="2.4" stroke-dasharray="7 6"/>`:""}
      ${ac.length?`<path d="${path(ac,1)}" fill="none" stroke="#FFD166" stroke-width="3"/>`:""}
    </svg>
    <div style="font-size:14px;color:#c9d4e3"><span style="color:#fff">━ price</span> · <span style="color:#FFD166">━ vanna zero now</span> · <span style="color:#FFD166">╌ 9:45 plan</span> (the 9:45 book held, only time moving) · "on plan" = within ${fmtN(cut,0)} pts (a quarter of today's expected move)</div></div>`; }
function tgSdHtml(){
  const box="border:2px dashed #5DCAA5;margin:6px 0;padding:10px 12px;background:#0b0f14;color:#f2f5f8;font:15px system-ui,sans-serif";
  const d=TG_SD.d, B=d&&d.books&&d.books[st.sym];
  const chips=TG_SD_BOOKS.map(([k,l])=>`<button class="btn" data-sdbk="${k}" aria-pressed="${st.sdBooks.includes(k)}" style="font-size:15px;padding:4px 12px">${l}</button>`).join(" ");
  if(!B) return `<div style="${box}"><b style="font-size:16px">New definitions (TEST)</b> ${chips}<div style="margin-top:6px">waiting for sd_live (every minute, ${esc(st.sym)})</div></div>`;
  const oiB=st.basis==="oi", pick=k=>oiB&&B[k+"_oi"]||B[k], tag=k=>(k==="month"||k==="all"||oiB)?" · OI only":" · OI + vol";   // 2026-12-21: the flip follows the basis button
  const rows=TG_SD_BOOKS.filter(([k])=>st.sdBooks.includes(k)).map(([k,l])=>tgSdRow(k,l+tag(k),pick(k),B.spot)).join("");
  const rate=d.rate||{};
  return `<div style="${box}">
    <div style="display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center"><b style="font-size:16px">New definitions (TEST)</b>${chips}</div>
    ${tgSdPlan(d,st.sym,(B["0dte"]||{}).em)}
    ${rows||'<div style="padding:6px 0">pick a book</div>'}
    <div style="font-size:12px;color:#8a94a3;margin-top:4px">${esc(d.basis||"")} · calls +, puts − (modeled gamma) · rate ${esc(rate.src||"")} ${esc(rate.asof||"")}${rate.fallback?" (last stored)":""} · 1-31 days: ${esc(B.near_src||"–")} · ${esc((d.generated||"").slice(11,16))} · map unchanged; nightly score: flip_compare.html</div></div>`; }
function tgSdCard(){ const el=document.getElementById("tgSdCard"); if(!el) return;
  if(!st.sdOn){ el.hidden=true; el.innerHTML=""; return; }
  el.hidden=false; el.innerHTML=tgSdHtml();
  el.querySelectorAll("[data-sdbk]").forEach(b=>b.addEventListener("click",()=>{ const k=b.dataset.sdbk, i=st.sdBooks.indexOf(k);
    if(i>=0) st.sdBooks.splice(i,1); else st.sdBooks.push(k); save("tgSdBooks",st.sdBooks.join(",")); tgSdCard(); })); }
function tgSdTick(){ if(!st.sdOn||TG_SD.busy||Date.now()-TG_SD.at<55e3&&TG_SD.d){ tgSdCard(); return; } TG_SD.busy=true;
  fetch("test/sd_live.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null)
    .then(d=>{ if(d){ TG_SD.d=d; TG_SD.at=Date.now(); } tgSdCard(); }).finally(()=>{ TG_SD.busy=false; }); }
function tgSdSync(){ const b=document.getElementById("tgSdBtn"); if(b) b.setAttribute("aria-pressed",st.sdOn); }
function tgSdInit(){ const b=document.getElementById("tgSdBtn"); if(!b||b._sd) return; b._sd=1;
  b.addEventListener("click",()=>{ st.sdOn=!st.sdOn; save("tgSdOn",st.sdOn?"1":"0"); tgSdSync(); TG_SD.at=0; tgSdTick(); });
  tgSdSync(); setInterval(tgSdTick,60000); if(st.sdOn) tgSdTick(); }
