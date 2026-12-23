"""The page's engine (charts_formula.js) and the nightly engine (scans/formula.py) must pick the same stocks."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from trading_intel.scans.formula import Bars, compile_formula
from trading_intel.scans.registry import FIELDS, SCANS

JS = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "charts_formula.js"
EXTRA = ["XUP(C,AVGC10)", "XDOWN(XAVGC8,XAVGC21)", "RSI14<30 OR RSI14.2>70", "STOC10.4.4>50", "NOT(C>O) AND ATR14/C>.02",
         "SUM(V,5)>AVGV50*5", "IIF(C>O,C-O,O-C)>.5*ATR14", "REF(MAX(H,20),1)<C", "ABS(C-C1)/C1*100>2", "AVG(C*V,20)>2000000",
         "SQR(C)>7 AND LOG(V)>12", "COUNTTRUE(C>C1,5)>=4", "-C<-50", "C<>O", "X50>4", "MIN(L,10)>MINL20", "MAXV60.1<V"]


def _random_market(n: int = 160, t: int = 280) -> tuple[Bars, dict]:
    g = np.random.default_rng(7)
    c = np.round(g.uniform(3, 1800, n) * np.exp(np.cumsum(g.normal(0.002, 0.035, (t, n)), axis=0)), 4)
    o = np.round(c * np.exp(g.normal(0, 0.012, (t, n))), 4)
    h = np.round(np.maximum(o, c) * (1 + np.abs(g.normal(0, 0.01, (t, n)))), 4)
    lo = np.round(np.minimum(o, c) * (1 - np.abs(g.normal(0, 0.01, (t, n)))), 4)
    v = np.round(g.lognormal(13.5, 0.8, (t, n)))
    for a in (o, h, lo, c):
        a[a >= 1000] = np.round(a[a >= 1000], 2)
    for j in range(0, n, 7):                         # young stocks
        for a in (o, h, lo, c, v):
            a[: 280 - 4 * j - 3, j] = np.nan
    for a in (o, h, lo, c, v):                       # one missing session
        a[250, 5] = np.nan
    f = {k: g.uniform(0, 200, n) for k in FIELDS}
    f["RWB"], f["GL"] = (g.random(n) > 0.4).astype(float), c[-2] * g.uniform(0.98, 1.03, n)
    f["ATH"] = np.nanmax(h, axis=0) * np.where(g.random(n) > 0.5, 1, 1.2)
    f["FLOAT"][::9] = np.nan
    for z in "WDH":
        f["STAGE" + z] = np.where(g.random(n) > 0.6, g.integers(0, 5, n), 2).astype(float)
        f["AGE" + z] = g.integers(1, 5, n).astype(float)
    return Bars(o, h, lo, c, v), f


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_every_scan_is_the_same_in_the_browser(tmp_path: Path) -> None:
    b, f = _random_market()
    t, n = b.shape
    forms = [s.formula for s in SCANS] + EXTRA
    want = [np.flatnonzero(compile_formula(x).run(b, f)).tolist() for x in forms]
    np.stack([b.a[k].T for k in "OHLCV"]).astype("<f4").tofile(tmp_path / "pack")
    (tmp_path / "in.json").write_text(json.dumps({
        "n": n, "t": t, "forms": forms, "f": {k: [None if x != x else x for x in v.tolist()] for k, v in f.items()}}))
    (tmp_path / "run.js").write_text(f"""
const E=require({json.dumps(str(JS))}),fs=require("fs"),J=JSON.parse(fs.readFileSync(process.argv[2]+"/in.json"));
const b=fs.readFileSync(process.argv[2]+"/pack"),P=new Float32Array(b.buffer.slice(b.byteOffset,b.byteOffset+b.length));
const S=[...Array(J.n).keys()].map(j=>E.stockOf(P,J.n,J.t,j)),K=Object.keys(J.f);
console.log(JSON.stringify(J.forms.map(x=>{{const c=E.compile(x,K);return S.flatMap((s,j)=>c.hit(s,k=>J.f[k][j]??NaN)?[j]:[])}})))""")
    res = subprocess.run(["node", str(tmp_path / "run.js"), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-600:]
    got = json.loads(res.stdout)
    diff = {x: (w, g) for x, w, g in zip(forms, want, got, strict=True) if w != g}
    assert not diff, diff
    assert sum(1 for w in want if w) >= 0.7 * len(forms), [x for x, w in zip(forms, want, strict=True) if not w]
