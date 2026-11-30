/* ==== TEST: BOOKS 30d (2026-11-25, Mithil 11/24, ships Mon 2026-11-30) - toggle b30, OFF by default ====
   "0DTE same, Week = true week, All = 30 days; every book OI + live volume; MAP +-300 pts."
   Source: data/book30_live.json (book30_feed.py, written by cvx_live.py from the SAME minute pull - no extra vendor call).
   With b30 ON:
     0DTE  = unchanged (live.json 0DTE rows, +-20 strikes = +-100 pts: the MAP rule keeps the 0DTE book as it is)
     Week  = every listed expiry 1-7 calendar days out (true week; was the 08:35 OI-only near_book)
     All   = 0DTE + every listed expiry 1-31 days out
     each contract's size = bookCP(OI, today's volume, buy/sell split) - the Basis button decides OI / vol / OI+vol / signed
     IV = live Week IV where live.json has the contract (<= 16 DTE, re-timed), else the vendor IV re-timed the same way
     price axis = +-300 pts around spot (the 0DTE book adds nothing past +-100; the other books do)
   Caveat (shown in the read-out): history columns use today's volume SO FAR for the 1-31 DTE books (no minute log of
   their volume yet), so earlier columns carry volume that traded later. The 0DTE book's history is unchanged.
   Turning b30 on also sets the left pane to 0DTE and the right pane to All (the comparison Mithil asked for). */
const TGB30={d:null,at:0,busy:false,err:""}, TGB30_W=300;
function tgB30Fetch(){ const now=Date.now(); if(!TG.b30||TGB30.busy||now-TGB30.at<60e3) return; TGB30.busy=true; TGB30.at=now;
  fetch("book30_live.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).then(j=>{ TGB30.busy=false; TGB30.err=j?"":"book30_live.json not found";
    if(j&&(!TGB30.d||j.ts!==TGB30.d.ts)){ TGB30.d=j; try{ clearCaches(); }catch(e){} render(); } }).catch(e=>{ TGB30.busy=false; TGB30.err=String(e); }); }
function tgB30Sym(){ return TGB30.d&&TGB30.d.syms&&TGB30.d.syms[st.sym]||null; }
function tgB30Key(){ return TG.b30?"b30"+(TGB30.d&&TGB30.d.ts||"none"):""; }
function tgB30Rows(book){ // near-book rows in the shape nearRowsConvex() returns, or null (then the page falls back to its own book)
  tgB30Fetch(); const B=tgB30Sym(); if(!B||!B.exps) return null;
  const S=st.live&&st.live[st.sym]&&st.live[st.sym].spot||B.spot||0; if(!(S>0)) return null;
  const maxD=book==="week"?7:31, open=mfLiveMin()>=MAP_OPEN+5, day=wkDayISO(), t=Math.max(mfLiveMin(),MAP_OPEN), out=[];
  for(const x of B.exps){ if(!(x.dte>=1&&x.dte<=maxD)) continue; const set=x.set||"PM", exp_t=x.exp_t||(x.e+"T16:00"), r0={e:x.e,set,exp_t,dte:x.dte};
    const tau=wkTauMin(r0,day,t); if(!(tau>0)) continue; const reT=Math.sqrt(x.dte*1440/tau);
    for(let i=0;i<x.k.length;i++){ const k=x.k[i]; if(Math.abs(k-S)>TGB30_W) continue;
      const a=(v)=>v&&v[i]!=null?v[i]:null;
      const [cp,pp]=bookCP(a(x.cOI),a(x.pOI),a(x.cV),a(x.pV),a(x.cVb),a(x.cVs),a(x.pVb),a(x.pVs)); if(!cp&&!pp) continue;
      const r={k,e:x.e,set,exp_t,dte:x.dte}; let sg=open?mfWeekLiveSg(r,S):null;
      if(!(sg>0)){ const v=otmIV(k,S,a(x.cIVv)||0,a(x.pIVv)||0); sg=v>0?Math.max(0.01,v*reT):0; }
      if(!(sg>0)) continue;
      out.push({k,sg,cp,pp,dte:x.dte,e:x.e,set,exp_t,cal_ok:true,fb:mfB(r),s0:S}); } }
  return out.length?out:null; }
function tgB30Ks(d){ // price axis strikes: +-300 pts when b30 is on and the 30-day file is in, else the 0DTE strikes (production)
  const ks=d.rows.map(r=>r.k).sort((a,b)=>a-b); if(!TG.b30) return ks; const B=tgB30Sym(); if(!B) return ks;
  const S=d.spot, step=d.step||B.step||5, lo=Math.max(B.lo||-Infinity,S-TGB30_W), hi=Math.min(B.hi||Infinity,S+TGB30_W); if(!(hi>lo)) return ks;
  const out=new Set(ks); for(let k=Math.ceil(lo/step)*step;k<=hi+1e-9;k+=step) out.add(+k.toFixed(4)); return [...out].sort((a,b)=>a-b); }
function tgB30Note(){ if(!TG.b30) return ""; const B=tgB30Sym();
  if(!B) return `Books 30d: ${TGB30.err||"waiting for book30_live.json"} - showing the normal books.`;
  const n=B.exps.filter(x=>x.dte>=1&&x.dte<=31).length;
  return `Books 30d (${(TGB30.d.ts||"").slice(11,16)}): Week = 1-7 days, All = 0DTE + ${n} expiries to 31 days, +-${TGB30_W} pts, OI + today's volume (Basis button). Earlier columns use today's volume so far.`; }
function tgB30On(){ // called when the toggle turns on: left 0DTE, right All
  try{ st.mapBook="0dte"; save("mapBook","0dte"); syncSeg("mapBookSeg","0dte"); }catch(e){}
  try{ st.mapBookR="all"; save("mapBookR","all"); if(typeof syncSeg==="function") syncSeg("mapBookRSeg","all"); }catch(e){}
  tgB30Fetch(); }
