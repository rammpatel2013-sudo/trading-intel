/* TEST ZR (2026-11-13; 2026-12-12 strike lines removed, Mithil 14:13) - display only, test cockpit only (MAP rule, 11/09).
   ZERO LINE on the right-hand Vanna and Charm maps (Mithil 11/13 14:12: "gamma flip line, we need similar line zero
   vanna on vanna, charm MAP"). Same rule and look as the Gamma Flip line (zoneLines: in each minute's column the
   zero crossing nearest that minute's price, joined while it moves <= 6 rows): yellow line + label
   "vanna zero 7,548 · zone 7,541-7,556". Button "Zero line" in the right pane, shown for Charm / Vanna; the TEST switch
   turns it on. Its levels are recorded in every 15-minute read-out (vzeros / czeros) and scored by goal_board.py. */
st.zeroR=load("tgZeroR","0")==="1";
/* ZR */
function tgZeroOverlay(ctx,m,X,Y,padL,padT,W,H){
  const ZL=zoneLines(m), P=r=>m.prices[0]+r*m.dp, runs=[]; let cur=[];
  ZL.forEach((o,j)=>{ if(o&&cur.length&&Math.abs(o.z-cur[cur.length-1].o.z)<=6){ cur.push({j,o}); return; } if(cur.length) runs.push(cur); cur=o?[{j,o}]:[]; }); if(cur.length) runs.push(cur);
  for(const [w,c] of [[6,"rgba(0,0,0,0.70)"],[3,"#FFD84D"]]){ ctx.strokeStyle=c; ctx.lineWidth=w; ctx.lineJoin="round"; ctx.setLineDash([]);
    for(const R of runs){ ctx.beginPath(); R.forEach((q,n)=>{ const x=X(m.times[q.j]), y=Y(P(q.o.z)); n?ctx.lineTo(x,y):ctx.moveTo(x,y); }); if(R.length===1) ctx.lineTo(X(m.times[R[0].j])+2,Y(P(R[0].o.z))); ctx.stroke(); } }
  let jn=0; for(let j=0;j<m.times.length;j++) if(m.times[j]<=Math.max(m.now,MAP_OPEN)) jn=j;
  const o=ZL[jn], col=m.grid[jn]||[], nm=m.kind==="vanna"?"vanna":"charm"; ctx.font="bold 13px system-ui";
  const all=col.length&&col.every(v=>v==null||v>=0);
  const txt=o?`${nm} zero ${fmtN(Math.round(P(o.z)))} · zone ${fmtN(Math.round(P(o.lo)))}–${fmtN(Math.round(P(o.hi)))}`
    :`no ${nm} zero in view: dealers ${all?"buy":"sell"} everywhere${m.kind==="vanna"?" on a vol rise":" from time"}`;
  const tw=ctx.measureText(txt).width, xn=X(m.times[jn]); let x=xn+8; if(x+tw+8>padL+W) x=xn-tw-16; x=Math.max(padL+4,x);
  let y=o?Y(P(o.z))-10:padT+46; y=Math.max(padT+40,Math.min(padT+H-6,y));
  ctx.fillStyle="#000000d0"; ctx.fillRect(x-4,y-13,tw+8,18); ctx.fillStyle="#FFD84D"; ctx.fillText(txt,x,y);
  if(!o&&m.cgrid&&m.cgrid!==m.grid){ const t2="colours here = more / less than the average in view, not buy / sell", w2=ctx.measureText(t2).width, x2=Math.max(padL+4,Math.min(x,padL+W-w2-8));   // 2026-12-21: one sign everywhere, yet the shading showed two colours
    ctx.fillStyle="#000000d0"; ctx.fillRect(x2-4,y+6,w2+8,18); ctx.fillStyle="#FFD84D"; ctx.fillText(t2,x2,y+19); } }
function tgZeroSync(){ const b=document.getElementById("tgZeroBtn"); if(!b) return; const ok=st.mapRight==="vanna"||st.mapRight==="charm"||!st.mapRight;
  b.style.display=ok?"":"none"; b.setAttribute("aria-pressed",!!st.zeroR);
  if(!b._zr){ b._zr=1; b.addEventListener("click",()=>{ st.zeroR=!st.zeroR; save("tgZeroR",st.zeroR?"1":"0"); tgZeroSync(); render(); }); } }
