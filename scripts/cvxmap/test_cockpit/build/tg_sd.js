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
function tgSdHtml(){
  const box="border:2px dashed #5DCAA5;margin:6px 0;padding:10px 12px;background:#0b0f14;color:#f2f5f8;font:15px system-ui,sans-serif";
  const d=TG_SD.d, B=d&&d.books&&d.books[st.sym];
  const chips=TG_SD_BOOKS.map(([k,l])=>`<button class="btn" data-sdbk="${k}" aria-pressed="${st.sdBooks.includes(k)}" style="font-size:15px;padding:4px 12px">${l}</button>`).join(" ");
  if(!B) return `<div style="${box}"><b style="font-size:16px">New definitions (TEST)</b> ${chips}<div style="margin-top:6px">waiting for sd_live (every minute, ${esc(st.sym)})</div></div>`;
  const rows=TG_SD_BOOKS.filter(([k])=>st.sdBooks.includes(k)).map(([k,l])=>tgSdRow(k,l,B[k],B.spot)).join("");
  const rate=d.rate||{};
  return `<div style="${box}">
    <div style="display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center"><b style="font-size:16px">New definitions (TEST)</b>${chips}</div>
    ${rows||'<div style="padding:6px 0">pick a book</div>'}
    <div style="font-size:12px;color:#8a94a3;margin-top:4px">${esc(d.basis||"")} · calls +, puts − (modeled gamma) · rate ${esc(rate.src||"")} ${esc(rate.asof||"")}${rate.fallback?" (last stored)":""} · ${esc((d.generated||"").slice(11,16))} · map unchanged; nightly score: flip_compare.html</div></div>`; }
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
