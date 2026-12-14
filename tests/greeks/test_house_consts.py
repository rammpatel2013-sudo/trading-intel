"""D19 house constants (2026-12-13): one place for charm / vanna units, the last smooth column and the var clock.

Mithil 12/13 15:12 "make sure we create a standard definition so once we change our mind we can change at one place
only". defs.py owns the numbers; scripts/cvxmap/house_consts.js is generated from it; no other file may write them.
The main cockpit page (and the test page built from it) keep the main MAP's own copy until a MAP switch is approved.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cvxmap"))

from trading_intel.greeks import defs as D  # noqa: E402

VAR_LITERAL = re.compile(r"exp\(\s*-\s*x\s*/\s*30\s*\)")
def _tracked(patterns):
    """Files git tracks (untracked scratch folders, e.g. scripts/cvxmap/test_gexchg/ copies of the page, are never
    code); falls back to a plain scan when git is not there."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "--", *patterns], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
        return [ROOT / p for p in out if (ROOT / p).is_file()]   # a file the build removes is still listed until committed
    except Exception:
        files = []
        for pat in patterns:
            files += list(ROOT.glob(pat.replace("*", "**/*", 1) if pat.count("/") else pat))
        return files


ALLOWED = {"trading_intel/greeks/defs.py", "scripts/cvxmap/cvx_cockpit.html",
           "scripts/cvxmap/test_cockpit/build/make_test_page.py"}   # the builder holds the main page's text to replace


def test_js_file_is_current():
    import gen_house_consts as G
    have = (ROOT / "scripts" / "cvxmap" / "house_consts.js").read_text(encoding="utf-8")
    assert have == G.render(), "house_consts.js is stale: run python scripts/cvxmap/gen_house_consts.py"


def test_no_other_var_clock_copy():
    bad = []
    for p in _tracked(["trading_intel/*.py", "scripts/*.py", "scripts/*.js", "scripts/*.html"]):
        rel = p.relative_to(ROOT).as_posix()
        if rel in ALLOWED or "__pycache__" in rel or "/data/" in rel or "/research/" in rel:
            continue
        if VAR_LITERAL.search(p.read_text(encoding="utf-8", errors="ignore")):
            bad.append(rel)
    assert not bad, f"own copy of the var clock curve (use defs.var_clock_weight / houseVarW): {bad}"


def test_values_match_the_main_map():
    # the main page's VCW at 09:30, 12:30 and 15:59 (cvx_cockpit.html, Phase 3)
    assert abs(D.var_clock_weight(570) - 2.50017) < 1e-4
    assert abs(D.var_clock_weight(750) - 1.01312) < 1e-4
    assert abs(D.var_clock_weight(959) - 1.97803) < 1e-4
    assert D.var_clock_weight(500) == 1.0
    assert D.VAR_CLOCK_ON == {"test": True, "main": True}   # 2026-12-14 clean-up: var clock on in the main cockpit too


def test_charm_units():
    assert abs(float(D.charm_per_unit(525_600.0)) - 5.0) < 1e-12
    assert abs(float(D.charm_per_unit(365.0, "daily")) - 1.0) < 1e-12
    assert D.LAST_SMOOTH_COLUMN[0].hour == 15 and D.LAST_SMOOTH_COLUMN[0].minute == 45
