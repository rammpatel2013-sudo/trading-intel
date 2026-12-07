/* TEST BR - Book read (2026-12-07, X-harvest 12/06 plan 2.5-2.8). Display only: no map number changes.
   Mithil 12/07 "build whole list". Map tab button "Book read", OFF by default (off = nothing fetched, card hidden).
   Source: data/test/book_reads.json, written each morning by the vs_reads job (trading_intel/positions/book_read.py)
   from the signed position book; the calm check uses the Flow panel's F1 series already on the page (tgFpSeries).
   Card (SPX only):
     2.5 BIG LINE badge - the most dealer-short contract and its share of the dealers' NET short gamma (can pass 100%).
     1.4 FLIP           - where the signed all-expiry book changes sign (tomorrow's expiry left out) + gap to VolSignals.
     2.6 LEVELS         - a bar strip of dealer gamma across price (red = hedging speeds moves, green = slows them) with
                          the named levels marked; hover a level for its number.
     2.7 CALM           - rule calm-v0: today's 0DTE dealer gamma at spot turned from short to >= +$1bn after 13:00 ET
                          (customers sold the at-the-money options) = expect a narrow afternoon. Nightly score shown.
     2.8 FED            - shown from 5 sessions before an FOMC day: what is priced vs how 2026 Fed days moved. */
st.brOn=load("tgBrOn","0")==="1";
const TG_BR={d:null,busy:false,at:0,hover:null};
function tgBrBn(x){ if(x==null) return "–"; const s=x<0?"−":"+"; return s+"$"+Math.abs(x).toFixed(Math.abs(x)>=10?0:2)+"bn"; }
function tgBrCalmNow(){
  if(st.sym!=="SPX"||typeof tgFpSeries!=="function") return null; let ser=null; try{ ser=tgFpSeries(); }catch(e){ return null; }
  if(!ser||ser.length<30) return null; let lo=null, fire=null; const minG=1e9*((TG_BR.d&&TG_BR.d.calm&&TG_BR.d.calm.min_bn)||1);
  for(const r of ser){ if(r.t<585) continue; const g=r.oi+r.tr; lo=lo==null?g:Math.min(lo,g);
    if(r.t>=780&&r.t<=915&&g>=minG&&lo<=0){ fire={hm:r.hm,g}; break; } }
  const L=ser[ser.length-1]; return {fire,now:L.oi+L.tr,hm:L.hm}; }
function tgBrHtml(feed,calm){
  const box="border:2px dashed #ffcc00;margin:6px 0;padding:10px 12px;background:#0b0f14;color:#f2f5f8;font:15px system-ui,sans-serif";
  if(!feed||!feed.read||!feed.read.found) return `<div style="${box}"><b>Book read (TEST)</b> · waiting for this morning's book (vs_reads job, after pos_book)</div>`;
  const r=feed.read, L=r.line, pill=(t,bg,fg)=>`<span style="display:inline-block;padding:3px 10px;border-radius:14px;background:${bg};color:${fg};font-weight:700;font-size:17px">${t}</span>`;
  let top="";
  if(L) top+=pill((L.share_of_net_pct!=null?L.share_of_net_pct+"% ":"")+"ONE LINE: "+esc(L.contract), (L.share_of_net_pct||0)>=50?"#FFB000":"#39465a", (L.share_of_net_pct||0)>=50?"#000":"#f2f5f8")+
    ` <span style="color:#c9d4e3">${tgBrBn(L.gamma_bn)} of ${tgBrBn(L.net_bn)} net · rest ${tgBrBn(L.rest_bn)}</span>`;
  const gap=r.flip_vs_gap; const fl=r.flip!=null?`Flip <b style="font-size:18px;color:#FFD166">${fmtN(r.flip,0)}</b>`+(r.flip_vs!=null?` <span style="color:${Math.abs(gap)<=10?"#5DCAA5":"#F09595"}">(VS ${fmtN(r.flip_vs,0)}, ${gap>=0?"+":"−"}${fmtN(Math.abs(gap),0)})</span>`:""):"Flip: none in ±5%";
  const gs=r.gamma_at_spot_bn;
  const at=`At ${fmtN(r.spot,0)}: <b style="color:${(gs||0)<0?"#F09595":"#5DCAA5"}">${tgBrBn(gs)}</b> per 1% · ${(gs||0)<0?"dealers chase moves":"dealers lean on moves"}`;
  let calmTxt="";
  if(calm&&calm.fire) calmTxt=pill("CALM since "+esc(calm.fire.hm)+" · dealers long today's options "+tgBrBn(calm.fire.g/1e9),"#1f7a52","#fff");
  else if(calm) calmTxt=`<span style="color:#9DB0CA">Calm check (13:00–15:15): not fired · today's options ${tgBrBn(calm.now/1e9)} at ${esc(calm.hm)}</span>`;
  else calmTxt=`<span style="color:#9DB0CA">Calm check needs today's minute log (SPX)</span>`;
  const t=feed.calm&&feed.calm.tally; if(t) calmTxt+=` <span style="color:#8a94a3;font-size:13px">score: fired ${t.fired}, calm ${t.calm} · no-fire days calm ${t.baseline_calm}/${t.baseline_days}</span>`;
  let fed="";
  if(r.fed&&r.fed.sessions_to_go!=null&&r.fed.sessions_to_go<=5){ const F=r.fed, S=F.summary||{};
    const bars=(F.history||[]).map(h=>{ const w=Math.min(100,(h.ratio||0)/2.5*100); return `<div title="${esc(h.date)}: priced ${h.priced_pct??"–"}% (${esc(h.src)}), moved ${h.move_pct}%" style="display:grid;grid-template-columns:64px minmax(0,1fr) 120px;gap:8px;align-items:center"><span style="color:#9DB0CA">${esc(h.date.slice(5))}</span><div style="height:12px;background:#16202f;border-radius:3px;position:relative"><div style="position:absolute;left:40%;top:-2px;bottom:-2px;border-left:1px dashed #9DB0CA"></div><div style="width:${w.toFixed(0)}%;height:100%;background:${h.move_pct<0?"#E5484D":"#3DDC84"};border-radius:3px"></div></div><span>${h.move_pct>0?"+":""}${h.move_pct}% · ${h.ratio??"–"}×</span></div>`; }).join("");
    fed=`<div style="margin-top:8px;padding-top:8px;border-top:1px solid #27313f"><b style="font-size:16px">Fed ${esc(F.date)}</b> · ${F.sessions_to_go} session${F.sessions_to_go===1?"":"s"} · priced <b style="color:#FFD166">${F.priced_pct!=null?F.priced_pct+"%":"–"}</b> · 2026: lower on <b>${S.lower}/${S.n}</b>, moved &gt;1.5× priced <b>${S.over_1_5x}</b> times · ${esc(F.read)}<div style="font-size:13px;color:#9DB0CA;margin:4px 0">bar = move ÷ priced (dashed = 1×) · red down, green up</div>${bars}</div>`; }
  return `<div style="${box}">
    <div style="display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center"><b style="font-size:16px">Book read</b>${top}</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:6px;font-size:16px">${fl}<span>${at}</span></div>
    <canvas id="tgBrC" style="width:100%;height:96px;margin-top:6px;display:block"></canvas><div id="tgBrTip" style="font-size:14px;color:#FFD166;min-height:18px"></div>
    <div style="margin-top:4px">${calmTxt}</div>${fed}
    <div style="font-size:12px;color:#8a94a3;margin-top:4px">Book of ${esc(r.book_date)} (close ${fmtN(r.spot,0)}), all expiries except ${esc(r.expiry_left_out)} · signed book · TEST BR, display only</div></div>`; }
function tgBrStrip(){
  const cv=document.getElementById("tgBrC"), feed=TG_BR.d; if(!cv||!feed||!feed.read||!feed.read.curve) return;
  const {ctx,w,h}=fitCanvas(cv); ctx.clearRect(0,0,w,h); const C=feed.read.curve, lv=feed.read.levels||[];
  if(C.length<2) return; const x0=C[0][0], x1=C[C.length-1][0], X=x=>8+(w-16)*(x-x0)/(x1-x0), mx=Math.max(1e-9,...C.map(c=>Math.abs(c[1]))), mid=h/2-8;
  for(let i=0;i<C.length;i++){ const [x,g]=C[i], bw=Math.max(1,(w-16)/C.length-1), hh=Math.abs(g)/mx*(mid-4);
    ctx.fillStyle=g<0?"#E5484D":"#3DDC84"; ctx.fillRect(X(x)-bw/2,g<0?mid:mid-hh,bw,hh); }
  ctx.strokeStyle="#ffffff55"; ctx.beginPath(); ctx.moveTo(8,mid); ctx.lineTo(w-8,mid); ctx.stroke();
  ctx.font="bold 12px system-ui"; ctx.textAlign="center"; TG_BR.marks=[];
  for(const l of lv){ if(l.level<x0||l.level>x1) continue; const x=X(l.level), col=l.name==="close"?"#FFFFFF":l.name==="flip"?"#FFD166":"#7FB2FF";
    ctx.strokeStyle=col; ctx.setLineDash(l.name==="close"?[]:[4,3]); ctx.beginPath(); ctx.moveTo(x,2); ctx.lineTo(x,h-16); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle=col; ctx.fillText(fmtN(l.level,0),x,h-3); TG_BR.marks.push([x,l]); }
  ctx.textAlign="left";
  if(!cv._br){ cv._br=1; cv.addEventListener("mousemove",e=>{ const rc=cv.getBoundingClientRect(), mx_=e.clientX-rc.left; let best=null;
      for(const [x,l] of (TG_BR.marks||[])) if(Math.abs(x-mx_)<10&&(!best||Math.abs(x-mx_)<Math.abs(best[0]-mx_))) best=[x,l];
      const tip=document.getElementById("tgBrTip"); if(tip) tip.textContent=best?`${best[1].name} ${fmtN(best[1].level,0)}: ${tgBrBn(best[1].gamma_bn)} per 1% — hedging ${best[1].hedging}`:""; });
    cv.addEventListener("click",e=>cv.dispatchEvent(new MouseEvent("mousemove",e))); }
}
function tgBrCard(){ const el=document.getElementById("tgBrCard"); if(!el) return;
  if(!st.brOn||st.sym!=="SPX"){ el.hidden=true; el.innerHTML=""; return; }
  el.hidden=false; el.innerHTML=tgBrHtml(TG_BR.d,tgBrCalmNow()); try{ tgBrStrip(); }catch(e){ console.error(e); } }
function tgBrTick(){ if(!st.brOn||TG_BR.busy||Date.now()-TG_BR.at<120e3&&TG_BR.d) { tgBrCard(); return; } TG_BR.busy=true;
  fetch("test/book_reads.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null)
    .then(d=>{ if(d){ TG_BR.d=d; TG_BR.at=Date.now(); } tgBrCard(); }).finally(()=>{ TG_BR.busy=false; }); }
function tgBrSync(){ const b=document.getElementById("tgBrBtn"); if(b) b.setAttribute("aria-pressed",st.brOn); }
function tgBrInit(){ const b=document.getElementById("tgBrBtn"); if(!b||b._br) return; b._br=1;
  b.addEventListener("click",()=>{ st.brOn=!st.brOn; save("tgBrOn",st.brOn?"1":"0"); tgBrSync(); TG_BR.at=0; tgBrTick(); });
  tgBrSync(); setInterval(tgBrTick,60000); if(st.brOn) tgBrTick(); }
