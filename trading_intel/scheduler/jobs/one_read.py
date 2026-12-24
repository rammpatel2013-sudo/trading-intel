"""One-page market read job (2026-12-16, Mithil "need to read on phone n live cockpit").

    bash scripts/nas/run_job.sh one_read            # 08:15 (after the 08:10 auction read) and 19:05 (after next_day_call)

Collects the five reads we already store (house flip, auction read, safety, surface reaction, RV/IV, index skew,
spot-vol regime, hedge split, market read, next-day call) -> synthesis/one_read.assemble -> writes
scripts/cvxmap/data/oneread.json + oneread.html (cockpit "Read" tab, :8899/oneread.html; phone-first, readable with
scripts off) and a dated copy oneread/<YYYYMMDD>.json. The page's own small script updates the live lines every
minute from files the cockpit already writes (live.json, es_live.json, test/sd_live.json) - no vendor calls here or
there. No new table, no Telegram (Mithil 12/16 "No telegram"). Descriptor only (rule 4).
2026-12-18: the evening run (after 16:00) also builds the plain story read (synthesis/story_read.py), puts it at the
top of the page and sends it once a day (post ``story``, channel in post_routes).
2026-12-23 ONE CLOSE (12/22: the evening page showed the day before's 7,349 as today and said "Calm", the real close was
7,318 = "Mixed"): price and day come from market/prices.latest_close, never from the morning's auction file; the evening
run builds the auction levels fresh (get_auction_read's code, nothing written, the 08:10 page stays); a piece from
another day is left out and named; no close stored = no headline.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable

import structlog

from trading_intel.timeutils import eastern_now

log = structlog.get_logger(__name__)
ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "scripts" / "cvxmap" / "data"


def _safe(name: str, fn: Callable[[], Any], ok: dict) -> Any:  # noqa: ANN401
    try:
        out = fn()
        ok[name] = out is not None and out != {} and not (isinstance(out, dict) and out.get("found") is False)
        return out
    except Exception as exc:  # noqa: BLE001 - one missing piece must not stop the page
        log.warning("one_read.piece_failed", piece=name, error=str(exc)[:160])
        ok[name] = False
        return None


def es_prior(session: Any, before: date) -> dict[str, Any] | None:  # noqa: ANN401
    """Last full cash session's ES VWAP + 30-min opening range from the house 1-min bars (prices.minute_bars:
    Schwab first, as before; 2026-12-17 moved off a direct bars_1m read - one bar reader rule)."""
    from trading_intel.market.es_tape import vwap
    from trading_intel.market.prices import minute_bars

    for back in range(1, 8):
        d = before - timedelta(days=back)
        t0, t1 = datetime.combine(d, time(9, 30)), datetime.combine(d, time(16, 0))
        rows = [b for b in minute_bars(session, "ES", t0, t1)
                if b["high"] is not None and b["low"] is not None and b["close"] is not None]
        if len(rows) >= 300:
            bars = [{"ts": b["ts"], "high": float(b["high"]), "low": float(b["low"]), "close": float(b["close"]),
                     "volume": float(b["volume"] or 0)} for b in rows]
            orb = [b for b in bars if b["ts"] < t0 + timedelta(minutes=30)]
            return {"day": d.isoformat(), "vwap": vwap(bars), "or_hi": max(b["high"] for b in orb),
                    "or_lo": min(b["low"] for b in orb), "high": max(b["high"] for b in bars),
                    "low": min(b["low"] for b in bars), "src": "bars_1m ES (house bar)"}
    return None


def auction_for(session: Any, day: date, now: datetime, path: Path) -> tuple[dict[str, Any], str | None]:  # noqa: ANN401
    """(markets, why): the auction levels that belong to the close of ``day``. The 08:10 file when it is about that close,
    else built now from the stored bars and closing chain. Levels of another day are never returned."""

    def fits(m: dict) -> bool:
        return str(((m.get("ES") or {}).get("levels") or {}).get("asof"))[:10] == day.isoformat()

    try:
        got = json.loads(path.read_text(encoding="utf-8")).get("markets") or {}
    except (OSError, ValueError):
        got = {}
    if fits(got):
        return got, None
    if day == now.date():
        try:
            from trading_intel.mcp.auction_tools import auction_read

            fresh = json.loads(json.dumps(auction_read(session, None)["markets"], default=str))
            if fits(fresh):
                return fresh, None
        except Exception as exc:  # noqa: BLE001 - the page then says the levels are missing
            log.warning("one_read.auction_build_failed", error=f"{type(exc).__name__}: {exc}"[:200])
    return {}, f"no auction levels for the {day:%m/%d} close yet"


def next_day_payload(session: Any) -> dict[str, Any] | None:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models import Signal

    row = session.execute(select(Signal).where(Signal.signal_type == "NEXT_DAY_CALL", Signal.symbol == "SPX")
                          .order_by(Signal.ts.desc()).limit(1)).scalar_one_or_none()
    if row is None or not row.payload:
        return None
    p = row.payload
    dr = p.get("direction") or {}
    lean = dr.get("lean") if isinstance(dr, dict) else None
    return {"headline": p.get("bring"), "size": p.get("size"), "trend_odds": p.get("trend_odds"),
            "range_pct": p.get("range_pct"), "for_close": p.get("made_for_close"),
            "direction": (f"{lean} ({dr.get('status')})" if lean and lean != "none" else "no edge")}


def collect(session: Any, now: datetime) -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.api.market_read import build_market_read
    from trading_intel.greeks.house_levels import house_levels_at_close
    from trading_intel.market import prices
    from trading_intel.market import trade_safety as ts
    from trading_intel.market.spot_vol import read_regime
    from trading_intel.mcp import extra_tools as et
    from trading_intel.mcp import tools as t
    from trading_intel.mcp import vol_tools as vt
    from trading_intel.positions.vs_reads import hedge_split
    from trading_intel.vol import surface_reaction as sr

    ok: dict[str, bool] = {}
    inp: dict[str, Any] = {"built": now.isoformat(timespec="minutes")}
    day = prices.finished_session(now)
    late: list[str] = []
    px = _safe("SPX close", lambda: prices.close_of(session, "SPX", day), ok) or {}
    ok["SPX close"] = px.get("value") is not None
    inp["price_why"] = None if ok["SPX close"] else px.get("why") or f"no SPX close stored for {day:%m/%d}"
    inp["price_final"] = px.get("final")
    inp["auction"], why = auction_for(session, day, now, DATA / "auction_read.json")
    ok["auction read"] = bool(inp["auction"])
    if why:
        late.append(why)
    inp["house"] = _safe("house flip", lambda: house_levels_at_close(session, "SPX", day=day), ok)
    if inp["house"] and str(inp["house"].get("ts"))[:10] != day.isoformat():
        late.append(f"no gamma flip stored for {day:%m/%d} (newest {str(inp['house'].get('ts'))[5:10]})")
        inp["house"], ok["house flip"] = None, False
    inp["safety"] = _safe("safety", lambda: ts.assemble(ts.collect(session)), ok)
    inp["reaction"] = _safe("surface reaction", lambda: sr.load(session, "SPX"), ok)
    inp["rv_iv"] = _safe("RV / IV", lambda: vt.get_rv_iv_box(session, days=10), ok)
    sk = _safe("index skew", lambda: et.get_index_skew(session, days=5), ok) or {}
    inp["skew"] = (sk.get("rows") or [{}])[-1]
    inp["regime"] = _safe("spot-vol regime", lambda: read_regime(session, days=15), ok)
    inp["hedge"] = _safe("hedge split", lambda: hedge_split(session), ok)
    inp["market_read"] = _safe("market read", lambda: build_market_read(session, symbol="SPX"), ok)
    inp["next_day"] = _safe("next-day call", lambda: next_day_payload(session), ok)
    gh = _safe("old nightly flip", lambda: (t.get_gamma_history(session, "SPX", days=3) or {}).get("rows"), ok) or []
    inp["gamma_old"] = {"flip": gh[-1].get("gex_flip")} if gh else {}
    inp["es_prior"] = _safe("ES yesterday VWAP", lambda: es_prior(session, now.date() + timedelta(days=1 if now.time() >= time(16) else 0)), ok)
    es = inp["auction"].get("ES") or {}
    rday = str((inp["reaction"] or {}).get("day") or "")[:10]
    if rday and rday != day.isoformat():
        late.append(f"same-strike vol is from {rday[5:].replace('-', '/')}")
        inp["reaction"], ok["surface reaction"] = None, False
    inp["spot"], inp["asof"], inp["late"] = px.get("value"), day.isoformat(), late
    inp["basis"] = es.get("basis")
    inp["sources"] = ok
    return inp


def run(session: Any, now: datetime | None = None, out_dir: Path = DATA) -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.synthesis import one_read as orr
    from trading_intel.synthesis import one_read_html as oh

    now = now or eastern_now().replace(tzinfo=None)
    inp = collect(session, now)
    data = orr.assemble(inp)
    if now.time() >= time(16, 0):  # 2026-12-18 story read: evening run only (the day is done)
        data["story"] = story(session, now, inp, out_dir)
    else:  # morning run keeps showing last night's story
        try:
            data["story"] = json.loads((out_dir / "story" / "latest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data["story"] = None
    text = json.dumps(data, default=str, indent=1)
    out_dir.mkdir(parents=True, exist_ok=True)
    for path, body in ((out_dir / "oneread.json", text), (out_dir / "oneread.html", oh.render(data)),
                       (out_dir / "oneread" / f"{now:%Y%m%d}_{now:%H%M}.json", text)):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8", newline="\n")
        tmp.replace(path)
    return data


def story(session: Any, now: datetime, inp: dict[str, Any], out_dir: Path, post: bool = True) -> dict[str, Any] | None:  # noqa: ANN401
    """2026-12-18 (Mithil "Discord post going forward"): the plain story read for the day - what happened, what's
    behind it, why it matters, vol, the key line, what to watch. Shown at the top of the Read tab and posted once a
    day to Discord (post ``story`` in post_routes). A failure never stops the page."""
    from trading_intel.synthesis import story_read as sr

    try:
        st = sr.compose(sr.collect(session, now.date(), out_dir, inp.get("house")))
    except Exception as exc:  # noqa: BLE001
        log.warning("one_read.story_failed", error=str(exc)[:160])
        return None
    sdir = out_dir / "story"
    sdir.mkdir(parents=True, exist_ok=True)
    mark = sdir / f"{now:%Y%m%d}.posted"
    if post and st.get("parts") and not mark.exists():
        try:
            from trading_intel.posts.deliver import send

            if send("story", st["text"]):
                mark.write_text(now.isoformat(timespec="minutes"), encoding="utf-8")
                st["posted"] = True
        except Exception as exc:  # noqa: BLE001
            log.warning("one_read.story_post_failed", error=type(exc).__name__)
    body = json.dumps(st, default=str, indent=1)
    (sdir / "latest.json").write_text(body, encoding="utf-8", newline="\n")
    (sdir / f"{now:%Y%m%d}.json").write_text(body, encoding="utf-8", newline="\n")
    return st


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    with make_session_factory(get_settings())() as session:
        d = run(session)
    b = d["bottom"]
    print(f"oneread.html: {b['title']} | sources ok {sum(d['sources'].values())}/{len(d['sources'])} "
          f"| missing {[k for k, v in d['sources'].items() if not v]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
