// Book read card (TEST BR, 2026-12-07) smoke check: serve a folder on :8765 with cvx_cockpit_test.html and
// test/book_reads.json (any vs_reads output), then: node tests/bookread.js shot.png  -> card shown, 0 JS errors from BR.
const {chromium}=require('playwright');
(async()=>{ const B=await chromium.launch(); const p=await (await B.newContext({viewport:{width:1600,height:1100},deviceScaleFactor:1})).newPage(); const errs=[];
 p.on('pageerror',e=>errs.push(String(e))); p.on('console',m=>{ if(m.type()==='error'&&!/Failed to load resource|404/.test(m.text())) errs.push('console: '+m.text()); });
 await p.addInitScript((TAB)=>{ localStorage.setItem('cockpit.tab',TAB); localStorage.setItem('cockpit.tgBrOn','1'); }, process.env.TAB||'flow');
 await p.goto('http://localhost:8765/cvx_cockpit_test.html'); await p.waitForTimeout(6000);
 const card=await p.evaluate(()=>{ const e=document.getElementById('tgBrCard'); return e?{hidden:e.hidden,html:e.innerHTML.slice(0,300),btn:!!document.getElementById('tgBrBtn')}:null; });
 console.log(JSON.stringify(card)); console.log('errors:',errs.filter(e=>/tgBr|BR/.test(e)).join(' | ')||'none from BR', '| all errors:',errs.length, errs.slice(0,3).join(' || '));
 const el=await p.$('#tgBrCard'); if(el&&!card.hidden) await el.screenshot({path:process.argv[2]}); await B.close(); })();
