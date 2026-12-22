#!/usr/bin/env python
"""schwab_market_probe.py - 2026-12-22, Claude for Mithil. READ-ONLY test, before any live scan is built:
can Schwab price every stock on the charts page once a minute, and does our live SPX price stay on time meanwhile?

    run_script.sh schwab_market_probe --wait      waits for 09:45 ET on a trading day, then 10 pulls, one a minute

It pulls quotes and writes ONE file: data/charts/probe.json. No database, no order or account call, nothing scheduled.
PASS = every pull under 40 s, no refusal, 95%+ of the names priced with today's volume, the live price feed no older
than before the test. It stops by itself at the first "slow down" answer.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
DATA = HERE / "cvxmap" / "data"
START, LAST_START = (9, 45), (15, 40)


def feed_age(path: Path = DATA / "price.json") -> float | None:
    """Seconds since the live price feed last wrote its file."""
    try:
        return round(time.time() - float(json.loads(path.read_text(encoding="utf-8"))["t"]), 1)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def wait_for_open(now: datetime, sleep=time.sleep) -> bool:  # noqa: ANN001
    """True when the test may start now (after sleeping to 09:45 if it is earlier); False on a closed day / too late."""
    from trading_intel.timeutils import is_trading_session

    a = now.replace(hour=START[0], minute=START[1], second=0, microsecond=0)
    if not is_trading_session(now.date()) or now > now.replace(hour=LAST_START[0], minute=LAST_START[1], second=0):
        return False
    if now < a:
        sleep((a - now).total_seconds())
    return True


def verdict(pulls: list[dict], names: int, before: float | None) -> dict:
    ages = [p["feed_age"] for p in pulls if p["feed_age"] is not None]
    checks = {
        "every pull under 40 s": all(p["s"] < 40 for p in pulls),
        "no refusals": all(set(p["answers"]) == {"200"} for p in pulls),
        "95% of names priced": all(p["priced"] >= 0.95 * names for p in pulls),
        "90% with volume today": all(p["traded"] >= 0.90 * names for p in pulls),
        "live price feed on time": bool(ages) and max(ages) <= max(30.0, 3 * (before or 10.0)),
    }
    return {"pass": bool(pulls) and all(checks.values()), "checks": checks,
            "median_s": round(statistics.median(p["s"] for p in pulls), 1) if pulls else None}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--wait", action="store_true", help="wait for 09:45 ET")
    ap.add_argument("--pulls", type=int, default=10)
    a = ap.parse_args()
    import httpx

    from trading_intel.clients.schwab_auth import SchwabAuth, SchwabAuthError
    from trading_intel.clients.schwab_quotes import get_market
    from trading_intel.config import get_settings
    from trading_intel.timeutils import eastern_now

    if a.wait and not wait_for_open(eastern_now()):
        print("probe: market closed or too late today, nothing done", flush=True)
        return 0
    syms = json.loads((DATA / "charts" / "index.json").read_text(encoding="utf-8"))["s"]
    st = get_settings()
    pulls: list[dict] = []
    out = {"started": str(eastern_now())[:19], "names": len(syms), "feed_age_before": feed_age(), "pulls": pulls}
    with httpx.Client() as http:
        auth = SchwabAuth(st.SCHWAB_APP_KEY, st.SCHWAB_APP_SECRET.get_secret_value(), st.SCHWAB_CALLBACK_URL,
                          st.SCHWAB_TOKEN_PATH, http=http)
        for k in range(a.pulls):
            t0 = time.time()
            try:
                q, seen = get_market(syms, auth=auth, http=http)
            except SchwabAuthError as exc:
                out["error"] = "Schwab login has expired" if exc.needs_login else "Schwab login failed"
                break
            s = time.time() - t0
            late = [time.time() - v["t"] / 1000 for v in q.values() if v["t"]]
            pulls.append({"at": str(eastern_now())[11:19], "s": round(s, 1), "answers": seen, "priced": len(q),
                          "traded": sum(1 for v in q.values() if v["vol"]), "feed_age": feed_age(),
                          "median_trade_age_s": round(statistics.median(late)) if late else None})
            if k == 0:
                out["missing"] = [x for x in syms if x not in q][:200]
            print("probe", pulls[-1], flush=True)
            if "429" in seen:
                break
            if k + 1 < a.pulls:
                time.sleep(max(0.0, 60 - (time.time() - t0)))
    out.update(verdict(pulls, len(syms), out["feed_age_before"]), day=out["started"][:10])
    (DATA / "charts" / "probe.json").write_text(json.dumps(out), encoding="utf-8")
    print("probe.done", json.dumps({k: v for k, v in out.items() if k not in ("pulls", "missing")}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
