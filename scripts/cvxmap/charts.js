/* charts.js - 2026-12-22. The flip-through charts page (charts.html). Data: scripts/charts_feed.py. */
"use strict";
const L = LightweightCharts, $ = i => document.getElementById(i), UP = "#5BA8F5", DN = "#F0705A";
const mem = {get(k, d) { try { const v = localStorage.getItem("charts." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("charts." + k, JSON.stringify(v)); } catch { /* private window: lasts until closed */ } }};
let J = null, AT = new Map(), Q = [], i = 0, key = "my4", cur = null, D = null, B = [], SR = [], anch = null, rng = null, pick = "", first = null, tf = mem.get("tf", "D"), sp = mem.get("span", 1);
const flags = new Set(mem.get("flags", [])), lists = mem.get("lists", {}), forms = mem.get("forms", {});
const COLS = {chg: ["Day", "%"], gap: ["Gap", "%"], rvol: ["Volume", "x"], w1: ["Week", "%"], m1: ["Month", "%"], m3: ["3 months", "%"], m6: ["6 months", "%"], rs: ["Strength", ""], thrust: ["Thrust", ""], salesg: ["Sales", "%"], short: ["Short", "%u"], ti65: ["Trend", ""]};
const val = (c, j) => J.t[c][j], esc = s => String(s).replace(/[&<>"]/g, c => "&#" + c.charCodeAt() + ";");
function num(c, j) { const v = val(c, j), u = COLS[c][1]; if (v == null) return "–"; if (u === "%") return (v > 0 ? "+" : "") + (Math.abs(v) >= 100 ? Math.round(v) : v.toFixed(1)) + "%"; if (u === "x") return (v >= 99 ? "99+" : v.toFixed(1)) + "x"; return v + (u ? "%" : ""); }
const say = t => { $("msg").textContent = t || ""; };

/* ---- lists on the left ---- */
const sortOf = () => { const z = J.scans.find(z => z.id === key); if (z) return z.sort; return key[0] === "g" && key[1] === ":" ? "rs" : key === "groups" ? "thrust" : "chg"; };
function options() {
  const by = {}; J.scans.forEach(z => (by[z.who] = by[z.who] || []).push(z));
  const o = (v, t) => `<option value="${esc(v)}">${esc(t)}</option>`;
  const g = J.groups.find(g => "g:" + J.s[g.i] === key), mine = Object.keys(forms), ls = Object.keys(lists);
  $("q").innerHTML = Object.entries(by).map(([w, zs]) => `<optgroup label="${esc(w)}">` + zs.map(z => o(z.id, `${z.name} (${z.hits.length})`)).join("") + "</optgroup>").join("")
    + `<optgroup label="Groups">${o("groups", "Group strength")}${g ? o(key, "Inside " + J.s[g.i] + " " + g.name) : ""}</optgroup><optgroup label="Yours">${o("flags", `Flagged (${flags.size})`)}${ls.map(l => o("l:" + l, `${l} (${lists[l].length})`)).join("")}${mine.map(f => o("f:" + f, f)).join("")}${key === "try" ? o("try", "Formula, not saved") : ""}</optgroup>`;
  $("q").value = key;
}
async function open(k, keep) {
  key = k; mem.set("key", k === "try" ? "my4" : k);
  let q, note = "";
  const z = J.scans.find(z => z.id === k), toRows = a => a.map(s => AT.get(s)).filter(x => x != null);
  if (z) { q = z.hits; note = z.note; const no = Object.keys(COLOF).filter(n => new RegExp("\\b" + n + "\\b").test(z.f) && !J.t[COLOF[n]].some(x => x != null)); if (no.length) note += " Empty until this data is filled: " + no.map(n => J.fields[n].split(",")[0]).join(", ") + "."; }
  else if (k === "groups") { q = J.groups.map(g => g.i).sort((a, b) => (val("thrust", b) ?? -99) - (val("thrust", a) ?? -99)); note = "Funds against the average S&P 500 stock. Press Enter, or tap Inside, for the stocks a fund holds."; }
  else if (k.startsWith("g:")) { const g = J.groups.find(g => J.s[g.i] === k.slice(2)); q = g ? [...g.holds].sort((a, b) => (val("rs", b) ?? -1) - (val("rs", a) ?? -1)) : []; note = g ? g.holds.length + " largest holdings, strongest first." : ""; }
  else if (k === "flags") { q = toRows([...flags]); note = "Stocks you flagged."; }
  else if (k.startsWith("l:")) q = toRows(lists[k.slice(2)] || []);
  else { const t = k === "try" ? tryText : forms[k.slice(2)]; note = t || ""; try { q = await runFormula(t); } catch (e) { q = []; note = e.message; } }
  const min = +$("lq").value;
  Q = min && k !== "groups" ? q.filter(j => (val("dv", j) || 0) >= min) : q.slice();
  $("note").textContent = note; options(); head2(); i = keep ? Math.max(0, Q.indexOf(cur)) : 0; anch = rng = null; pick = "";
  $("list").scrollTop = 0; rows(); show();
}
function head2() { const c = sortOf().replace("-", ""), d = c === "rvol" ? "chg" : key === "groups" ? "rs" : "rvol"; head2.c = [c, d]; $("h1").textContent = COLS[c][0]; $("h2").textContent = COLS[d][0]; }
const RH = () => innerWidth <= 820 ? 46 : 38;
function rows() {                       // only the rows in view exist: a list of 5,000 stays quick
  const h = RH(), el = $("list"), a = Math.max(0, Math.floor(el.scrollTop / h) - 6), b = Math.min(Q.length, a + Math.ceil(el.clientHeight / h) + 14), [c, d] = head2.c;
  $("in").style.height = Q.length * h + "px";
  let s = ""; for (let r = a; r < b; r++) { const j = Q[r]; s += `<button class="r${r === i ? " on" : ""}" style="top:${r * h}px" data-r="${r}" tabindex="-1"><b>${flags.has(J.s[j]) ? "★ " : ""}${esc(J.s[j])}</b><span>${num(c, j)}</span><span>${num(d, j)}</span></button>`; }
  $("in").innerHTML = s || (Q.length ? "" : '<p style="padding:12px;margin:0">No stocks in this list.</p>');
}

/* ---- charts: fetched ahead, kept in memory ---- */
const got = new Map(), KEEP = 160;
function chart(j) {
  const s = J.s[j]; let p = got.get(s); if (p) { got.delete(s); got.set(s, p); return p; }
  p = fetch("charts/s/" + encodeURIComponent(s) + ".json").then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(x => { x.D = bars(x.d); x.W = bars(x.w); return x; });
  p.catch(() => got.delete(s)); got.set(s, p); if (got.size > KEEP) got.delete(got.keys().next().value); return p;
}
const bars = a => a.t.map((t, k) => [t * 86400, a.o[k], a.h[k], a.l[k], a.c[k], a.v[k] || 0]);
function month(w) { const o = []; let k = ""; for (const q of w) { const m = new Date(q[0] * 1000).toISOString().slice(0, 7), z = o.at(-1); if (m === k) { z[2] = Math.max(z[2], q[2]); z[3] = Math.min(z[3], q[3]); z[4] = q[4]; z[5] += q[5]; } else { o.push(q.slice()); k = m; } } return o; }
async function hour4(x) { if (!x.H) { x.H = []; try { let r = await fetch("stock/" + encodeURIComponent(x.s) + ".json"), h = r.ok ? (await r.json()).h4 : null; if (!h || !h.length) { r = await fetch("charts/h4/" + encodeURIComponent(x.s) + ".json"); h = r.ok ? await r.json() : []; } x.H = h.map(q => [Date.parse(q[0].replace(" ", "T") + ":00Z") / 1000, +q[1], +q[2], +q[3], +q[4], +q[5]]); } catch { /* no 4-hour file for this stock */ } } return x.H; }

const ch = L.createChart($("c"), {autoSize: true, layout: {background: {color: "#0B1220"}, textColor: "#C9D6EA", fontSize: 14, attributionLogo: true}, grid: {vertLines: {color: "#121C30"}, horzLines: {color: "#121C30"}}, crosshair: {mode: 0}, rightPriceScale: {borderColor: "#34486A"}, timeScale: {borderColor: "#34486A", rightOffset: 3}, handleScroll: {horzTouchDrag: true, vertTouchDrag: false}});
const k = ch.addSeries(L.CandlestickSeries, {upColor: UP, wickUpColor: UP, downColor: DN, wickDownColor: DN, borderVisible: false, priceLineVisible: false}), v = ch.addSeries(L.HistogramSeries, {priceScaleId: "v", lastValueVisible: false, priceLineVisible: false, priceFormat: {type: "volume"}});
const ln = (color, w, st) => ch.addSeries(L.LineSeries, {color, lineWidth: w, lineStyle: st || 0, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null});
const SM = [[10, "#8FD0FF"], [20, "#F2B84B"], [50, "#59C9A5"], [200, "#C9A6FF"]].map(a => [a[0], ln(a[1], 2)]), VW = ["#FF8FC7", "#FF8FC7", "#FF8FC7", "#FFFFFF"].map(c => ln(c, 2)), AL = [[4, "#F2B84B"], [7, "#FF9C8A"], [10, "#FF5C5C"]].map(a => [a[0], ln(a[1], 2, 1)]), VA = ln("#7F93B3", 1);
VA.applyOptions({priceScaleId: "v"});
ch.priceScale("right").applyOptions({scaleMargins: {top: .05, bottom: .2}}); ch.priceScale("v").applyOptions({scaleMargins: {top: .85, bottom: 0}});
const O = [["sma", "Averages"], ["vwap", "Anchored VWAP"], ["vp", "Volume profile"], ["sr", "Support / resistance"], ["atr", "Stretch lines"], ["fib", "Fib"], ["opt", "Option walls"], ["gl", "Green line"]], ON = new Set(mem.get("on", ["sma", "vwap", "vp", "sr"]));
O.unshift(["st", "Stages"]); if (!mem.get("st1", 0)) { ON.add("st"); mem.set("st1", 1); mem.set("on", [...ON]); }     // new 12/22: on for everyone once
const SC = {1: "#9FB0C8", 2: "#5BA8F5", 3: "#F2B84B", 4: "#F0705A"}, SN = {1: "base", 2: "up", 3: "topping", 4: "down", 5: "base, not clear yet"};
const TF = {H: "4-hour", D: "Daily", W: "Weekly", M: "Monthly"}, SP = {H: [["1M", 42], ["3M", 126], ["All", 1e4]], D: [["3M", 63], ["6M", 126], ["1Y", 252], ["All", 1e4]], W: [["1Y", 52], ["2Y", 104], ["5Y", 260], ["All", 1e4]], M: [["3Y", 36], ["5Y", 60], ["10Y", 120], ["All", 1e4]]}, spn = () => Math.min(sp, SP[tf].length - 1);
function chips() {
  const c = (a, on, t) => `<button class="c" ${a} aria-pressed="${!!on}">${t}</button>`;
  $("chips").innerHTML = (key === "groups" ? c('data-in="1"', 0, "Inside " + esc(J.s[cur])) : "") + Object.keys(TF).map(t => c(`data-t="${t}"`, t === tf, TF[t])).join("") + SP[tf].map((s, n) => c(`data-s="${n}"`, n === spn(), s[0])).join("") + O.map(o => c(`data-o="${o[0]}"`, ON.has(o[0]), o[1])).join("")
    + c('data-a="v"', pick === "v" || anch != null, pick === "v" ? "Tap a candle" : "VWAP from a candle") + c('data-a="p"', pick === "p" || rng, pick === "p" ? (first == null ? "Tap the first candle" : "Tap the last candle") : "Profile dates");
}
$("chips").onclick = e => { const d = e.target.dataset;
  if (d.in) return inside(); if (d.t) { tf = d.t; mem.set("tf", tf); anch = rng = null; } else if (d.s) { sp = +d.s; mem.set("span", sp); } else if (d.o) { ON.has(d.o) ? ON.delete(d.o) : ON.add(d.o); mem.set("on", [...ON]); }
  else if (d.a === "v") { if (anch != null) { anch = null; pick = ""; } else pick = pick === "v" ? "" : "v"; } else if (d.a === "p") { if (rng) { rng = null; pick = ""; } else { pick = pick === "p" ? "" : "p"; first = null; ON.add("vp"); } } else return;
  paint(!!(d.o || d.a)); };
$("sg").onclick = e => { const b = e.target.closest("[data-t]"); if (b) { tf = b.dataset.t; mem.set("tf", tf); anch = rng = null; paint(); } };
const T = q => q[0];
const sma = n => { let s = 0; return B.map((q, j) => { s += q[4]; if (j >= n) s -= B[j - n][4]; return j >= n - 1 ? {time: T(q), value: s / n} : {time: T(q)}; }); };
const av = a => { let p = 0, w = 0; return B.map((q, j) => { if (j < a) return {time: T(q)}; p += (q[2] + q[3] + q[4]) / 3 * q[5]; w += q[5]; return w ? {time: T(q), value: p / w} : {time: T(q)}; }); };
function stretch() {                     // price that sits m normal daily moves above the 50-day (jfsrev's rule)
  const out = AL.map(() => []); let s = 0, a = NaN, tr = 0; const X = D.D;
  X.forEach((q, j) => { s += q[4]; if (j >= 50) s -= X[j - 50][4]; if (j) { const p = X[j - 1][4], t = Math.max(q[2] - q[3], Math.abs(q[2] - p), Math.abs(q[3] - p)); if (j <= 14) { tr += t; if (j === 14) a = tr / 14; } else a += (t - a) / 14; }
    AL.forEach((l, n) => out[n].push(j >= 49 ? {time: T(q), value: (s / 50 + Math.sqrt((s / 50) ** 2 + 4 * l[0] * s / 50 * a)) / 2, ...(q[4] > s / 50 ? {} : {color: "transparent"})} : {time: T(q)})); });
  return out; }
function levels() { const X = B.slice(-260), P = [], r = 5; for (let j = r; j < X.length - r; j++) { const z = X.slice(j - r, j + r + 1); if (X[j][2] === Math.max(...z.map(q => q[2]))) P.push(X[j][2]); if (X[j][3] === Math.min(...z.map(q => q[3]))) P.push(X[j][3]); }
  P.sort((a, b) => a - b); const G = []; P.forEach(p => { const g = G.at(-1); g && p / g[0] - 1 < .02 ? g.push(p) : G.push([p]); }); const c = B.at(-1)[4], M = G.filter(g => g.length > 1).map(g => ({p: g.reduce((a, b) => a + b) / g.length, n: g.length}));
  return [...M.filter(m => m.p > c).slice(0, 2), ...M.filter(m => m.p <= c).slice(-2)]; }
function vis() { const r = ch.timeScale().getVisibleLogicalRange(); return r ? B.slice(Math.max(0, Math.ceil(r.from)), Math.max(1, Math.floor(r.to) + 1)) : B; }
const fp = p => p >= 1 ? p.toFixed(2) : p.toFixed(4);
function draw() {
  const c = $("o"), R = $("w").getBoundingClientRect(), d = devicePixelRatio || 1; if (c.width !== (R.width * d | 0) || c.height !== (R.height * d | 0)) { c.width = R.width * d; c.height = R.height * d; c.style.width = R.width + "px"; c.style.height = R.height + "px"; }
  const g = c.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, R.width, R.height); if (!B.length) return; const V = vis(); if (!V.length) return;
  const W = R.width - ch.priceScale("right").width(), lo = Math.min(...V.map(q => q[3])), hi = Math.max(...V.map(q => q[2])), Y = p => k.priceToCoordinate(p), used = []; g.font = "600 14px system-ui";
  const tags = [], tag = (p, t, col, x) => { const y = Y(p); if (y != null && y > 0 && y < R.height * .84) tags.push([y, t, col, x]); };
  if (ON.has("vp")) { const X = rng ? B.slice(rng[0], rng[1] + 1) : V, l0 = Math.min(...X.map(q => q[3])), h0 = Math.max(...X.map(q => q[2])), N = 48, h = (h0 - l0) / N;
    if (h > 0) { const A = Array(N).fill(0); X.forEach(q => { const a = Math.max(0, Math.floor((q[3] - l0) / h)), b = Math.min(N - 1, Math.floor((q[2] - l0) / h)); for (let j = a; j <= b; j++) A[j] += q[5] / (b - a + 1); });
      const m = Math.max(...A), poc = A.indexOf(m), tot = A.reduce((a, b) => a + b, 0); let a = poc, b = poc, s = m; while (s < tot * .7 && (a > 0 || b < N - 1)) { const u = b < N - 1 ? A[b + 1] : -1, l = a > 0 ? A[a - 1] : -1; s += u >= l ? A[++b] : A[--a]; }
      const mw = Math.min(190, W * .24); if (m > 0) { A.forEach((x, j) => { const y1 = Y(l0 + (j + 1) * h), y0 = Y(l0 + j * h); if (y0 == null || y1 == null) return; g.fillStyle = j === poc ? "#F2B84BCC" : j >= a && j <= b ? "#5BA8F566" : "#7F93B344"; g.fillRect(W - x / m * mw, y1 + .5, x / m * mw, Math.max(1, y0 - y1 - 1)); }); tag(l0 + (poc + .5) * h, "most volume " + fp(l0 + (poc + .5) * h), "#F2B84B", W * .42); }
      if (rng) { g.fillStyle = "#5BA8F51A"; const x0 = ch.timeScale().timeToCoordinate(T(B[rng[0]])), x1 = ch.timeScale().timeToCoordinate(T(B[rng[1]])); if (x0 != null && x1 != null) g.fillRect(x0, 0, x1 - x0, R.height * .84); } } }
  const px = B.at(-1)[4];
  if (ON.has("sr")) SR.forEach(z => tag(z.p, (z.p > px ? "resistance " : "support ") + fp(z.p) + " (" + z.n + " turns)", z.p > px ? "#FF9C8A" : "#8FD0FF", 8));
  if (ON.has("fib")) { const a = V.findIndex(q => q[2] === hi), b = V.findIndex(q => q[3] === lo), up = a > b; [.382, .5, .618].forEach(f => { const p = up ? hi - (hi - lo) * f : lo + (hi - lo) * f; tag(p, "fib " + (f * 100).toFixed(1) + "%  " + fp(p), "#7FE3C0", W * .2); }); }
  if (ON.has("opt")) { const w = D.wall || [], f = D.flip || []; [["call wall", w[0], "#59C9A5"], ["put wall", w[1], "#F2B84B"], ["gamma flip", f[0], "#C9A6FF"]].forEach(z => z[1] != null && tag(z[1], z[0] + " " + fp(z[1]), z[2], W * .62)); }
  if (ON.has("gl") && val("gl", cur) != null) tag(val("gl", cur), "green line " + fp(val("gl", cur)), "#6BE38B", W * .3);
  if (ON.has("st") && D.st && D.st[tf] && (tf === "D") === (B === D.D)) {
    const R0 = D.st[tf], X = t => ch.timeScale().timeToCoordinate(t), n0 = B.length - 1, gap = n0 > 0 ? X(T(B[n0])) - X(T(B[n0 - 1])) : 8; g.save(); g.globalCompositeOperation = "destination-over";
    const at = t => { let a = 0, b = B.length; while (a < b) { const m = (a + b) >> 1; T(B[m]) < t ? a = m + 1 : b = m; } return a; }, LX = n => ch.timeScale().logicalToCoordinate(n), segs = [];
    R0.forEach((z, n) => { const a = LX(at(z[0])), b = n + 1 < R0.length ? LX(at(R0[n + 1][0])) : LX(B.length); if (a == null || b == null || b < 0 || a > W || !SC[z[1]] && z[1] !== 5) return; const x0 = Math.max(0, a - gap / 2), x1 = Math.min(W, b - gap / 2); if (x1 > x0) segs.push([x0, x1, z[1]]); });
    segs.forEach(([x0, x1, s]) => { g.fillStyle = (SC[s] || "#54657F") + "22"; g.fillRect(x0, 0, x1 - x0, R.height * .84); }); g.restore();
    segs.forEach(([x0, x1, s]) => { g.fillStyle = SC[s] || "#54657F"; g.fillRect(x0, 0, Math.max(1, x1 - x0 - 1), 5); if (x1 - x0 > 24) g.fillText(s === 5 ? "?" : s, (x0 + x1) / 2 - 4, 20); });
    const nx = J.nxt[tf] && J.nxt[tf][cur], s = val("st" + tf.toLowerCase(), cur); if (nx) tag(nx, (s === 2 || s === 3 ? "Stage 4 below " : "Stage 2 above ") + fp(nx), s === 2 || s === 3 ? SC[4] : SC[2], W * .5);
  }
  tags.forEach(z => { g.strokeStyle = z[2]; g.lineWidth = 1.5; g.setLineDash([6, 5]); g.beginPath(); g.moveTo(0, z[0]); g.lineTo(W, z[0]); g.stroke(); }); g.setLineDash([]);   // lines first, so no line crosses a label
  tags.sort((a, b) => a[0] - b[0]).forEach(([y, t, col, x0]) => { const w = g.measureText(t).width + 10, x = Math.max(4, Math.min(x0, W - w - 4)); let yy = y - 9; while (used.some(u => Math.abs(u[1] - yy) < 18 && x < u[0] + u[2] && u[0] < x + w)) yy += 1; used.push([x, yy, w]); g.fillStyle = "#0B1220C8"; g.fillRect(x, yy, w, 18); g.fillStyle = col; g.fillText(t, x + 5, yy + 14); });
}
function facts() {
  const g = c => val(c, cur), f = [], a = (t, x, w) => f.push(`<span${w ? ' class="w"' : ""}><i>${t}</i> ${x}</span>`);
  if (g("rvol") != null) a("Volume", num("rvol", cur)); if (g("gap") != null) a("Gap", num("gap", cur));
  if (g("rs") != null) a("Strength", g("rs")); if (g("thrust") != null) a("Thrust", g("thrust"));
  if (g("x50") != null) a("Stretch", g("x50") + (g("x50") >= 10 ? ", very stretched" : g("x50") >= 7 ? ", start selling" : g("x50") >= 4 ? ", no new buys" : ""), g("x50") >= 4);
  if (g("late") > 60) a("Late today,", g("late") + "% of a normal day above the low", 1);
  if (g("dv") != null) a("Trades", "$" + (g("dv") >= 1000 ? (g("dv") / 1000).toFixed(1) + "B" : g("dv") + "M") + " a day");
  if (g("cap") != null) a("Size", "$" + (g("cap") >= 1000 ? (g("cap") / 1000).toFixed(g("cap") >= 1e5 ? 0 : 1) + "B" : g("cap") + "M")); if (g("float") != null) a("Float", (g("float") >= 1000 ? (g("float") / 1000).toFixed(1) + "B" : g("float") + "M"));
  if (g("short") != null) a("Short", g("short") + "%"); if (g("salesg") != null) a("Sales", num("salesg", cur)); if (g("epsg") != null) a("EPS", (g("epsg") > 0 ? "+" : "") + g("epsg") + "%");
  const e = J.earn[cur]; if (e) { const n = Math.round((Date.parse(e) - Date.parse(J.day)) / 864e5); a("Earnings", e.slice(5).replace("-", "/"), n <= 7); }
  if (ON.has("opt") && !D.wall && !D.flip) a("No option walls", ""); $("facts").innerHTML = f.join("");
}
let turn = 0;
async function show() {
  const me = ++turn; if (!Q.length) { cur = null; B = []; k.setData([]); v.setData([]); [...SM, ...AL].forEach(x => x[1].setData([])); [...VW, VA].forEach(x => x.setData([])); $("s").textContent = $("sg").innerHTML = ""; $("p").textContent = $("nm").textContent = $("facts").innerHTML = ""; $("n").textContent = "0 stocks"; draw(); return; }
  const j = Q[i]; let x; const wait = setTimeout(() => me === turn && say("Loading " + J.s[j]), 250);
  try { x = await chart(j); if (tf === "H") await hour4(x); } catch { if (me === turn) say("No chart stored for " + J.s[j]); return; } finally { clearTimeout(wait); }
  if (me !== turn) return; say(""); cur = j; D = x; paint(); for (let n = 1; n <= 20; n++) if (Q[i + n] != null) chart(Q[i + n]); for (let n = 1; n <= 3; n++) if (Q[i - n] != null) chart(Q[i - n]);
}
function paint(keep) {
  if (!D || cur == null) return; if (tf === "H" && !D.H) { hour4(D).then(() => paint()); return; }
  const r = keep ? ch.timeScale().getVisibleLogicalRange() : null; B = tf === "H" ? D.H : tf === "W" ? D.W : tf === "M" ? (D.M = D.M || month(D.W)) : D.D; say(tf === "H" && !B.length ? "No 4-hour bars stored for " + D.s + ", daily shown" : ""); if (!B.length) B = D.D;
  const pf = {type: "price", precision: B.at(-1)[4] < 1 ? 4 : 2, minMove: B.at(-1)[4] < 1 ? .0001 : .01}; k.applyOptions({priceFormat: pf});
  k.setData(B.map(q => ({time: T(q), open: q[1], high: q[2], low: q[3], close: q[4]}))); v.setData(B.map(q => ({time: T(q), value: q[5], color: q[4] >= q[1] ? "#2B4F7A" : "#74382F"})));
  let vs = 0; const vn = tf === "W" ? 10 : 50; VA.setData(B.map((q, j) => { vs += q[5]; if (j >= vn) vs -= B[j - vn][5]; return j >= vn - 1 ? {time: T(q), value: vs / vn} : {time: T(q)}; }));
  SM.forEach(m => m[1].setData(ON.has("sma") && B.length >= m[0] ? sma(m[0]) : [])); const S = ON.has("atr") && tf === "D" ? stretch() : null; AL.forEach((l, n) => l[1].setData(S ? S[n] : []));
  const n = Math.min(B.length, {W: 52, M: 24, H: 400}[tf] || 252), o = B.length - n, X = B.slice(o), hh = Math.max(...X.map(q => q[2])), ll = Math.min(...X.map(q => q[3])), jan = Date.parse(J.day.slice(0, 4) + "-01-01") / 1000, A = [B.findIndex(q => q[0] >= jan), o + X.findIndex(q => q[2] === hh), o + X.findIndex(q => q[3] === ll)];
  VW.forEach((z, j) => { const a = j < 3 ? A[j] : anch; z.setData((j === 3 || ON.has("vwap")) && a != null && a >= 0 && a < B.length - 1 ? av(a) : []); }); SR = levels();
  const per = SP[tf][spn()][1] * (innerWidth < 821 && SP[tf][spn()][1] < 1e4 ? .6 : 1); ch.priceScale("right").applyOptions({autoScale: true}); ch.timeScale().setVisibleLogicalRange(r || {from: Math.max(-1, B.length - per), to: B.length + 3});
  $("s").textContent = D.s; $("p").textContent = fp(val("px", cur)) + "  " + num("chg", cur); $("p").style.color = (val("chg", cur) || 0) >= 0 ? UP : DN; $("nm").textContent = [J.name[cur], J.ind[cur]].filter(Boolean).join(" · "); $("sg").innerHTML = ["W", "D", "H"].filter(z => J.lab && J.lab[z]).map(z => { const l = J.lab[z][cur], s = +l[0]; return `<button data-t="${z}" title="${l ? "Stage " + l + ", " + (SN[l === "1/3" ? 5 : s] || "") : "not enough history"}" style="--k:${l === "1/3" || !l ? "#54657F" : SC[s]}">${z === "H" ? "4H" : z} <b>${l === "1/3" ? "?" : l || "–"}</b></button>`; }).join("");
  $("n").textContent = (i + 1) + " of " + Q.length + " · close " + J.day.slice(5).replace("-", "/");
  $("f").setAttribute("aria-pressed", flags.has(D.s)); $("f").textContent = flags.has(D.s) ? "Flagged" : "Flag"; facts(); chips(); rows(); requestAnimationFrame(() => requestAnimationFrame(draw));
}
const go = d => { if (!Q.length) return; i = (i + d + Q.length) % Q.length; anch = rng = null; pick = ""; const h = RH(), el = $("list"), y = i * h; if (y < el.scrollTop || y > el.scrollTop + el.clientHeight - h * 3) el.scrollTop = Math.max(0, y - el.clientHeight / 2); show(); };
const flag = () => { if (cur == null) return; const s = J.s[cur]; flags.has(s) ? flags.delete(s) : flags.add(s); mem.set("flags", [...flags]); options(); paint(true); };
const inside = () => { if (key === "groups" && cur != null) open("g:" + J.s[cur]); };
function jump(s) { s = s.trim().toUpperCase(); const j = AT.get(s); if (j == null) { say(s + " is not in the list of stocks"); return; } const r = Q.indexOf(j); if (r >= 0) { i = r; go(0); } else { Q.splice(i, 0, j); go(0); } }

/* ---- formula box ---- */
const COLOF = {STAGEW: "stw", STAGED: "std", STAGEH: "sth", AGEW: "agw", AGED: "agd", AGEH: "agh", CAP: "cap", FLOAT: "float", SHORT: "short", SALESG: "salesg", EPSG: "epsg", GL: "gl", ATH: "ath", RWB: "rwb", RS: "rs", THRUST: "thrust", X50: "x50"};
let tryText = "", pack = null; const done = new Map();
async function loadPack() { if (!pack) pack = (async () => { const r = await fetch("charts/pack.bin.gz"); if (!r.ok) throw new Error("The price file is missing."); const b = await new Response(r.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer(); return new Float32Array(b); })().catch(e => { pack = null; throw e; }); return pack; }
async function runFormula(t) {
  const K = Object.keys(J.fields), c = ChartsFormula.compile(t, K); if (done.has(t)) return done.get(t); say("Scanning " + J.stocks.toLocaleString() + " stocks"); const P = await loadPack(), out = [];
  for (let j = 0; j < J.stocks; j++) { if (c.hit(ChartsFormula.stockOf(P, J.s.length, J.days, j), n => J.t[COLOF[n]][j] ?? NaN)) out.push(j); if (j % 400 === 399) await new Promise(r => setTimeout(r)); }
  out.sort((a, b) => (val("chg", b) ?? -1e9) - (val("chg", a) ?? -1e9)); done.set(t, out); say(""); return out;
}
$("fr").onclick = () => { try { ChartsFormula.compile($("ft").value, Object.keys(J.fields)); tryText = $("ft").value.trim(); $("fe").textContent = ""; $("df").close(); open("try"); } catch (e) { $("fe").textContent = e.message; } };
$("fs").onclick = () => { try { ChartsFormula.compile($("ft").value, Object.keys(J.fields)); const n = $("fn").value.trim(); if (!n) throw new Error("Give it a name first."); forms[n] = $("ft").value.trim(); mem.set("forms", forms); $("df").close(); open("f:" + n); } catch (e) { $("fe").textContent = e.message; } };
$("fd").onclick = () => { const n = $("fn").value.trim(); if (forms[n]) { delete forms[n]; mem.set("forms", forms); $("df").close(); open("my4"); } else $("fe").textContent = "No saved scan with that name."; };
$("bf").onclick = () => { const z = J.scans.find(z => z.id === key); $("ft").value = z ? z.f : key.startsWith("f:") ? forms[key.slice(2)] : tryText; $("fn").value = key.startsWith("f:") ? key.slice(2) : ""; $("fe").textContent = ""; $("ff").innerHTML = "Also: " + Object.entries(J.fields).map(([a, b]) => `<code>${a}</code> ${esc(b)}`).join(", ") + "."; $("df").showModal(); };

/* ---- lists box ---- */
const tick = t => [...new Set(t.toUpperCase().split(/[\s,;]+/).map(x => x.replace(/^.*:/, "").replace(".", "-")).filter(Boolean))];
$("bl").onclick = () => { $("lt").value = key.startsWith("l:") ? lists[key.slice(2)].join(", ") : ""; $("ln").value = key.startsWith("l:") ? key.slice(2) : ""; $("lm").textContent = ""; $("dl").showModal(); };
$("lsv").onclick = () => { const n = $("ln").value.trim(), t = tick($("lt").value), no = t.filter(s => !AT.has(s)); if (!n || !t.length) { $("lm").textContent = "Add tickers and a name."; return; } lists[n] = t.filter(s => AT.has(s)); mem.set("lists", lists); if (no.length) { $("lm").textContent = "Saved. Not found: " + no.join(", "); open("l:" + n); } else { $("dl").close(); open("l:" + n); } };
$("lfl").onclick = () => { $("dl").close(); open("flags"); };
$("lcp").onclick = async () => { const t = $("lt").value.trim() || [...flags].join(", "); try { await navigator.clipboard.writeText(t); $("lm").textContent = "Copied."; } catch { $("lt").value = t; $("lt").select(); $("lm").textContent = "Selected. Press Ctrl+C to copy."; } };
$("ldl").onclick = () => { const n = $("ln").value.trim(); if (!lists[n]) { $("lm").textContent = "No list with that name."; return; } delete lists[n]; mem.set("lists", lists); $("dl").close(); open("my4"); };
$("lcl").onclick = () => { flags.clear(); mem.set("flags", []); options(); paint(true); $("lm").textContent = "Flags cleared."; };
$("bh").onclick = () => $("dh").showModal(); document.querySelectorAll("[data-x]").forEach(b => b.onclick = () => b.closest("dialog").close());

/* ---- input ---- */
$("g").onclick = () => go(1); $("b").onclick = () => go(-1); $("f").onclick = flag; $("ls").onclick = () => { $("ls").textContent = document.body.classList.toggle("L") ? "Chart" : "List"; $("list").scrollTop = Math.max(0, i * RH() - 200); rows(); };
$("q").onchange = e => { open(e.target.value); e.target.blur(); }; $("lq").onchange = e => { mem.set("lq", e.target.value); open(key, true); e.target.blur(); };
$("list").onscroll = () => requestAnimationFrame(rows); $("list").onclick = e => { const b = e.target.closest("[data-r]"); if (b) { i = +b.dataset.r; document.body.classList.remove("L"); $("ls").textContent = "List"; go(0); } };
$("go").onkeydown = e => { if (e.key === "Enter") { document.body.classList.remove("L"); $("ls").textContent = "List"; jump(e.target.value); e.target.value = ""; e.target.blur(); } };
ch.subscribeClick(p => { if (!pick || p.logical == null) return; const j = Math.max(0, Math.min(B.length - 1, Math.round(p.logical))); if (pick === "v") { anch = j; pick = ""; } else if (first == null) first = j; else { rng = [Math.min(first, j), Math.max(first, j)]; first = null; pick = ""; } paint(true); });
ch.timeScale().subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(draw)); addEventListener("resize", () => setTimeout(() => { rows(); draw(); }, 60)); $("c").addEventListener("pointermove", e => { if (e.buttons) requestAnimationFrame(draw); }); $("c").addEventListener("wheel", () => requestAnimationFrame(draw), {passive: true});
addEventListener("keydown", e => { if (document.querySelector("dialog[open]") || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return; const kk = e.key;
  if (kk === " " || kk === "ArrowDown") go(1); else if (kk === "ArrowUp") go(-1); else if (kk === "f" || kk === "F") flag(); else if (kk === "Enter" && key === "groups") inside(); else if ("1234".includes(kk)) { tf = "HDWM"[+kk - 1]; mem.set("tf", tf); anch = rng = null; paint(); } else if (/^[a-z]$/i.test(kk)) { $("go").value = ""; $("go").focus(); return; } else return; e.preventDefault(); });

(async () => { try { const r = await fetch("charts/index.json"); if (!r.ok) throw 0; J = await r.json(); } catch { say("The evening build has not run yet."); return; }
  J.s.forEach((s, j) => AT.set(s, j)); const u = new URLSearchParams(location.search), ks = J.scans.map(z => z.id); $("lq").value = mem.get("lq", "0");
  let k0 = u.get("scan") || mem.get("key", "my4"); if (!ks.includes(k0) && !["groups", "flags"].includes(k0) && !(k0.startsWith("l:") && lists[k0.slice(2)]) && !(k0.startsWith("f:") && forms[k0.slice(2)]) && !k0.startsWith("g:")) k0 = "my4"; await open(k0); if (u.get("s")) jump(u.get("s")); })();
