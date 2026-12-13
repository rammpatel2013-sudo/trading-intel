"""gen_house_consts.py - created 2026-12-13: writes scripts/cvxmap/house_consts.js from trading_intel/greeks/defs.py
(D19: charm / vanna units, last smooth column, var clock). The pages read the numbers from that file, so a change is
made once in defs.py. tests/greeks/test_house_consts.py fails when the file is stale.
Run: python scripts/cvxmap/gen_house_consts.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
OUT = os.path.join(HERE, "house_consts.js")


def render() -> str:
    from trading_intel.greeks.defs import house_consts
    body = json.dumps(house_consts(), indent=1, sort_keys=True)
    return ("/* house_consts.js - GENERATED from trading_intel/greeks/defs.py (D19) by scripts/cvxmap/gen_house_consts.py."
            "\n   Do not edit: change defs.py and re-run the generator. */\n"
            "const HOUSE=" + body + ";\n"
            "function houseVarW(m){ const v=HOUSE.VAR_CLOCK; if(m<v.open_min) return 1; "
            "const x=Math.max(0,Math.min(v.session_min,m-v.open_min)); "
            "return 1+v.open_amp*Math.exp(-x/v.open_tau)+v.close_amp*Math.exp(-(v.session_min-x)/v.close_tau); }\n")


if __name__ == "__main__":
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render())
    print("wrote", OUT)
