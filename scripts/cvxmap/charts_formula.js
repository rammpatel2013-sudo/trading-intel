/* charts_formula.js - 2026-12-22. The formula engine of the charts page, in the browser. Same grammar and same results
   as trading_intel/scans/formula.py (tests/scans/test_parity.py runs every scan through both). */
(function (root) {
"use strict";
const TOK = /\s*(?:(\d+\.?\d*|\.\d+)|([A-Za-z][A-Za-z_]*\d*(?:\.\d+)*)|(>=|<=|<>|[-+*\/()<>=,]))/y;
const BAR = /^([COHLV])(\d*)$/, ROLL = /^(AVG|XAVG|MAX|MIN)([COHLV])(\d+)(?:\.(\d+))?$/, IND = /^(ATR|RSI|ADR)(\d+)(?:\.(\d+))?$/,
  STOC = /^STOC(\d+)\.(\d+)(?:\.(\d+))?$/, MAXN = 260;
const FUNCS = {AVG: 2, SUM: 2, MAX: 2, MIN: 2, COUNTTRUE: 2, REF: 2, XUP: 2, XDOWN: 2, ABS: 1, SQR: 1, LOG: 1, IIF: 3};
const WIN = new Set(["AVG", "SUM", "MAX", "MIN", "COUNTTRUE", "REF"]), CMP = new Set([">", ">=", "<", "<=", "=", "<>"]);
const bad = m => { throw new Error(m); };

function tokens(text) {
  const out = []; text = text.trimEnd(); TOK.lastIndex = 0;
  while (TOK.lastIndex < text.length) {
    const at = TOK.lastIndex, m = TOK.exec(text);
    if (!m) bad("can't read '" + text.slice(at).trim().slice(0, 12) + "'");
    out.push(m[1] !== undefined ? ["num", +m[1]] : m[2] !== undefined ? ["name", m[2].toUpperCase()] : ["op", m[3]]);
  }
  return out;
}
function parse(text) {
  const t = tokens(text); let i = 0;
  const peek = () => t[i] || ["end", null];
  const take = (k, v) => { const p = peek(); if (p[0] === k && (v === undefined || p[1] === v)) { i++; return true; } return false; };
  const or = () => { let e = and(); while (take("name", "OR")) e = ["OR", e, and()]; return e; };
  const and = () => { let e = not(); while (take("name", "AND")) e = ["AND", e, not()]; return e; };
  const not = () => take("name", "NOT") ? ["NOT", not()] : cmp();
  const cmp = () => { let e = sum(); const [k, v] = peek(); if (k === "op" && CMP.has(v)) { i++; e = [v, e, sum()]; } return e; };
  const sum = () => { let e = prod(); for (;;) { const [k, v] = peek(); if (k !== "op" || (v !== "+" && v !== "-")) return e; i++; e = [v, e, prod()]; } };
  const prod = () => { let e = unary(); for (;;) { const [k, v] = peek(); if (k !== "op" || (v !== "*" && v !== "/")) return e; i++; e = [v, e, unary()]; } };
  const close = () => { if (!take("op", ")")) bad("missing ')'"); };
  const unary = () => {
    if (take("op", "-")) return ["-", ["num", 0], unary()];
    if (take("op", "(")) { const e = or(); close(); return e; }
    const [k, v] = peek();
    if (k === "num") { i++; return ["num", v]; }
    if (k !== "name" || v === "AND" || v === "OR" || v === "NOT") bad(k === "end" ? "the formula stops too early" : "unexpected '" + v + "'");
    i++;
    if (v in FUNCS && take("op", "(")) {
      const a = [or()]; while (take("op", ",")) a.push(or()); close();
      if (a.length !== FUNCS[v]) bad(v + " needs " + FUNCS[v] + " value(s)");
      if (WIN.has(v) && (a[1][0] !== "num" || a[1][1] < 0 || a[1][1] > MAXN || a[1][1] % 1)) bad(v + ": the number of days must be a whole number up to " + MAXN);
      return ["fn", v, ...a];
    }
    return ["name", v];
  };
  if (!t.length) bad("the formula is empty");
  const e = or();
  if (peek()[0] !== "end") bad("unexpected '" + peek()[1] + "'");
  return e;
}
const isSeries = n => BAR.test(n) || ROLL.test(n) || IND.test(n) || STOC.test(n);
function names(n, out) { out = out || new Set(); if (n[0] === "name") out.add(n[1]); else for (let k = 1; k < n.length; k++) if (Array.isArray(n[k])) names(n[k], out); return out; }

// one stock's series: Float64Array oldest first, NaN where there is no bar
const nan = n => new Float64Array(n).fill(NaN), fin = Number.isFinite, yes = x => fin(x) && x !== 0;
function shift(a, n) { if (!n) return a; const o = nan(a.length); if (n < a.length) o.set(a.subarray(0, a.length - n), n); return o; }
function roll(a, n, how) {
  const N = a.length, o = nan(N); if (n < 1 || n > N) return o;
  if (how === "sum" || how === "avg") {
    const s = new Float64Array(N + 1), b = new Int32Array(N + 1);
    for (let i = 0; i < N; i++) { const g = fin(a[i]); s[i + 1] = s[i] + (g ? a[i] : 0); b[i + 1] = b[i] + (g ? 0 : 1); }
    for (let i = n - 1; i < N; i++) if (b[i + 1] === b[i + 1 - n]) o[i] = (s[i + 1] - s[i + 1 - n]) / (how === "avg" ? n : 1);
    return o;
  }
  const q = new Int32Array(N); let h = 0, t = 0, gap = -1; const up = how === "max";
  for (let i = 0; i < N; i++) {
    if (!fin(a[i])) { gap = i; h = t = 0; continue; }
    while (t > h && (up ? a[q[t - 1]] <= a[i] : a[q[t - 1]] >= a[i])) t--;
    q[t++] = i; while (q[h] <= i - n) h++;
    if (i - n >= gap && i >= n - 1) o[i] = a[q[h]];
  }
  return o;
}
function smooth(a, al, seed) {
  const o = nan(a.length); let c = 0, run = 0, v = NaN;
  for (let i = 0; i < a.length; i++) { const x = a[i]; if (!fin(x)) continue; c++; if (c <= seed) run += x; if (c === seed) v = run / seed; else if (c > seed) v += al * (x - v); if (c >= seed) o[i] = v; }
  return o;
}
const map = (a, f) => { const o = new Float64Array(a.length); for (let i = 0; i < a.length; i++) o[i] = f(i); return o; };
class Stock {
  constructor(o, h, l, c, v) { this.a = {O: o, H: h, L: l, C: c, V: v}; this.n = c.length; this.m = new Map(); }
  get(k) { let x = this.m.get(k); if (!x) this.m.set(k, x = this.make(k)); return x; }
  make(k) {
    let m, {C, H, L} = this.a;
    if ((m = BAR.exec(k))) return shift(this.a[m[1]], +(m[2] || 0));
    if ((m = ROLL.exec(k))) {
      if (+(m[4] || 0)) return shift(this.get(m[1] + m[2] + m[3]), +m[4]);
      return m[1] === "XAVG" ? smooth(this.a[m[2]], 2 / (+m[3] + 1), 1) : roll(this.a[m[2]], +m[3], m[1].toLowerCase());
    }
    if ((m = IND.exec(k))) {
      const n = +m[2]; if (+(m[3] || 0)) return shift(this.get(m[1] + n), +m[3]);
      if (m[1] === "ADR") { const r = roll(map(C, i => L[i] ? H[i] / L[i] : NaN), n, "avg"); return map(r, i => (r[i] - 1) * 100); }
      const p = shift(C, 1);
      if (m[1] === "ATR") return smooth(map(C, i => Math.max(H[i] - L[i], Math.abs(H[i] - p[i]), Math.abs(L[i] - p[i]))), 1 / n, n);
      const u = smooth(map(C, i => Math.max(C[i] - p[i], 0)), 1 / n, n), d = smooth(map(C, i => Math.max(p[i] - C[i], 0)), 1 / n, n);
      return map(u, i => fin(u[i]) ? (u[i] + d[i] > 0 ? 100 * u[i] / (u[i] + d[i]) : 50) : NaN);
    }
    if ((m = STOC.exec(k))) {
      if (+(m[3] || 0)) return roll(this.get("STOC" + m[1] + "." + m[2]), +m[3], "avg");
      const hi = this.get("MAXH" + +m[1]), lo = this.get("MINL" + +m[1]);
      const raw = map(C, i => hi[i] > lo[i] ? 100 * (C[i] - lo[i]) / (hi[i] - lo[i]) : fin(hi[i]) ? 50 : NaN);
      return +m[2] === 1 ? raw : roll(raw, +m[2], "avg");
    }
    bad("unknown name '" + k + "'");
  }
}
function ev(n, s, f) {           // -> Float64Array, or a number when it is the same on every day
  const op = n[0];
  if (op === "num") return n[1];
  if (op === "name") return isSeries(n[1]) ? s.get(n[1]) : f(n[1]);
  const full = x => typeof x === "number" ? new Float64Array(s.n).fill(x) : x;
  if (op === "NOT") { const x = full(ev(n[1], s, f)); return map(x, i => yes(x[i]) ? 0 : 1); }
  if (op === "fn") {
    const k = n[1], x = full(ev(n[2], s, f));
    if (k === "ABS") return map(x, i => Math.abs(x[i]));
    if (k === "SQR") return map(x, i => x[i] >= 0 ? Math.sqrt(x[i]) : NaN);
    if (k === "LOG") return map(x, i => x[i] > 0 ? Math.log(x[i]) : NaN);
    if (k === "IIF") { const a = full(ev(n[3], s, f)), b = full(ev(n[4], s, f)); return map(x, i => yes(x[i]) ? a[i] : b[i]); }
    if (WIN.has(k)) { const w = n[3][1]; return k === "REF" ? shift(x, w) : k === "COUNTTRUE" ? roll(map(x, i => yes(x[i]) ? 1 : 0), w, "sum") : roll(x, w, k.toLowerCase()); }
    const y = full(ev(n[3], s, f)), px = shift(x, 1), py = shift(y, 1);
    return map(x, k === "XUP" ? i => x[i] > y[i] && px[i] <= py[i] ? 1 : 0 : i => x[i] < y[i] && px[i] >= py[i] ? 1 : 0);
  }
  const x = full(ev(n[1], s, f)), y = full(ev(n[2], s, f));
  switch (op) {
    case "AND": return map(x, i => yes(x[i]) && yes(y[i]) ? 1 : 0);
    case "OR": return map(x, i => yes(x[i]) || yes(y[i]) ? 1 : 0);
    case "+": return map(x, i => x[i] + y[i]); case "-": return map(x, i => x[i] - y[i]);
    case "*": return map(x, i => x[i] * y[i]); case "/": return map(x, i => y[i] !== 0 ? x[i] / y[i] : NaN);
    case ">": return map(x, i => x[i] > y[i] ? 1 : 0); case ">=": return map(x, i => x[i] >= y[i] ? 1 : 0);
    case "<": return map(x, i => x[i] < y[i] ? 1 : 0); case "<=": return map(x, i => x[i] <= y[i] ? 1 : 0);
    case "=": return map(x, i => x[i] === y[i] ? 1 : 0);
    default: return map(x, i => fin(x[i]) && fin(y[i]) && x[i] !== y[i] ? 1 : 0);
  }
}
/* compile(text, known field names) -> {ast, names, hit(stock, name => number)}; throws an Error with plain words */
function compile(text, known) {
  const ast = parse(text), ns = names(ast), ok = new Set(known || []);
  for (const n of ns) {
    if (!isSeries(n)) { if (!ok.has(n)) bad("unknown name '" + n + "'"); continue; }
    const m = ROLL.exec(n) || IND.exec(n) || STOC.exec(n);
    if (m) m.slice(1).forEach(x => { if (x && /^\d+$/.test(x) && (+x < 1 || +x > MAXN)) bad("'" + n + "': days must be 1 to " + MAXN); });
  }
  return {ast, names: ns, hit(s, f) { const x = ev(ast, s, f), v = typeof x === "number" ? x : x[s.n - 1]; return yes(v); }};
}
/* pack: Float32Array [field O H L C V][stock][day] -> Stock j; prices back to the 4 (2 from $1,000) decimals sent */
function stockOf(pack, stocks, days, j) {
  const g = f => { const o = new Float64Array(days), at = (f * stocks + j) * days; for (let i = 0; i < days; i++) { const x = pack[at + i]; o[i] = f === 4 ? x : Math.abs(x) >= 1000 ? Math.round(x * 100) / 100 : Math.round(x * 1e4) / 1e4; } return o; };
  return new Stock(g(0), g(1), g(2), g(3), g(4));
}
const api = {compile, stockOf, Stock, roll, smooth, shift};
if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ChartsFormula = api;
})(typeof self !== "undefined" ? self : this);
