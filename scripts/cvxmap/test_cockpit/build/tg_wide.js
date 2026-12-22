/* ── TEST 2026-12-22 (Mithil 02:15 "i think i asked you to build it"): two Map fixes, both part of the standard ──────
   WX  0DTE strikes by the vol-adjusted rule. The live feed's rows stop 100 points from price (SPX); the house rule
       wants strikes out to 4.5 expected moves (flip inside 3, strikes 1.5 further), held at the day's widest: the move
       left shrinks with the clock, the morning's volume does not. cvx_live.py now sends the rest of
       today's strikes beside the rows ("w0": k, s = IV, co / po = OI, cv / pv = volume, reach in points). They are added
       to the 0DTE book for gamma, vanna and charm; the price axis stays where it is.
   RC  Charm / vanna COLOUR = the value itself, so the colour changes on the zero line. Before, the All and Week books
       subtracted each column's middle value first and the colour only said "more or less than the average in view".
       Colour only: lines, numbers and flips do not use it. Orange = dealers buy, cyan = dealers sell (unchanged).
   Original switch = both off = the main cockpit's Map. ─────────────────────────────────────────────────────────── */
function tgWideLive(d){ return TG.wx&&d&&d.w0&&d.w0.k&&d.w0.k.length?d.w0:null; }
function tgWideLook(d,live){ // strike -> live row; a strike that left the 41 keeps its OI for the older minutes
  const w=tgWideLive(d); if(!w) return live; const m=new Map(live);
  w.k.forEach((k,i)=>{ if(!m.has(k)) m.set(k,{k,cOI:w.co[i],pOI:w.po[i],cV:w.cv[i],pV:w.pv[i]}); }); return m; }
function tgWideAdd(out,snap,d,look,fb){ // outside strikes of this minute (or of the live book) -> dealer rows
  const L=tgWideLive(d); if(!L) return out; const w=snap?snap.w0:L; if(!w||!w.k) return out;
  const S=snap?snap.x:d.spot, tobs=snap?tmin(snap.t):liveTobs(d), have=new Set(out.map(r=>r.k)), early=MAP_T1<16*60||FEED_END!==MAP_T1;
  w.k.forEach((k,i)=>{ if(have.has(k)||(!snap&&Math.abs(k-S)>L.reach)) return; const o=look.get(k)||{};
    const [cp,pp]=mapCP(k,o.cOI||0,o.pOI||0,w.cv[i]||0,w.pv[i]||0); if(!cp&&!pp) return;
    const r={k,sg:early?earlySg(w.s[i],tobs):w.s[i],cp,pp,s0:S}; if(fb) r.fb=fb; out.push(r); });
  return out.sort((a,b)=>a.k-b.k); }
function tgRawScale(grid,times){ // one scale per side; the weaker side never gets more than 4x the stronger one's stretch
  const a=[], b=[]; grid.forEach((col,j)=>{ if(times[j]<=MAP_T1-5) for(const v of col) if(v!=null) (v>=0?a:b).push(Math.abs(v)); });
  const q=x=>{ if(!x.length) return 0; x.sort((p,r)=>p-r); return x[Math.floor(x.length*0.95)]||0; };
  const p=q(a), n=q(b), m=Math.max(p,n,1e-9); return {pos:Math.max(p,m*0.25),neg:Math.max(n,m*0.25)}; }
