"""greeks_bank_shadow - evening exposures from our own 16:05 chain bank, side by side with Convex (2026-12-02).

Mithil 12/02 "do both asap": plan B = drop the evening ConvexValue pulls once our bank reproduces them. This job is
the shadow run - it writes nothing to the database:
  1. today's GEX / DEX / VEX / CHEX / flips / ATM IV for the greeks_snapshot watchlist, computed by the SAME
     ``ConvexClient.exposures`` maths on the closing bank (``chain_bank.eod_source``)
     -> ``reports/bank_eod/greeks_<YYYYMMDD>.json``
  2. for every shadow day not compared yet that already has Convex evening rows (greeks_snapshots source convex,
     17:00-23:59): same-sign share, size ratio and flip gap -> ``reports/bank_eod/compare_<YYYYMMDD>.json`` + one log
     line. After ~5 clean nights the evening jobs switch to the bank and the Convex evening pulls stop.
Descriptors only (rule 4). Run: ``run_job.sh greeks_bank_shadow`` (after the bank's closing pass and Convex's run).
"""
from __future__ import annotations

import json
import statistics as st
import sys
from datetime import date, datetime
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlalchemy.orm import Session

from trading_intel.chain_bank.eod_source import BankChainSource
from trading_intel.config import get_settings
from trading_intel.errors import TradingIntelError
from trading_intel.timeutils import eastern_now, is_trading_session
from trading_intel.watchlist import effective_symbols

log = structlog.get_logger(__name__)
OUT = Path(__file__).resolve().parents[3] / "reports" / "bank_eod"
KEYS = ("gex_total", "dex_total", "vex_total", "chex_total", "gex_flip", "dex_flip", "atm_iv", "spot")


def shadow(session: Session, day: date, symbols: list[str]) -> dict:
    src = BankChainSource(session, day)
    out: dict = {"day": day.isoformat(), "bank_ts": str(src.ts), "names": {}}
    if src.ts is None:
        return out
    for sym in symbols:
        try:
            r = src.exposures(sym)
        except (TradingIntelError, ValueError, KeyError, ZeroDivisionError) as exc:
            log.debug("bank_shadow.symbol_failed", symbol=sym, error=str(exc)[:80])
            continue
        if r:
            out["names"][sym] = {k: (float(r[k]) if r.get(k) is not None else None) for k in KEYS}
    return out


def compare(bank: dict, convex: dict) -> dict:
    """Same-sign share + median size ratio (bank / convex) per measure, flip gap in % of price."""
    both = sorted(set(bank) & set(convex))
    res: dict = {"names": len(both)}
    for k in ("gex_total", "dex_total", "vex_total", "chex_total"):
        pairs = [(bank[s][k], convex[s][k]) for s in both if bank[s].get(k) and convex[s].get(k)]
        if pairs:
            ratios = [a / b for a, b in pairs]
            res[k] = {"n": len(pairs), "same_sign": round(sum((a > 0) == (b > 0) for a, b in pairs) / len(pairs), 3),
                      "median_ratio": round(st.median(ratios), 3),
                      "within_25pct": round(sum(0.75 <= r <= 1.25 for r in ratios) / len(pairs), 3)}
    gaps = [abs(bank[s]["gex_flip"] - convex[s]["gex_flip"]) / convex[s]["spot"] * 100 for s in both
            if bank[s].get("gex_flip") and convex[s].get("gex_flip") and convex[s].get("spot")]
    if gaps:
        res["gex_flip"] = {"n": len(gaps), "within_1pct": round(sum(g < 1 for g in gaps) / len(gaps), 3),
                           "median_gap_pct": round(st.median(gaps), 2)}
    ivs = [(bank[s]["atm_iv"] - convex[s]["atm_iv"]) * 100 for s in both if bank[s].get("atm_iv") and convex[s].get("atm_iv")]
    if ivs:
        res["atm_iv_gap_volpts_median"] = round(st.median(ivs), 2)
    return res


def convex_rows(session: Session, day: date) -> dict:
    """Latest Convex evening row per symbol for ``day`` (17:00-23:59)."""
    rows = session.execute(text(
        "SELECT symbol, gex_total, dex_total, vex_total, chex_total, gex_flip, atm_iv, spot "
        "FROM greeks_snapshots WHERE source = 'convex' AND ts >= :a AND ts < :b ORDER BY ts"),
        {"a": datetime.combine(day, datetime.min.time()).replace(hour=17),
         "b": datetime.combine(day, datetime.max.time())}).all()
    return {r[0]: dict(zip(("gex_total", "dex_total", "vex_total", "chex_total", "gex_flip", "atm_iv", "spot"),
                           r[1:], strict=True)) for r in rows}      # later rows overwrite earlier ones


def compare_pending(session: Session, out_dir: Path = OUT) -> list[dict]:
    done = []
    for f in sorted(out_dir.glob("greeks_*.json")):
        tag = f.stem.split("_")[1]
        cf = out_dir / f"compare_{tag}.json"
        if cf.exists():
            continue
        bank = json.loads(f.read_text(encoding="utf-8"))
        cvx = convex_rows(session, date.fromisoformat(bank["day"]))
        if not cvx:
            continue
        res = {"day": bank["day"], **compare(bank["names"], cvx)}
        cf.write_text(json.dumps(res, indent=1), encoding="utf-8")
        log.info("bank_shadow.compare", **{k: v for k, v in res.items() if not isinstance(v, dict)},
                 gex=res.get("gex_total"), dex=res.get("dex_total"), flip=res.get("gex_flip"))
        done.append(res)
    return done


def run(session: Session, day: date | None = None, out_dir: Path = OUT) -> dict:
    settings = get_settings()
    day = day or eastern_now().date()
    out_dir.mkdir(parents=True, exist_ok=True)
    syms = effective_symbols(session, settings)
    for root in getattr(settings, "index_roots", []):
        if root not in syms:
            syms = [*syms, root]
    res = shadow(session, day, syms)
    (out_dir / f"greeks_{day:%Y%m%d}.json").write_text(json.dumps(res), encoding="utf-8")
    log.info("bank_shadow.done", day=day.isoformat(), names=len(res["names"]), of=len(syms), bank_ts=res["bank_ts"])
    compare_pending(session, out_dir)
    return res


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    if "--force" not in sys.argv and not is_trading_session(eastern_now().date()):
        print("greeks_bank_shadow: not a trading session - skipped")
        return
    with make_session_factory(get_settings())() as session:
        run(session)


if __name__ == "__main__":
    main()
