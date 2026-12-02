/* TEST DT - Day trade tab (2026-12-02). Mithil 12/02: "select best or top 5 early am before market open and then focus
   on them only" / "better to create that as a tab ... and live price". Display only.
   Sources (both written under data/test/):
     daytrade.json  scripts/daytrade_live.py, every minute from the 09:29 pick: the 5 names, why each was picked, today's
                    1-minute closes, 30-min opening range, yesterday's high / low / close, day high / low, volume pace,
                    weekly call / put wall + hold / test read, today's events
     spot.json      scripts/cvxmap/spot_feed.py every 2 s: .dt[SYM] = optionsdata.ai price (~1 s old) + spot_tail.json
                    (last 10 min of 2-s ticks). Stale (> 20 s) -> the card falls back to the last 1-minute close.
   One card per name: live price + change vs yesterday's close, where price sits (vs 30-min range, yesterday's range),
   and a 09:30-16:00 chart: 1-minute path, fast tail, OR hi / lo, PDH / PDL, call / put wall, event markers. */
const TG_DT={d:null,s:null,tail:null,at:0,sAt:0,tAt:0,busy:false};
const DT_LONG=new Set(["or30_bo","pdh_bo","hod","fail_bd"]), DT_SHORT=new Set(["or30_bd","pdl_bd","lod","fail_bo"]);
const DT_NAME={or30_bo:"above 30-min range",or30_bd:"below 30-min range",pdh_bo:"above yesterday's high",pdl_bd:"below yesterday's low",
  hod:"new day high",lod:"new day low",fail_bo:"breakout failed",fail_bd:"breakdown failed",wall_hold:"wall holding",wall_test:"wall tested"};
function dtMin(iso){ const m=/T(\d\d):(\d\d)/.exec(iso||""); return m?(+m[1])*60+(+m[2]):null; }
function dtF(v,d=2){ return v==null||!isFinite(v)?"–":Number(v).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d}); }
function dtLive(sym){ const s=TG_DT.s, n=TG_DT.d&&TG_DT.d.names.find(x=>x.symbol===sym);
  const o=s&&s.dt&&s.dt[sym], age=s?Date.now()/1000-s.t+((o&&o.age)||0):1e9;
  if(o&&o.px&&o.src!=="stale"&&age<20&&s.day===TG_DT.d.day) return {px:o.px,age,fast:true};
  return n&&n.price?{px:n.price,age:null,fast:false}:null; }
function dtWhere(n,px){ const t=[]; const o=n.or30;
  if(o&&px!=null) t.push(px>o[0]?["above OR","#3fd07f"]:px<o[1]?["below OR","#ff6b6b"]:["inside OR","#c9d4e3"]);
  if(px!=null&&n.prev_high&&px>n.prev_high) t.push(["above PDH","#3fd07f"]); else if(px!=null&&n.prev_low&&px<n.prev_low) t.push(["below PDL","#ff6b6b"]);
  return t.map(([a,c])=>`<span class="dtchip" style="color:${c};border-color:${c}">${a}</span>`).join(""); }
function dtWall(n){ const p=[];
  if(n.pw_k) p.push(`<span style="color:#3fd07f">PW ${dtF(n.pw_k,n.pw_k%1?1:0)}${n.pw_read&&n.pw_read!=="-"?" "+n.pw_read:""}</span>`);
  if(n.cw_k) p.push(`<span style="color:#ff6b6b">CW ${dtF(n.cw_k,n.cw_k%1?1:0)}${n.cw_read&&n.cw_read!=="-"?" "+n.cw_read:""}</span>`);
  return p.join(" · "); }
function dtShell(){ const root=document.getElementById("tgDtRoot"); if(!root) return null;
  const d=TG_DT.d, syms=d?d.names.map(n=>n.symbol):[], key=(d&&d.day)+"|"+syms.join(",");
  if(root._key===key) return root; root._key=key;
  if(!d){ root.innerHTML=`<div class="dthead"><b>Day trade</b> <span>waiting for today's pick (scripts/daytrade_live.py, 09:29 ET)</span></div>`; return root; }
  root.innerHTML=`<div class="dthead" id="dtHead"></div><div class="dtgrid">`+syms.map(s=>`<section class="dtcard" data-sym="${s}">
    <div class="dtc1"><b class="dtsym">${s}</b><b class="dtpx" id="dtPx_${s}">–</b><span class="dtchg" id="dtChg_${s}"></span><span class="dtage" id="dtAge_${s}"></span></div>
    <div class="dtwhy">${(d.names.find(n=>n.symbol===s).why||"").replace(/</g,"&lt;")}</div>
    <div class="dtc2" id="dtTags_${s}"></div><canvas class="dtc" id="dtC_${s}"></canvas></section>`).join("")+`</div>
    <div class="dtev"><b>Events</b> <span class="dtsub">newest first · descriptions, not signals</span><ul id="dtEv"></ul></div>`;
  return root; }
function dtChart(cv,n,live){ const {ctx,w,h}=fitCanvas(cv); ctx.clearRect(0,0,w,h);
  const pl=8,pr=74,pt=10,pb=20, x0=pl, x1=w-pr, t0=570, t1=960, X=t=>x0+(t-t0)/(t1-t0)*(x1-x0);
  const bars=n.bars||[], tail=(TG_DT.tail&&TG_DT.tail.tail&&TG_DT.tail.tail[n.symbol])||[];
  const px=[...bars.map(b=>b[1]),...(live?[live.px]:[])]; if(!px.length){ ctx.fillStyle="#8a94a3"; ctx.font="14px system-ui"; ctx.fillText("no prices yet",x0+6,h/2); return; }
  let lo=Math.min(...px), hi=Math.max(...px); const ref=px[px.length-1], near=v=>v&&Math.abs(v/ref-1)<0.03;
  const lv=[]; const o=n.or30;
  if(o){ lv.push([o[0],"OR hi","#5aa9ff",[5,4]]); lv.push([o[1],"OR lo","#5aa9ff",[5,4]]); }
  if(n.prev_high) lv.push([n.prev_high,"PDH","#9aa6b6",[2,3]]); if(n.prev_low) lv.push([n.prev_low,"PDL","#9aa6b6",[2,3]]);
  if(n.cw_k) lv.push([n.cw_k,"CW"+(n.cw_read&&n.cw_read!=="-"?" "+n.cw_read:""),"#ff6b6b",[]]);
  if(n.pw_k) lv.push([n.pw_k,"PW"+(n.pw_read&&n.pw_read!=="-"?" "+n.pw_read:""),"#3fd07f",[]]);
  for(const l of lv) if(near(l[0])){ lo=Math.min(lo,l[0]); hi=Math.max(hi,l[0]); }
  const pad=Math.max((hi-lo)*0.08,ref*0.001); lo-=pad; hi+=pad; const Y=v=>pt+(hi-v)/(hi-lo)*(h-pt-pb);
  ctx.font="11px system-ui"; ctx.fillStyle="#6f7c8c"; ctx.strokeStyle="#1c2633"; ctx.lineWidth=1;
  for(const [t,lb] of [[570,"9:30"],[600,"10"],[660,"11"],[720,"12"],[780,"1"],[840,"2"],[900,"3"],[960,"4"]]){ ctx.beginPath(); ctx.moveTo(X(t),pt); ctx.lineTo(X(t),h-pb); ctx.stroke(); if(!(t===600&&X(600)-X(570)<34)) ctx.fillText(lb,X(t)-(t===960?14:6),h-5); }
  if(o){ ctx.fillStyle="rgba(90,169,255,0.07)"; ctx.fillRect(X(570),Y(o[0]),X(600)-X(570),Y(o[1])-Y(o[0])); }
  const tags=[];
  for(const [v,lb,c,dash] of lv){ if(!(v>lo&&v<hi)) continue; ctx.setLineDash(dash); ctx.strokeStyle=c; ctx.lineWidth=1.2; ctx.beginPath(); ctx.moveTo(x0,Y(v)); ctx.lineTo(x1,Y(v)); ctx.stroke(); ctx.setLineDash([]); tags.push([Y(v),lb+" "+dtF(v),c]); }
  ctx.strokeStyle="#c9d4e3"; ctx.lineWidth=1.6; polyline(ctx,bars.map(b=>[X(b[0]),Y(b[1])]));
  if(live&&live.fast&&tail.length>1){ ctx.strokeStyle="#3ff0c0"; ctx.lineWidth=2; polyline(ctx,tail.map(p=>[X(p[0]),Y(p[1])])); }
  for(const e of (TG_DT.d.events||[])){ if(e.symbol!==n.symbol||e.price==null) continue; const m=dtMin(e.ts); if(m==null) continue;
    const x=X(m), y=Y(e.price), up=DT_LONG.has(e.kind), dn=DT_SHORT.has(e.kind); if(!up&&!dn) continue;
    ctx.fillStyle=e.kind.startsWith("fail")?"#ffb347":up?"#3fd07f":"#ff6b6b"; ctx.beginPath();
    if(up){ ctx.moveTo(x,y+3); ctx.lineTo(x-5,y+11); ctx.lineTo(x+5,y+11); } else { ctx.moveTo(x,y-3); ctx.lineTo(x-5,y-11); ctx.lineTo(x+5,y-11); } ctx.fill(); }
  if(live){ const lastT=live.fast&&tail.length?tail[tail.length-1][0]:(bars.length?bars[bars.length-1][0]:570);
    ctx.fillStyle=live.fast?"#3ff0c0":"#c9d4e3"; ctx.beginPath(); ctx.arc(Math.min(X(lastT),x1-3),Y(live.px),4,0,Math.PI*2); ctx.fill();
    tags.push([Y(live.px),dtF(live.px),live.fast?"#3ff0c0":"#c9d4e3",1]); }
  tags.sort((a,b)=>a[0]-b[0]); let last=-99; ctx.font="bold 11px system-ui";
  for(const t of tags){ let y=Math.max(t[0],last+12); last=y; ctx.fillStyle="#0b0f14"; ctx.fillRect(x1+2,y-7,pr-3,13); ctx.fillStyle=t[2]; ctx.fillText(t[1],x1+5,y+4); } }
function tgDtRender(){ const root=dtShell(); if(!root||!TG_DT.d) return; const d=TG_DT.d;
  const hd=document.getElementById("dtHead"); const s=TG_DT.s, sAge=s?Date.now()/1000-s.t:null;
  if(hd) hd.innerHTML=`<b>Day trade</b> <span>top ${d.names.length} picked at the 09:29 start · levels updated ${String(d.ts).slice(11,16)} ET · live ${sAge!=null&&sAge<20&&s.day===d.day?`<b style="color:#3ff0c0">⚡ ${Math.round(sAge)}s</b>`:'<span style="color:#8a94a3">1-min (fast price off)</span>'}</span>`;
  for(const n of d.names){ const L=dtLive(n.symbol), px=L&&L.px;
    const e1=document.getElementById("dtPx_"+n.symbol); if(e1){ e1.textContent=dtF(px); e1.style.color=L&&L.fast?"#3ff0c0":"#f2f5f8"; }
    const e2=document.getElementById("dtChg_"+n.symbol); if(e2&&px&&n.prev_close){ const c=px/n.prev_close-1; e2.textContent=(c>=0?"+":"")+(100*c).toFixed(2)+"%"; e2.style.color=c>=0?"#3fd07f":"#ff6b6b"; }
    const e3=document.getElementById("dtAge_"+n.symbol); if(e3) e3.textContent=L?(L.fast?`⚡ ${Math.round(L.age)}s`:"1-min"):"";
    const e4=document.getElementById("dtTags_"+n.symbol); if(e4) e4.innerHTML=dtWhere(n,px)+(n.relvol!=null?`<span class="dtchip">vol x${dtF(n.relvol,1)}</span>`:"")+`<span class="dtwall">${dtWall(n)}</span>`;
    const cv=document.getElementById("dtC_"+n.symbol); if(cv) try{ dtChart(cv,n,L); }catch(err){ console.error(err); } }
  const ul=document.getElementById("dtEv"); if(ul) ul.innerHTML=(d.events||[]).slice(-25).reverse().map(e=>`<li><span class="dtt">${String(e.ts).slice(11,16)}</span> <b>${e.symbol}</b> <span style="color:${DT_LONG.has(e.kind)?"#3fd07f":DT_SHORT.has(e.kind)?"#ff6b6b":"#ffb347"}">${DT_NAME[e.kind]||e.kind}</span> ${dtF(e.price)} <span class="dtsub">${(e.detail||"").replace(/</g,"&lt;")}</span></li>`).join("")||'<li class="dtsub">none yet</li>'; }
function tgDtTick(){ if(st.tab!=="dtrade"||TG_DT.busy) return; TG_DT.busy=true; const now=Date.now();
  const j=u=>fetch(u,{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null);
  Promise.all([now-TG_DT.at>15000?j("test/daytrade.json"):Promise.resolve(undefined), j("test/spot.json"),
               now-TG_DT.tAt>8000?j("test/spot_tail.json"):Promise.resolve(undefined)])
    .then(([d,s,t])=>{ if(d!==undefined){ TG_DT.at=now; if(d&&(!TG_DT.d||d.day>=TG_DT.d.day)) TG_DT.d=d; } if(s) TG_DT.s=s; if(t!==undefined){ TG_DT.tAt=now; if(t) TG_DT.tail=t; } tgDtRender(); })
    .finally(()=>{ TG_DT.busy=false; }); }
function tgDtInit(){ if(TG_DT.init) return; TG_DT.init=1; setInterval(tgDtTick,2000);
  window.addEventListener("resize",()=>{ if(st.tab==="dtrade") tgDtRender(); }); }
function tgDtShow(){ TG_DT.at=0; TG_DT.tAt=0; tgDtTick(); tgDtRender(); }
