"""Study behind RULES in trading_intel/strategies/week_calls.py (2026-12-20). Read-only.

    python scripts/research/study_week_calls.py h.json
h.json = [[date, high, low, close, vix, vix9d, vix3m, gex], ...] for SPX from equity_bars + vix_data + squeezemetrics_daily.
"""
import json, math, sys
from datetime import date
import numpy as np
from trading_intel.strategies import week_calls as w
H = json.load(open(sys.argv[1])); n = len(H)
D = [date.fromisoformat(r[0]) for r in H]; hi = [r[1] for r in H]; lo = [r[2] for r in H]; c = [r[3] for r in H]; gx = [r[7] for r in H]
def starts(kind):
    if kind == "week": return [i for i in range(n-1) if D[i].isocalendar()[:2] != D[i+1].isocalendar()[:2]]
    return [i for i in range(n-1) if D[i].month != D[i+1].month]
def run(kind, vi, ra, rb, pu, pb):
    S = starts(kind); R = []
    for i, e in zip(S, S[1:]):
        if D[i] < date(2011,5,2) or not H[i][vi]: continue
        st = w.state(c[:i+1], gx[:i+1], kind); vol = H[i][vi]*(ra if st["above200"] else rb)/100
        sg = c[i]*vol*math.sqrt((e-i)/252); k0 = max(0, i-30)
        ln = w.lines(hi[k0:i+1], lo[k0:i+1], c[i], sg, kind); br = None
        for k in range(i+1, e+1):
            s = 1 if c[k] > ln["up"]["line"] else -1 if c[k] < ln["down"]["line"] else 0
            if not s: continue
            side = "up" if s > 0 else "down"; t = ln[side]["target"]; m = min(k+w.AFTER[kind], n-1)
            hit = s*(c[k]-t) >= 0 or any(s*((hi if s > 0 else lo)[j]-t) >= 0 for j in range(k+1, m+1))
            r_k = ra if st["above200"] else rb
            dk = c[k]*(H[k][vi] or H[i][vi])*r_k/100/math.sqrt(252)*w.SKEW[side]
            br = (side, hit, float(w.touch_chance(s*(t-c[k]), dk, w.AFTER[kind]))); break
        R.append((D[i].year, st, c[e] > c[i], abs(c[e]-c[i]) > .79788*sg, br))
    print("==", kind, len(R), "ratios", ra, rb)
    for k in ("all","above200","below200","gamma_low","gamma_high"):
        z = [r for r in R if k == "all" or r[1][k]]
        for q, p, f in (("up",pu,lambda r:r[2]),("bigger",pb,lambda r:r[3])):
            x = np.array([f(r) for r in z], float); h = [np.mean([f(r) for r in z if (r[0]<2019)==b]) for b in (True,False)]
            print(f"{k:10} {q:7} n{len(x):4} real {x.mean():.2f} market {p:.2f} t {(x.mean()-p)/math.sqrt(p*(1-p)/len(x)):+.1f} halves {h[0]:.2f} {h[1]:.2f}")
        for sd in ("up","down"):
            y = [(r[0],)+r[4][1:] for r in z if r[4] and r[4][0]==sd]
            if len(y) < 20: continue
            d = np.array([a[1]-a[2] for a in y]); h = [np.mean([a[1]-a[2] for a in y if (a[0]<2019)==b]) for b in (True,False)]
            print(f"{k:10} br {sd:4} n{len(y):4} real {np.mean([a[1] for a in y]):.2f} chance {np.mean([a[2] for a in y]):.2f} t {d.mean()/(d.std()/math.sqrt(len(d))):+.1f} halves {h[0]:+.2f} {h[1]:+.2f} shrunk {d.mean()*len(d)/(len(d)+100):+.3f}")
for ra, rb in ((.82,.92),(.86,.86),(.78,.92)): run("week",5,ra,rb,.58,.41)
for ra, rb in ((.82,.87),(.85,.85)): run("month",4,ra,rb,.62,.40)
