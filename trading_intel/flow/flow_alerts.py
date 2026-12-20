"""Option-flow alerts, Judah Rhodie style (created 2026-12-20): SORT big single-stock prints before alerting, then
confirm them with the next morning's open interest, then compile repeat days into a "building" read.

Why (Mithil 12/19): "learn how he uses option flow and gives alerts" -> "test before we build" -> "he also compiles
option flow, filters noise and consolidates ... if there are a few alerts or significant flow over a few days the
alert should compile it" -> "yes" to next-day OI for every flagged contract. Test on our tape 9/22-12/11 (project doc
claude/flow-alert-sort-test-20261219.md), 5-day stock move vs SPY, side-adjusted:
    every big print            +0.23%   (t 1.6)     <- what a naive "big print" alert gives
    single leg, sure side      +0.55%   (t 2.0)     <- the ALERT here (kind single, sure_pct >= 0.5)
      + next-day OI opened     +1.48%   (t 2.2)     <- the morning check
    rolls / spread legs         ~0       (dropped from alerts, shown grey)
    same side 3+ of last 5 days, no other-side day ("clean build")  +3.50% (t 2.7)  <- the evening Building card
    bearish clean builds went the WRONG way in the Sep-Dec rally (-2.5% vs SPY): shown as "distribution - watch".
Plan: claude/flow-alert-build-plan-20261219.md. Descriptive flow only (rule 4) - no trade advice.

SORT (frozen as rule fa1 2026-12-20, same as the test):
  * a big print = single-stock RTH print (index / broad ETF roots left out), not financing, 1-800 days to expiry,
    |delta| 0.05-0.85, premium >= the stock's market-cap tier floor:
        micro < $300M: $100K · small < $2B: $250K · mid < $10B: $500K · large < $200B: $1M · mega: $2M
    (market cap = newest equity_bars row before the day; a root with no bar is left out, as in the test).
  * its partner prints = same root, inside +-1 s, 0.45-2.2x its size, another contract:
        other expiry -> roll · other call/put -> rr (risk reversal) · same expiry and type -> vert · none -> single
        (none, but the vendor marks it a spread leg -> leg)
  * one row per contract per day (``flow_alert``): kind = the kind with the most lots; direction = sign of
    (bought - sold lots) x (call +1 / put -1); sure_pct = share of lots at the ask / bid or in the near half.
  * ALERT = kind single and sure_pct >= 0.5 and a direction.

Pure logic first (tests/flow/test_flow_alerts.py), then the DB readers / writers, then the Discord texts.
"""
from __future__ import annotations

import bisect
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from trading_intel.memory.models import FlowAlert
from trading_intel.timeutils import eastern_now

RULE = "fa1"
TIERS = ((3e8, 1e5, "micro"), (2e9, 2.5e5, "small"), (1e10, 5e5, "mid"), (2e11, 1e6, "large"),
         (float("inf"), 2e6, "mega"))
MIN_FLOOR = 1e5
DEFAULT_CAP = 5e9            # a bar with no market cap (some funds) is judged as mid
SURE = frozenset({"at_ask", "in_hi", "at_bid", "in_lo"})
SURE_MIN = 0.5
PARTNER_S = 1.0
PARTNER_LO, PARTNER_HI = 0.45, 2.2
DELTA_LO, DELTA_HI = 0.05, 0.85
MAX_DTE = 800
BUILD_DAYS, BUILD_MIN = 5, 3
UTC_UNTIL = date(2026, 11, 20)          # tas_prints.ts was UTC before 11/20, Eastern since
ET = ZoneInfo("America/New_York")
# index, broad / sector / levered ETFs and vol products: not single-stock flow (the test's list, verbatim)
EXCLUDE = frozenset((
    "SPX SPXW SPY QQQ IWM NDX NDXP XSP VIX VIXW RUT RUTW DIA XLF TLT GLD SLV HYG EEM FXI XLE SMH TQQQ SQQQ UVXY KRE "
    "XBI EWZ IBIT ARKK USO SOXL TSLL EFA XLK XLV XLI XLU XLP XLY KWEB GDX IEF LQD JNK VXX SVXY ETHA BITO MSTU NVDL "
    "TNA LABU SPXL SPXS TZA UPRO SOXS YINN GDXJ XOP XRT XHB ITB IYR VNQ EWJ EWW INDA ASHR MCHI BKLN EMB TIP SHY AGG "
    "BND VTI VOO IVV RSP MDY IJR VEA VWO ARKG URA COPX SIL SILJ UNG BOIL KOLD UCO SCO FAS FAZ DPST NUGT DUST JNUG "
    "JDST TMF TMV TBT SH PSQ QID QLD SSO SDS DDM DXD UWM TWM ULTY CONL BITX SPXU").split())
KINDS = ("single", "vert", "rr", "roll", "leg")
KIND_TXT = {"single": "single leg", "vert": "vertical spread", "rr": "risk reversal", "roll": "roll",
            "leg": "spread leg (other leg not seen)"}
_KEY = ("trade_date", "root", "expiry", "strike", "cp")
_UPDATE = ("symbol", "kind", "direction", "sure_pct", "tier", "market_cap_usd", "lots", "premium_usd", "buy_lots",
           "sell_lots", "n_prints", "avg_price", "spot", "first_ts", "last_ts", "ingested_at")


# ---------------------------------------------------------------- pure logic
def tier(market_cap: float | None) -> tuple[str, float]:
    """(tier name, premium floor) for a market cap in $."""
    mc = market_cap if market_cap and market_cap > 0 else DEFAULT_CAP
    for top, floor, name in TIERS:
        if mc < top:
            return name, floor
    return TIERS[-1][2], TIERS[-1][1]


def is_big(p: dict, market_cap: float | None, day: date) -> bool:
    """The test's big-print filter for one print dict (root, expiry, notional, delta, is_financing, session)."""
    if (p.get("root") or "").upper() in EXCLUDE or p.get("is_financing"):
        return False
    if p.get("session") not in (None, "rth"):
        return False
    e = p.get("expiry")
    if e is None or not (day < e <= day + timedelta(days=MAX_DTE)):
        return False
    d = p.get("delta")
    if not DELTA_LO <= abs(d if d is not None else 0.5) <= DELTA_HI:
        return False
    return float(p.get("notional") or 0.0) >= tier(market_cap)[1]


def partners_of(p: dict, by_root: dict) -> list[tuple]:
    """Other prints of the same stock inside +-1 s at 0.45-2.2x the size: (expiry, strike, cp, side, size).
    ``by_root`` = {root: (sorted ts list, rows in the same order)}."""
    ts_list, rows = by_root.get(p["root"], ((), ()))
    lo = bisect.bisect_left(ts_list, p["ts"] - timedelta(seconds=PARTNER_S))
    hi = bisect.bisect_right(ts_list, p["ts"] + timedelta(seconds=PARTNER_S))
    size = int(p.get("size") or 0)
    out = []
    for q in rows[lo:hi]:
        if (q["expiry"], float(q["strike"]), q["cp"]) == (p["expiry"], float(p["strike"]), p["cp"]):
            continue
        if size * PARTNER_LO <= int(q.get("size") or 0) <= size * PARTNER_HI:
            out.append((q["expiry"], float(q["strike"]), q["cp"], q.get("side"), int(q.get("size") or 0)))
    return out


def print_kind(p: dict, partners: Iterable[tuple]) -> str:
    """single / vert / rr / roll / leg for one big print (a roll beats a risk reversal beats a vertical)."""
    kinds = set()
    for e, _k, cp, _sd, _sz in partners:
        if cp != p["cp"]:
            kinds.add("rr")
        elif e != p["expiry"]:
            kinds.add("roll")
        else:
            kinds.add("vert")
    if not kinds:
        return "leg" if p.get("spread_leg") else "single"
    return "roll" if "roll" in kinds else "rr" if "rr" in kinds else "vert"


def side_sign(side: str | None, cp: str) -> int:
    s = 1 if side == "buy" else -1 if side == "sell" else 0
    return s * (1 if cp == "C" else -1)


def group(prints: Iterable[dict]) -> dict[tuple, dict]:
    """Big prints (each with ``kind`` set) -> one row per contract: {(root, expiry, strike, cp): row}."""
    acc: dict[tuple, dict] = {}
    for p in prints:
        k = (p["root"], p["expiry"], float(p["strike"]), p["cp"])
        a = acc.get(k)
        if a is None:
            a = acc[k] = {"root": p["root"], "expiry": p["expiry"], "strike": float(p["strike"]), "cp": p["cp"],
                          "symbol": p["root"], "lots": 0, "premium_usd": 0.0, "buy_lots": 0, "sell_lots": 0,
                          "n_prints": 0, "_dirv": 0, "_sure": 0, "_kinds": Counter(), "first_ts": p["ts"],
                          "last_ts": p["ts"], "spot": p.get("spot"), "market_cap_usd": p.get("market_cap")}
        s = int(p.get("size") or 0)
        a["lots"] += s
        a["premium_usd"] += float(p.get("notional") or 0.0)
        a["n_prints"] += 1
        if p.get("side") == "buy":
            a["buy_lots"] += s
        elif p.get("side") == "sell":
            a["sell_lots"] += s
        a["_dirv"] += side_sign(p.get("side"), p["cp"]) * s
        a["_sure"] += s if p.get("quote_loc") in SURE else 0
        a["_kinds"][p["kind"]] += s
        if p["ts"] < a["first_ts"]:
            a["first_ts"] = p["ts"]
        if p["ts"] >= a["last_ts"]:
            a["last_ts"], a["spot"] = p["ts"], p.get("spot") or a["spot"]
    for a in acc.values():
        kinds = a.pop("_kinds")
        # most lots wins; ties go to the noisier kind (a tie is not a clean single)
        a["kind"] = max(kinds.items(), key=lambda kv: (kv[1], KINDS.index(kv[0])))[0]
        dv = a.pop("_dirv")
        a["direction"] = 1 if dv > 0 else -1 if dv < 0 else 0
        a["sure_pct"] = round(a.pop("_sure") / a["lots"], 3) if a["lots"] else 0.0
        a["tier"] = tier(a["market_cap_usd"])[0]
        a["avg_price"] = round(a["premium_usd"] / (100.0 * a["lots"]), 4) if a["lots"] else None
    return acc


def is_alert(a: dict) -> bool:
    return a.get("kind") == "single" and (a.get("sure_pct") or 0) >= SURE_MIN and a.get("direction") in (1, -1)


def oi_read(lots: int, oi_prev: int | None, oi_next: int | None) -> str | None:
    """opened = OI rose by at least half the lots; closed = OI fell; mixed = in between (same as the Unusual tab)."""
    if oi_next is None or oi_prev is None:
        return None
    chg = oi_next - oi_prev
    return "opened" if chg >= 0.5 * (lots or 0) else "closed" if chg < 0 else "mixed"


def name_day(alerts: Iterable[dict]) -> dict[str, dict]:
    """One session's alerts -> per stock: sign of the net side-adjusted premium, net $, lots, OI built."""
    out: dict[str, dict] = {}
    for a in alerts:
        if not is_alert(a):
            continue
        n = out.setdefault(a["symbol"], {"net": 0.0, "gross": 0.0, "lots": 0, "oi_built": 0, "n": 0, "calls": 0,
                                         "puts": 0})
        n["net"] += a["direction"] * float(a.get("premium_usd") or 0.0)
        n["gross"] += float(a.get("premium_usd") or 0.0)
        n["lots"] += int(a.get("lots") or 0)
        n["n"] += 1
        n["calls" if a["cp"] == "C" else "puts"] += 1
        if a.get("oi_next") is not None and a.get("oi_prev") is not None:
            n["oi_built"] += int(a["oi_next"]) - int(a["oi_prev"])
    for n in out.values():
        n["sign"] = 1 if n["net"] > 0 else -1 if n["net"] < 0 else 0
    return out


def _clean(signs: list[int]) -> int:
    """+1 / -1 when the window has >= BUILD_MIN days of that side and NO day of the other side, else 0."""
    up, dn = signs.count(1), signs.count(-1)
    if up >= BUILD_MIN and dn == 0:
        return 1
    if dn >= BUILD_MIN and up == 0:
        return -1
    return 0


def builds(days: list[date], by_day: dict[date, dict[str, dict]]) -> list[dict]:
    """Names building on the LAST day of ``days`` (ascending sessions): same side on 3+ of the last 5 sessions and no
    other-side day. status new (not a build on the session before) / still / broken (was a build, is not now)."""
    if not days:
        return []
    now, prev = days[-BUILD_DAYS:], days[-BUILD_DAYS - 1:-1]
    names = set()
    for d in days[-BUILD_DAYS - 1:]:
        names |= set(by_day.get(d, {}))
    out = []
    for s in sorted(names):
        sig_now = [by_day.get(d, {}).get(s, {}).get("sign", 0) for d in now]
        sig_prev = [by_day.get(d, {}).get(s, {}).get("sign", 0) for d in prev]
        c_now, c_prev = _clean(sig_now), (_clean(sig_prev) if len(prev) == BUILD_DAYS else 0)
        if not c_now and not c_prev:
            continue
        rows = [by_day.get(d, {}).get(s) for d in now]
        rows = [r for r in rows if r]
        status = ("broken" if not c_now else "new" if c_prev != c_now else "still")
        side = c_now or c_prev
        run = 0
        for d in reversed(days):                      # consecutive sessions the build has held (status still)
            win = days[:days.index(d) + 1][-BUILD_DAYS:]
            if len(win) < BUILD_MIN or _clean([by_day.get(x, {}).get(s, {}).get("sign", 0) for x in win]) != side:
                break
            run += 1
        out.append({"symbol": s, "side": side, "status": status, "strip": sig_now, "days_on": run,
                    "net": round(sum(r["net"] for r in rows)), "lots": sum(r["lots"] for r in rows),
                    "oi_built": sum(r["oi_built"] for r in rows), "alerts": sum(r["n"] for r in rows),
                    "calls": sum(r["calls"] for r in rows), "puts": sum(r["puts"] for r in rows)})
    out.sort(key=lambda b: (b["status"] == "broken", -abs(b["net"])))
    return out


def fwd_move(px: dict[str, dict[date, float]], spy_days: list[date], sym: str, day: date, n: int) -> float | None:
    """Stock % move minus SPY % move from ``day``'s close to the n-th close after."""
    p, spy = px.get(sym, {}), px.get("SPY", {})
    if day not in spy or day not in p:
        return None
    i = bisect.bisect_left(spy_days, day)
    if i + n >= len(spy_days):
        return None
    d2 = spy_days[i + n]
    if d2 not in p:
        return None
    return 100.0 * ((p[d2] / p[day] - 1.0) - (spy[d2] / spy[day] - 1.0))


def _stat(v: list[float]) -> dict:
    if not v:
        return {"n": 0}
    m = sum(v) / len(v)
    sd = (sum((x - m) ** 2 for x in v) / len(v)) ** 0.5
    return {"n": len(v), "mean": round(m, 2), "hit": round(100.0 * sum(1 for x in v if x > 0) / len(v)),
            "t": round(m / (sd / len(v) ** 0.5), 1) if sd else 0.0}


def score(rows: list[dict], px: dict[str, dict[date, float]], horizon: int = 5) -> dict:
    """Self-check: side-adjusted ``horizon``-day move vs SPY by label, over every stored row with a known move."""
    spy_days = sorted(px.get("SPY", {}))
    lab: dict[str, list[float]] = defaultdict(list)
    by_day: dict[date, list[dict]] = defaultdict(list)
    for r in rows:
        by_day[r["trade_date"]].append(r)
        if not r.get("direction"):
            continue
        m = fwd_move(px, spy_days, r["symbol"], r["trade_date"], horizon)
        if m is None:
            continue
        v = r["direction"] * m
        lab["all big prints"].append(v)
        if is_alert(r):
            lab["alerts (single, sure side)"].append(v)
            lab["bullish alerts" if r["direction"] > 0 else "bearish alerts"].append(v)
            if r.get("oi_read") == "opened":
                lab["alerts + OI opened"].append(v)
            elif r.get("oi_read") == "closed":
                lab["alerts + OI closed"].append(v)
        elif r.get("kind") in ("roll", "vert", "rr", "leg"):
            lab["rolls / spreads / legs"].append(v)
    days = sorted(by_day)
    nd = {d: name_day(by_day[d]) for d in days}
    for i, d in enumerate(days):
        for b in builds(days[:i + 1], nd):
            if b["status"] == "broken":
                continue
            m = fwd_move(px, spy_days, b["symbol"], d, horizon)
            if m is None:
                continue
            v = b["side"] * m                       # every session a name is in a clean build (the test's count)
            lab["build days"].append(v)
            lab["bullish builds" if b["side"] > 0 else "bearish builds"].append(v)
            if b["status"] == "new":
                lab["builds (first day)"].append(v)
    return {"horizon": horizon, "since": days[0].isoformat() if days else None,
            "labels": {k: _stat(v) for k, v in lab.items()}}


# ---------------------------------------------------------------- texts (Discord #optionflow)
def exp_txt(e: date) -> str:
    return e.strftime("%b") + str(e.day) + "'" + e.strftime("%y")


def money(v: float) -> str:
    a = abs(v)
    s = f"${a / 1e6:.1f}M" if a >= 1e6 else f"${a / 1e3:.0f}K"
    return ("-" if v < 0 else "") + s


def contract_txt(a: dict) -> str:
    k = a["strike"]
    return f"{a['symbol']} {exp_txt(a['expiry'])} {k:g}{a['cp']}"


def side_word(a: dict) -> str:
    b, s = int(a.get("buy_lots") or 0), int(a.get("sell_lots") or 0)
    what = "calls" if a["cp"] == "C" else "puts"
    return f"{what} bought" if b > s else f"{what} sold" if s > b else f"{what} traded"


def live_line(a: dict, rare: bool = False, earn: date | None = None) -> str:
    dot = "🟢" if a["direction"] > 0 else "🔴"
    t0, t1 = a.get("first_ts"), a.get("last_ts") or a.get("first_ts")
    t = t1.strftime("%H:%M") if isinstance(t1, datetime) else ""
    if isinstance(t0, datetime) and isinstance(t1, datetime) and t1 - t0 > timedelta(minutes=10):
        t += f" (first {t0.strftime('%H:%M')})"         # a line that grew into an alert later in the day
    px = f" @ {a['avg_price']:.2f}" if a.get("avg_price") else ""
    bits = [f"{dot} {t} **{contract_txt(a)}** {int(a['lots']):,}{px} · {money(a['premium_usd'])}",
            side_word(a), a.get("tier") or ""]
    oi = a.get("oi_prev")
    if oi is not None and a["lots"] > oi:
        bits.append(f"OI before {oi:,}: bigger than all open contracts, likely opening")
    elif oi is not None:
        bits.append(f"OI before {oi:,}: opening? (checked tomorrow)")
    else:
        bits.append("opening? (checked tomorrow)")
    if rare:
        bits.append("🔔 rare for the stock")
    if earn:
        bits.append(f"📅 earnings {earn.month}/{earn.day}")
    return " · ".join(b for b in bits if b)


def live_text(alerts: list[dict], extra: int = 0, rare: set | None = None, earn: dict | None = None) -> str:
    rare, earn = rare or set(), earn or {}
    lines = [live_line(a, (a["root"], a["expiry"], a["strike"], a["cp"]) in rare, earn.get(a["symbol"]))
             for a in alerts]
    if extra:
        lines.append(f"… +{extra} more on the cockpit Unusual tab → Flow alerts")
    return "\n".join(lines)


def morning_text(day: date, rows: list[dict]) -> str:
    """The ✓ / ✗ card for one session's POSTED alerts once the next morning's OCC open interest is in."""
    marks = {"opened": "✓", "closed": "✗", "mixed": "~", None: "?"}
    cnt = Counter(r.get("oi_read") for r in rows)
    head = (f"**Option flow — did {day.strftime('%a %m/%d')}'s alerts open?** (OCC open interest the next morning)\n"
            f"✓ opened {cnt['opened']} · ✗ closed {cnt['closed']} · ~ mixed {cnt['mixed']} · ? no read {cnt[None]}")
    body = []
    big = sorted(rows, key=lambda r: -float(r.get("premium_usd") or 0))
    shown = ([r for r in big if r.get("oi_read") == "opened"][:10] + [r for r in big if r.get("oi_read") == "closed"][:5]
             + [r for r in big if r.get("oi_read") is None][:3])
    for r in shown:
        oi = (f"OI {r['oi_prev']:,} → {r['oi_next']:,} ({r['oi_next'] - r['oi_prev']:+,} on {int(r['lots']):,} lots)"
              if r.get("oi_next") is not None and r.get("oi_prev") is not None else "no OI read")
        body.append(f"{marks.get(r.get('oi_read'), '?')} {contract_txt(r)} {side_word(r)} "
                    f"{money(float(r['premium_usd']))} · {oi}")
    if len(rows) > len(shown):
        body.append(f"… biggest {len(shown)} of {len(rows)} shown - all on the cockpit Unusual tab → Flow alerts")
    tail = "Opened = open interest rose by at least half the lots (new positions). Closed = it fell (an exit)."
    return "\n".join([head, *body, tail])


def strip_txt(signs: list[int]) -> str:
    return "".join("🟢" if s > 0 else "🔴" if s < 0 else "⚪" for s in signs)


def building_text(day: date, bl: list[dict], sc: dict | None = None) -> str:
    live = [b for b in bl if b["status"] != "broken"]
    head = (f"**Option flow — names building, {day.strftime('%a %m/%d')}** "
            f"(one side on {BUILD_MIN}+ of the last {BUILD_DAYS} sessions, no other-side day; single-leg sure-side "
            f"alerts only)")
    if not live:
        lines = [head, "None today."]
    else:
        lines = [head]
        for b in live[:15]:
            lean = ("calls bought / puts sold" if b["side"] > 0 else "distribution · watch (puts bought / calls sold)")
            st = "NEW" if b["status"] == "new" else f"still building (day {b['days_on']})"
            oi = f" · OI {b['oi_built']:+,}" if b["oi_built"] else ""
            lines.append(f"{strip_txt(b['strip'])} **{b['symbol']}** {lean} · net {money(b['net'])} · "
                         f"{b['lots']:,} lots in {b['alerts']} alerts{oi} · {st}")
    broke = [b["symbol"] for b in bl if b["status"] == "broken"]
    if broke:
        lines.append("Broken (other side traded or it went quiet): " + ", ".join(broke[:12]))
    if sc and sc.get("labels"):
        L = sc["labels"]

        def one(k: str, name: str) -> str | None:
            s = L.get(k) or {}
            return f"{name} {s['mean']:+.2f}% hit {s['hit']}% (n {s['n']})" if s.get("n", 0) >= 10 else None
        parts = [one("alerts (single, sure side)", "alerts"), one("alerts + OI opened", "opened"),
                 one("bullish builds", "bull builds"), one("bearish builds", "bear builds")]
        parts = [p for p in parts if p]
        if parts:
            lines.append(f"Self-check since {sc['since']} ({sc['horizon']}-day move vs SPY, side-adjusted): "
                         + " · ".join(parts) + ". Re-checked every night; not a trade signal.")
    return "\n".join(lines)


# ---------------------------------------------------------------- DB: read the tape
def _et(ts: datetime, day: date) -> datetime:
    if day < UTC_UNTIL:
        return ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(ET).replace(tzinfo=None)
    return ts


def market_caps(session: Session, day: date, roots: Iterable[str]) -> dict[str, float | None]:
    """{root: market cap} from the newest equity_bars row before ``day`` (within 10 days). Roots with no bar are
    absent (the test's inner join: a root with no bar is left out)."""
    roots = sorted({r for r in roots if r})
    if not roots:
        return {}
    q = text("SELECT symbol, date, market_cap FROM equity_bars WHERE date < :d AND date >= :lo AND symbol IN :s"
             ).bindparams(bindparam("s", expanding=True))
    best: dict[str, tuple] = {}
    for sym, d, mc in session.execute(q, {"d": day, "lo": day - timedelta(days=10), "s": roots}):
        d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        if sym not in best or d > best[sym][0]:
            best[sym] = (d, mc)
    return {s: (float(v[1]) if v[1] is not None else None) for s, v in best.items()}


_COLS = "id, ts, root, expiry, strike, cp, side, quote_loc, size, notional, spot, delta, is_financing, session, " \
        "spread_leg"


def _row(r: Any, day: date) -> dict:
    m = dict(r._mapping)
    for k in ("ts",):
        v = m[k]
        if not isinstance(v, datetime):
            v = datetime.fromisoformat(str(v))
        m[k] = _et(v.replace(tzinfo=None), day)
    e = m["expiry"]
    m["expiry"] = e if isinstance(e, date) else date.fromisoformat(str(e)[:10])
    m["root"] = (m["root"] or "").upper()
    m["cp"] = (m["cp"] or "").upper()[:1]
    return m


def big_prints(session: Session, day: date, lo: datetime | None = None, hi: datetime | None = None) -> list[dict]:
    """The sorted big prints of ``day`` (ts in [lo, hi) when given, Eastern), each with ``kind`` + ``market_cap``."""
    sql = (f"SELECT {_COLS} FROM tas_prints WHERE trade_date = :d AND notional >= :f AND root IS NOT NULL "
           "AND expiry IS NOT NULL AND strike IS NOT NULL AND cp IS NOT NULL")
    par: dict[str, Any] = {"d": day, "f": MIN_FLOOR}
    shift = timedelta(0)
    if day < UTC_UNTIL and lo is not None:     # old rows are UTC: move the window, then read back in ET
        shift = (lo.replace(tzinfo=ET).utcoffset() or timedelta(0))
    if lo is not None:
        sql += " AND ts >= :lo"
        par["lo"] = lo - shift
    if hi is not None:
        sql += " AND ts < :hi"
        par["hi"] = hi - shift
    cands = [_row(r, day) for r in session.execute(text(sql), par)]
    cands = [c for c in cands if c["root"] not in EXCLUDE]
    caps = market_caps(session, day, {c["root"] for c in cands})
    big = [c for c in cands if c["root"] in caps and is_big(c, caps[c["root"]], day)]
    if not big:
        return []
    for c in big:
        c["market_cap"] = caps[c["root"]]
    t0 = min(c["ts"] for c in big) - timedelta(seconds=PARTNER_S)
    t1 = max(c["ts"] for c in big) + timedelta(seconds=PARTNER_S)
    q = text("SELECT ts, root, expiry, strike, cp, side, size FROM tas_prints WHERE trade_date = :d "
             "AND ts >= :a AND ts <= :b AND root IN :r").bindparams(bindparam("r", expanding=True))
    by: dict[str, list] = defaultdict(list)
    for r in session.execute(q, {"d": day, "a": t0 - shift, "b": t1 - shift, "r": sorted({c["root"] for c in big})}):
        m = _row(r, day)
        if m["strike"] is None:
            continue
        by[m["root"]].append(m)
    by_root = {}
    for root, rows in by.items():
        rows.sort(key=lambda x: x["ts"])
        by_root[root] = ([x["ts"] for x in rows], rows)
    for c in big:
        c["kind"] = print_kind(c, partners_of(c, by_root))
    return big


# ---------------------------------------------------------------- DB: owner rows
def upsert(session: Session, day: date, rows: Iterable[dict]) -> int:
    """Write / grow the contract rows (never touches posted_ts or the OI fields)."""
    now = eastern_now()
    vals = []
    for a in rows:
        v = {k: a.get(k) for k in _UPDATE}
        v.update(trade_date=day, root=a["root"], expiry=a["expiry"], strike=float(a["strike"]), cp=a["cp"],
                 premium_usd=round(float(a["premium_usd"]), 2), ingested_at=now)
        vals.append(v)
    if not vals:
        return 0
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    ins = sqlite_insert if dialect == "sqlite" else pg_insert
    for i in range(0, len(vals), 500):
        stmt = ins(FlowAlert).values(vals[i:i + 500])
        stmt = stmt.on_conflict_do_update(index_elements=list(_KEY), set_={c: stmt.excluded[c] for c in _UPDATE})
        session.execute(stmt)
    session.commit()
    return len(vals)


def build_day(session: Session, day: date, lo: datetime | None = None, hi: datetime | None = None) -> dict:
    """Sort + group + store one session (or the window [lo, hi) of it). Returns {key: row}."""
    rows = group(big_prints(session, day, lo, hi))
    upsert(session, day, rows.values())
    return rows


def rows_for(session: Session, days: Iterable[date]) -> list[dict]:
    days = sorted(set(days))
    if not days:
        return []
    cols = FlowAlert.__table__.c.keys()
    out = []
    for r in session.execute(select(FlowAlert).where(FlowAlert.trade_date.in_(days))).scalars():
        out.append({k: getattr(r, k) for k in cols})
    return out


def sessions_before(session: Session, day: date, n: int) -> list[date]:
    """The last ``n`` stored sessions up to and including ``day`` (ascending)."""
    got = session.execute(select(FlowAlert.trade_date).where(FlowAlert.trade_date <= day).distinct()
                          .order_by(FlowAlert.trade_date.desc()).limit(n)).scalars().all()
    return sorted(got)


# ---------------------------------------------------------------- DB: open interest
def fill_oi(session: Session, day: date, *, which: str, client: object | None = None, budget: int = 400,
            only_alerts: bool = False) -> int:
    """``which`` = 'prev' (open interest at ``day``'s start) or 'next' (after ``day``, the next morning).
    optionsdata.ai first: its ``oi_date`` is the session the OI follows (oi_date D = after D's trades, checked
    2026-12-20 against the chain bank), so prev needs oi_date < day and next needs oi_date >= day. Else the chain
    bank (greeks_chain cvforge_bank): its 16:05 run on D holds the OI at D's start."""
    from trading_intel.flow.unusual_contracts import load_oi, load_oi_after, od_oi

    col = FlowAlert.oi_prev if which == "prev" else FlowAlert.oi_next
    q = select(FlowAlert).where(FlowAlert.trade_date == day, col.is_(None))
    todo = list(session.execute(q).scalars())
    if only_alerts:
        todo = [r for r in todo if is_alert({"kind": r.kind, "sure_pct": r.sure_pct, "direction": r.direction})]
    todo.sort(key=lambda r: -(r.premium_usd or 0))
    bank: dict[str, dict] = {}
    n = 0
    for r in todo:
        oi, src = None, None
        if client is not None and budget > 0:
            budget -= 1
            try:
                got = od_oi(client, r.symbol, r.root, r.expiry, float(r.strike), r.cp)
            except Exception:
                got = None
            if got is not None and got[1] is not None:
                ok = (day - timedelta(days=6) <= got[1] < day) if which == "prev" else (got[1] >= day)
                if ok:
                    oi, src = got[0], "optionsdata"
        if oi is None:
            if r.symbol not in bank:
                bank[r.symbol] = (load_oi if which == "prev" else load_oi_after)(session, r.symbol, day)
            oi = bank[r.symbol].get((r.root, r.expiry, float(r.strike), r.cp))
            if oi is None and bank[r.symbol] and which == "prev":
                oi = 0                          # the name is in the bank but the line is not: brand new
            src = "bank" if oi is not None else None
        if oi is None:
            continue
        if which == "prev":
            r.oi_prev = int(oi)
        else:
            r.oi_next = int(oi)
            r.oi_source = r.oi_source or src
        r.oi_read = oi_read(r.lots or 0, r.oi_prev, r.oi_next)
        n += 1
    session.commit()
    return n


# ---------------------------------------------------------------- DB: context for the live line
def rare_keys(session: Session, day: date) -> set:
    """Contracts the Unusual rule v1 flagged today (>= 3x open interest, >= 5% of the stock's day)."""
    try:
        rows = session.execute(text("SELECT root, expiry, strike, cp FROM tas_unusual_contract WHERE trade_date = :d"),
                               {"d": day}).all()
    except Exception:
        session.rollback()
        return set()
    out = set()
    for root, e, k, cp in rows:
        e = e if isinstance(e, date) else date.fromisoformat(str(e)[:10])
        out.add((root, e, float(k), cp))
    return out


def next_earnings(session: Session, day: date, symbols: Iterable[str], within: int = 21) -> dict[str, date]:
    syms = sorted(set(symbols))
    if not syms:
        return {}
    q = text("SELECT symbol, date FROM earnings_events WHERE date >= :d AND date <= :e AND symbol IN :s"
             ).bindparams(bindparam("s", expanding=True))
    out: dict[str, date] = {}
    try:
        for s, d in session.execute(q, {"d": day, "e": day + timedelta(days=within), "s": syms}):
            d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
            if s not in out or d < out[s]:
                out[s] = d
    except Exception:
        session.rollback()
    return out


def closes(session: Session, symbols: Iterable[str], lo: date, hi: date) -> dict[str, dict[date, float]]:
    syms = sorted(set(symbols) | {"SPY"})
    q = text("SELECT symbol, date, close FROM equity_bars WHERE date >= :a AND date <= :b AND symbol IN :s"
             ).bindparams(bindparam("s", expanding=True))
    px: dict[str, dict[date, float]] = defaultdict(dict)
    for s, d, c in session.execute(q, {"a": lo, "b": hi, "s": syms}):
        if c is None:
            continue
        d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        px[s][d] = float(c)
    return px
