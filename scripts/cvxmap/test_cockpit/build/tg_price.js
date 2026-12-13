/* TEST PX - header price by the D18 names (2026-12-12; replaces Fast spot). Display only: no map number changes.
   Mithil 12/12 16:18: "main price header should use live price and calculated live price if no live price after
   market ... for calculation and math we need to use last pull price but for visual on desktop we need live price.
   need to know also where is which price come from and how delay quote is". Always on (it is the house rule, not a
   candidate), so the one TEST switch is not needed for it.
   Source: data/price.json from scripts/cvxmap/price_feed.py every 2 s (the one price owner; it also saves every
   minute to the database). Header order: Live price -> Calculated live price -> Today's close -> Last close.
   Header shows: the price, a chip "<name> · <source> · <age> s", the change vs Last close, and in grey the map's own
   price as "Last pull price" with its age (the price the maths use). price.json older than 20 s or from another
   day -> the header keeps the Last pull price and the chip says "price feed stale". */
const TG_PX={d:null,busy:false,S:null,bookSrc:"",init:false};
const PX_SRC={schwab:"Schwab",cvforge:"CVForge (FMP)",od:"optionsdata.ai",close:"close"};
function pxF(v,d=2){ return v==null||!isFinite(v)?"–":Number(v).toLocaleString("en-US",{minimumFractionDigits:d,maximumFractionDigits:d}); }
function tgPxSym(){ const d=TG_PX.d; if(!d||!d.syms) return null; const o=d.syms[st.sym]; if(!o||!o.header||o.header.px==null) return null;
  const fileAge=Date.now()/1000-d.t, today=liveClock().date;
  return {o,fileAge,ok:fileAge<20&&(!today||d.day===today)}; }
function tgPxPullAge(){ const ts=st.live&&st.live.ts; if(!ts) return null; const t=Date.parse(ts); return isFinite(t)?Math.max(0,(Date.now()-t)/1000):null; }
function tgPxHdr(S,book){ if(S!==undefined){ TG_PX.S=S; TG_PX.bookSrc=book&&book.src?book.src:""; } tgPxPaint(); }
function tgPxPaint(){
  const sp=document.getElementById("spot"), chip=document.getElementById("tgPxChip"), ce=document.getElementById("chg"); if(!sp||!chip) return;
  const f=tgPxSym(), S=TG_PX.S, pa=tgPxPullAge();
  const pull=S?`<span style="color:#8a94a3">· Last pull price ${pxF(S)}${pa!=null?" ("+Math.round(pa)+" s)":""} = map maths</span>`:"";
  if(!f||!f.ok){ chip.innerHTML=` <span style="color:#8a94a3">price feed ${f?"stale":"waiting"} · header = Last pull price</span>`; return; }
  const h=f.o.header, lc=f.o.last_close;
  sp.textContent=pxF(h.px);
  const live=h.name==="live", col=live?"#3ff0c0":h.name==="calculated_live"?"#ffcf5a":"#c9d4e3";
  const age=h.age!=null?` · ${Math.round(h.age+f.fileAge)} s`:"";
  chip.innerHTML=` <span style="color:${col};font-weight:800">${h.label||h.name}</span> <span style="color:#c9d4e3">· ${PX_SRC[h.src]||h.src||""}${age}</span> ${pull}`;
  if(ce&&lc>0){ const c=h.px/lc-1; ce.textContent=`${c>=0?"+":""}${(100*c).toFixed(2)}% vs Last close${TG_PX.bookSrc?" · "+TG_PX.bookSrc:""}`; ce.className="chg "+(c>=0?"up":"dn"); }
}
function tgPxTick(){ if(TG_PX.busy) return; TG_PX.busy=true;
  fetch("price.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).catch(()=>null)
    .then(d=>{ if(d) TG_PX.d=d; tgPxPaint(); }).finally(()=>{ TG_PX.busy=false; }); }
function tgPxInit(){ if(TG_PX.init) return; TG_PX.init=true; setInterval(tgPxTick,2000); tgPxTick(); }
