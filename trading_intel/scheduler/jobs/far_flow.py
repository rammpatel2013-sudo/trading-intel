"""far_flow - created 2026-12-05. Far-dated SPX / SPY / QQQ option flow from the tape -> cockpit data/far_flow.json.

Mithil 12/05 (quarterly / monthly flow "during day time ... arent we missed those live data?"): the live minute pull
stops at ~36 days, so the Exposure tab's "Far-dated flow" view reads this file instead - buy / sell by expiry more
than 31 days out over the last 5 sessions, spread share, and the biggest packages (one side per package). Pure read of
tas_prints; no vendor call, no table. Logic: trading_intel/flow/far_flow.py.

Run nightly (DSM "TI flow bank od" 17:25: append `; bash .../run_job.sh far_flow`) - or any time:
    python -m trading_intel.scheduler.jobs.far_flow [--sessions 5]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.flow import far_flow as F
from trading_intel.timeutils import eastern_now

ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
ROOTS = tuple(F.FAMILY)
SESS_SQL = text("SELECT DISTINCT trade_date FROM tas_prints WHERE trade_date >= :since ORDER BY trade_date DESC LIMIT :n")


def _d(x) -> date:  # noqa: ANN001
    if isinstance(x, str):
        return date.fromisoformat(x[:10])
    return x.date() if isinstance(x, datetime) else x


def load(session: Session, sessions: list[date]) -> list[dict]:
    from sqlalchemy import bindparam

    q = text(
        "SELECT trade_date, root, expiry, strike, cp, ts, size, price, spot, quote_loc, side, spread_leg, is_financing "
        "FROM tas_prints WHERE trade_date = :d AND root IN :roots AND size > 0 AND expiry IS NOT NULL "
        "AND strike IS NOT NULL AND cp IN ('C', 'P')"
    ).bindparams(bindparam("roots", expanding=True))
    out = []
    for d in sessions:
        for r in session.execute(q, {"d": d, "roots": list(ROOTS)}):
            m = r._mapping
            exp = _d(m["expiry"])
            if (exp - d).days <= F.MIN_DTE:
                continue
            ts = m["ts"]
            out.append({"fam": F.FAMILY[m["root"]], "trade_date": _d(m["trade_date"]), "expiry": exp,
                        "strike": float(m["strike"]), "cp": m["cp"],
                        "ts": datetime.fromisoformat(ts) if isinstance(ts, str) else ts, "size": int(m["size"]),
                        "price": m["price"], "spot": m["spot"], "quote_loc": m["quote_loc"], "side": m["side"],
                        "spread_leg": bool(m["spread_leg"]), "is_financing": bool(m["is_financing"])})
    return out


def run(session: Session, n_sessions: int = 5, out_dir: Path | None = None) -> dict:
    today = eastern_now().date()
    rows = session.execute(SESS_SQL, {"since": date(2026, 11, 16), "n": n_sessions}).scalars().all()
    sessions = sorted(_d(x) for x in rows if _d(x) <= today)
    obj = F.build(load(session, sessions), sessions)
    obj["asof"] = eastern_now().strftime("%Y-%m-%dT%H:%M")
    obj["rule"] = "far-v1 (buy / sell = lad-v2 quote position; packages = lad-v1)"
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "far_flow.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    tmp.replace(folder / "far_flow.json")
    return {"sessions": obj["sessions"], **{s: len(v["exps"]) for s, v in obj["syms"].items()}}


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(prog="far_flow")
    ap.add_argument("--sessions", type=int, default=5)
    a = ap.parse_args(argv)
    with make_session_factory(get_settings())() as s:
        print(run(s, a.sessions))
    return 0


if __name__ == "__main__":
    sys.exit(main())
