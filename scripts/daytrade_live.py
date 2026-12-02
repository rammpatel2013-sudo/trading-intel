"""daytrade_live.py - created 2026-12-01 (batch5). Intraday break tracker + wall-hold read for the trading list.

Mithil 12/01: day trades + 1-6 week swings; "high of the day ... to see if BO or breakdown working or not";
"volume at specific spot ... how IV changing from ATM vs OTM base on Lakha that wall going to hold or not".

Every minute 09:30-16:00 ET (one CVForge FMP ``quote`` per name - CVForge allows ~830/min; 2026-12-02: that quote
answers 502 for stocks / ETFs, so after 3 failures a name reads today's FMP 1-minute bars instead - last close,
session high / low, summed volume; up to 1 minute behind):
    break events (trading_intel/daytrade/tracker.py) -> dt_events, Telegram for the first of each kind per name
Every WALL_EVERY minutes from 09:45 (3 optionsdata.ai calls per name; limit ~520/min):
    weekly-expiry (next Friday) call / put wall + ATM / wall-strike IV, bid / ask, day volume -> wall_reads,
    the 3-condition read (daytrade/wallread.py); a change to 'hold' or 'test' -> dt_events + Telegram
Trading list (max MAX_NAMES): today's focus picks + env DAYTRADE_LIST (comma list) + the last tech_study session's
setups (compass_daily tc_setup: bo20 / bd20 / flip / pullback, by 20-day $ volume >= MIN_DV). The page reports/daytrade.html and
reports/daytrade/latest.json are rewritten every minute.

NAS DSM (new task "TI day trade", Mon-Fri 09:29, user root):
    bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_script.sh daytrade_live
Options: --once (one pass now, any time; testing) --names AAPL,NVDA --no-telegram --no-walls
Descriptors only (rule 4); no AI (rule 7).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time as _time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from trading_intel.daytrade import tracker as TR  # noqa: E402
from trading_intel.daytrade import wallread as WR  # noqa: E402

OUT_DIR = ROOT / "reports" / "daytrade"
PAGE = ROOT / "reports" / "daytrade.html"
MAX_NAMES = 30
MIN_DV = 20e6
WALL_EVERY = 5
END = time(16, 0)
SETUPS = ("bo20", "bd20", "flip_up", "flip_dn", "pullback_up", "pullback_dn")
ALERT_KINDS = {"or30_bo", "or30_bd", "pdh_bo", "pdl_bd", "fail_bo", "fail_bd", "wall_hold", "wall_test"}


def now_et() -> datetime:
    from trading_intel.timeutils import eastern_now

    return eastern_now().replace(tzinfo=None, second=0, microsecond=0)


def trading_list(session, day: date, extra: list[str]) -> tuple[list[str], dict[str, str]]:  # noqa: ANN001
    from trading_intel.focus import get_picks
    from trading_intel.memory.models_compass import CompassDaily as C

    why: dict[str, str] = {}
    for s in get_picks(session, day):
        why.setdefault(s, "focus pick")
    for s in extra + [x.strip().upper() for x in os.environ.get("DAYTRADE_LIST", "").split(",") if x.strip()]:
        why.setdefault(s, "your list")
    last = session.execute(select(func.max(C.date)).where(C.date < day, C.tc_setup.is_not(None))).scalar()
    if last:
        rows = session.execute(select(C.symbol, C.tc_setup).where(
            C.date == last, C.tc_setup.in_(SETUPS), C.tc_dv20 >= MIN_DV)
            .order_by(C.tc_dv20.desc())).all()
        for s, st in rows:
            if len(why) >= MAX_NAMES:
                break
            why.setdefault(s, f"setup {st}")
    names = list(why)[:MAX_NAMES]
    return names, {s: why[s] for s in names}


def load_states(session, names: list[str], day: date) -> dict[str, TR.NameState]:  # noqa: ANN001
    from trading_intel.etf_flows.close_flow import session_close
    from trading_intel.memory.models_equity import EquityBar

    mins = int((datetime.combine(day, session_close(day)) - datetime.combine(day, TR.OPEN)).total_seconds() // 60)
    out = {s: TR.NameState(s, session_min=mins) for s in names}
    rows = session.execute(select(EquityBar.symbol, EquityBar.date, EquityBar.high, EquityBar.low, EquityBar.volume)
                           .where(EquityBar.symbol.in_(names), EquityBar.date < day,
                                  EquityBar.date >= day - timedelta(days=40))
                           .order_by(EquityBar.symbol, EquityBar.date)).all()
    by: dict[str, list] = {}
    for r in rows:
        by.setdefault(r.symbol, []).append(r)
    for s, rs in by.items():
        st = out[s]
        st.prev_high, st.prev_low = rs[-1].high, rs[-1].low
        vols = [r.volume for r in rs[-20:] if r.volume]
        st.avg_vol20 = sum(vols) / len(vols) if vols else None
    return out


_QUOTE_BAD: dict[str, int] = {}     # symbol -> consecutive quote failures (CVForge FMP quote 502s for stocks, 12/02)


def bars_quote(cv, sym: str, day: date) -> dict | None:  # noqa: ANN001
    """A quote-shaped dict from today's FMP 1-minute bars (works when the quote endpoint does not):
    price = last close, dayHigh / dayLow = session high / low so far, volume = sum, open = first open."""
    from trading_intel.clients.symbols import vendor_symbol

    raw = cv.fmp("historical-chart/1min", {"symbol": vendor_symbol(sym, "fmp") or sym,
                                           "from": day.isoformat(), "to": day.isoformat()})
    rows = []
    for r in raw if isinstance(raw, list) else []:
        try:
            t = datetime.strptime(str(r["date"])[:16], "%Y-%m-%d %H:%M")
        except (KeyError, ValueError):
            continue
        if t.date() == day and time(9, 30) <= t.time() < time(16, 0) and r.get("close"):
            rows.append((t, float(r.get("open") or r["close"]), float(r.get("high") or r["close"]),
                         float(r.get("low") or r["close"]), float(r["close"]), float(r.get("volume") or 0)))
    if not rows:
        return None
    rows.sort()
    return {"price": rows[-1][4], "dayHigh": max(x[2] for x in rows), "dayLow": min(x[3] for x in rows),
            "open": rows[0][1], "volume": sum(x[5] for x in rows), "previousClose": None,
            "bar_time": rows[-1][0].strftime("%H:%M"), "src": "bars"}


def quotes(cv, names: list[str], day: date | None = None) -> dict[str, dict]:  # noqa: ANN001
    """One quote per name: FMP ``quote`` first; after 3 failures in a row a name switches to its 1-minute bars
    (12/02: CVForge's FMP quote answered 502 for every stock and ETF; only ^GSPC worked)."""
    from trading_intel.clients.symbols import vendor_symbol

    day = day or now_et().date()

    def one(s: str) -> tuple[str, dict | None]:
        if _QUOTE_BAD.get(s, 0) < 3:
            try:
                raw = cv.fmp("quote", {"symbol": vendor_symbol(s, "fmp") or s})
                row = raw[0] if isinstance(raw, list) and raw else raw if isinstance(raw, dict) else None
                if row and row.get("price"):
                    _QUOTE_BAD[s] = 0
                    return s, row
            except Exception:  # noqa: BLE001
                pass
            _QUOTE_BAD[s] = _QUOTE_BAD.get(s, 0) + 1
        try:
            return s, bars_quote(cv, s, day)
        except Exception:  # noqa: BLE001 - a missed minute is fine
            return s, None

    with ThreadPoolExecutor(6) as ex:
        return {s: q for s, q in ex.map(one, names) if q}


# ── wall read ──────────────────────────────────────────────────────────
_EXP: dict[str, date | None] = {}


def front_expiry(od, sym: str, day: date) -> date | None:  # noqa: ANN001
    if sym not in _EXP:
        try:
            # the nearest Friday (weekly) expiry after today: most names' biggest near-term OI sits there; the
            # daily expiries some names list would make the "wall" jump every day. Fallback: the next expiry.
            exps = [e for e in od.expirations(sym) if e > day]
            fri = [e for e in exps if e.weekday() == 4]
            _EXP[sym] = (fri or exps or [None])[0]
        except Exception:  # noqa: BLE001
            _EXP[sym] = None
    return _EXP[sym]


def wall_row(od, sym: str, spot: float, day: date, ts: datetime) -> dict | None:  # noqa: ANN001
    from trading_intel.clients.optionsdata import contracts, strike_gamma

    exp = front_expiry(od, sym, day)
    if not exp or not spot:
        return None
    rows = od.chain(sym, exp, spot * 0.99, spot * 1.01)
    gmap = strike_gamma(rows)
    near = contracts(rows)
    if not near:
        rows = od.chain(sym, exp, spot * 0.97, spot * 1.03)
        near = contracts(rows)
        gmap = gmap or strike_gamma(rows)
    cw, pw = WR.pick_walls(gmap, spot)
    out = {"day": day, "ts": ts, "symbol": sym, "expiry": exp, "spot": spot}
    if near:
        atm_k = min({c["strike"] for c in near.values()}, key=lambda k: abs(k - spot))
        atm = [c for c in near.values() if c["strike"] == atm_k]
        ivs = [c["iv"] for c in atm if c.get("iv")]
        out.update(atm_k=atm_k, atm_iv=sum(ivs) / len(ivs) if ivs else None,
                   atm_iid_c=next((c["iid"] for c in atm if c["right"] == "C"), None),
                   atm_iid_p=next((c["iid"] for c in atm if c["right"] == "P"), None))
    for side, wall, right in (("cw", cw, "C"), ("pw", pw, "P")):
        if not wall:
            continue
        k, g = wall
        got = contracts(od.chain(sym, exp, k, k))
        c = next((x for x in got.values() if x["right"] == right and abs(x["strike"] - k) < 1e-6), None)
        out.update({f"{side}_k": k, f"{side}_gex": g})
        if c:
            out.update({f"{side}_iv": c.get("iv"), f"{side}_mid": c.get("mid"), f"{side}_bid": c.get("bid"),
                        f"{side}_ask": c.get("ask"), f"{side}_vol": c.get("volume"), f"{side}_iid": c.get("iid")})
    return out


# ── storage / output ───────────────────────────────────────────────────
def save_events(session, day: date, ts: datetime, sym: str, evs: list[dict]) -> None:  # noqa: ANN001
    from trading_intel.equity import store
    from trading_intel.memory.models_daytrade import DtEvent

    rows = [{"day": day, "ts": ts, "symbol": sym, "kind": e["kind"], "side": e["side"], "price": e["price"],
             "level": e["level"], "relvol": e["relvol"], "detail": (e.get("detail") or "")[:200],
             "ingested_at": now_et()} for e in evs]
    if rows:
        store.upsert(session, DtEvent, rows, ["day", "symbol", "kind", "ts"])


def save_wall(session, row: dict) -> None:  # noqa: ANN001
    from trading_intel.equity import store
    from trading_intel.memory.models_daytrade import WallRead

    store.upsert(session, WallRead, [{**row, "ingested_at": now_et()}], ["symbol", "ts", "expiry"])


def telegram(settings, lines: list[str]) -> None:  # noqa: ANN001
    if not lines:
        return
    try:
        from trading_intel.clients.telegram import TelegramClient

        TelegramClient(settings).send_message("<b>Day trade</b>\n" + "\n".join(lines[:25]))
    except Exception:  # noqa: BLE001
        pass


def page(day: date, ts: datetime, names: list[str], why: dict, states: dict, walls: dict, events: list) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = {"day": day.isoformat(), "ts": ts.isoformat(timespec="minutes"), "names": []}
    for s in names:
        st = states[s]
        w = walls.get(s) or {}
        data["names"].append({"symbol": s, "why": why.get(s), **{k: (v.isoformat() if isinstance(v, datetime) else v)
                              for k, v in st.last.items()},
                              "prev_high": st.prev_high, "prev_low": st.prev_low,
                              "or30": st.ranges.get("or30"), "cw_k": w.get("cw_k"), "cw_read": w.get("cw_read"),
                              "pw_k": w.get("pw_k"), "pw_read": w.get("pw_read"), "atm_iv": w.get("atm_iv")})
    data["events"] = events[-60:]
    tmp = OUT_DIR / "latest.json.tmp"
    tmp.write_text(json.dumps(data, default=str))
    os.replace(tmp, OUT_DIR / "latest.json")

    def f(x, nd=2):  # noqa: ANN001, ANN202
        return "" if x is None else f"{x:,.{nd}f}"

    trs = []
    for n in data["names"]:
        px, hi, lo = n.get("price"), n.get("hi"), n.get("lo")
        tag = ""
        if px and n.get("prev_high") and px > n["prev_high"]:
            tag = "above PDH"
        elif px and n.get("prev_low") and px < n["prev_low"]:
            tag = "below PDL"
        o = n.get("or30")
        orr = f"{f(o[1])}-{f(o[0])}" if o else ""
        trs.append(f"<tr><td><b>{html.escape(n['symbol'])}</b><br><small>{html.escape(n.get('why') or '')}</small></td>"
                   f"<td>{f(px)}</td><td>{f(lo)} / {f(hi)}</td><td>{orr}</td><td>{f(n.get('prev_low'))} / "
                   f"{f(n.get('prev_high'))}</td><td>{tag}</td><td>{f(n.get('relvol'), 1)}</td>"
                   f"<td>{f(n.get('pw_k'))} {n.get('pw_read') or ''}</td><td>{f(n.get('cw_k'))} {n.get('cw_read') or ''}</td></tr>")
    evs = "".join(f"<li>{html.escape(str(e.get('ts', ''))[11:16])} <b>{html.escape(e['symbol'])}</b> "
                  f"{html.escape(e['kind'])} {html.escape(e.get('detail') or '')}</li>" for e in reversed(data["events"]))
    PAGE.write_text(f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width">
<meta http-equiv=refresh content=60><title>Day trade {day}</title><style>body{{font:14px system-ui;margin:8px;background:#111;color:#ddd}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #333;padding:4px;text-align:right}}td:first-child,th:first-child{{text-align:left}}
small{{color:#888}}li{{margin:2px 0}}</style></head><body><h3>Day trade - {data['ts']} ET</h3>
<table><tr><th>Name</th><th>Last</th><th>Day low / high</th><th>30-min range</th><th>Yday low / high</th><th></th>
<th>Vol pace</th><th>Put wall</th><th>Call wall</th></tr>{''.join(trs)}</table>
<h4>Events</h4><ul>{evs}</ul><p><small>Vol pace = day volume vs the 20-day average at this time of day. Wall read:
hold = price at the wall, same strike 3 reads, wall-strike IV falling vs ATM; test = price at the wall with the wall
IV rising vs ATM; near = at a stable wall, IV flat. Descriptions, not signals.</small></p></body></html>""")


def main(argv: list[str] | None = None) -> int:
    from trading_intel.clients.cvforge import CVForgeClient
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.timeutils import is_trading_session

    ap = argparse.ArgumentParser(prog="daytrade_live")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--names", default="")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--no-walls", action="store_true")
    a = ap.parse_args(argv)
    settings = get_settings()
    day = now_et().date()
    if not a.once and not is_trading_session(day):
        print("daytrade_live: not a trading session")
        return 0
    cv = CVForgeClient(settings, timeout=30.0)
    od = None
    if not a.no_walls:
        try:
            from trading_intel.clients.optionsdata import OptionsDataClient

            od = OptionsDataClient(settings)
        except Exception as exc:  # noqa: BLE001
            print(f"daytrade_live: wall read off ({exc})")
    SF = make_session_factory(settings)
    with SF() as s:
        names, why = trading_list(s, day, [x.strip().upper() for x in a.names.split(",") if x.strip()])
        states = load_states(s, names, day)
    print(f"daytrade_live: {len(names)} names: {', '.join(names)}", flush=True)
    walls: dict[str, dict] = {}
    whist: dict[str, list[dict]] = {}
    events: list[dict] = []
    while True:
        ts = now_et()
        if not a.once and ts.time() < TR.OPEN:
            _time.sleep(20)
            continue
        q = quotes(cv, names, day)
        if not q:
            print(f"{ts:%H:%M} no quotes for any name", flush=True)
        alerts: list[str] = []
        with SF() as s:
            for sym, row in q.items():
                evs = TR.on_quote(states[sym], row, ts)
                if evs:
                    save_events(s, day, ts, sym, evs)
                    for e in evs:
                        events.append({"ts": ts.isoformat(), "symbol": sym, **e})
                        if e["kind"] in ALERT_KINDS:
                            alerts.append(f"{sym} {e['kind']} {e['price']:g} - {e.get('detail', '')}")
            mins = int((ts - datetime.combine(day, TR.OPEN)).total_seconds() // 60)
            if od is not None and (a.once or (ts.time() >= time(9, 45) and mins % WALL_EVERY == 0)):
                for sym in names:
                    spot = (states[sym].last or {}).get("price")
                    try:
                        row = wall_row(od, sym, spot, day, ts)
                    except Exception as exc:  # noqa: BLE001
                        print(f"wall {sym}: {str(exc)[:120]}", flush=True)
                        continue
                    if not row:
                        continue
                    h = whist.setdefault(sym, [])
                    prev = walls.get(sym) or {}
                    row["cw_read"] = WR.read("cw", row, h)
                    row["pw_read"] = WR.read("pw", row, h)
                    h.append(row)
                    walls[sym] = row
                    save_wall(s, row)
                    for side, label in (("cw", "call wall"), ("pw", "put wall")):
                        r = row.get(f"{side}_read")
                        if r in ("hold", "test") and prev.get(f"{side}_read") != r:
                            kind = f"wall_{r}"
                            e = {"kind": kind, "side": (-1 if side == "cw" else 1) if r == "hold" else 0,
                                 "price": spot, "level": row.get(f"{side}_k"), "relvol": states[sym].last.get("relvol"),
                                 "detail": f"{label} {row.get(f'{side}_k'):g} {r}"}
                            save_events(s, day, ts, sym, [e])
                            events.append({"ts": ts.isoformat(), "symbol": sym, **e})
                            alerts.append(f"{sym} {label} {row.get(f'{side}_k'):g}: {r}")
        page(day, ts, names, why, states, walls, events)
        if not a.no_telegram:
            telegram(settings, alerts)
        if a.once or ts.time() >= END:
            break
        _time.sleep(max(5.0, 60 - datetime.now().second))
    print(f"daytrade_live: done {len(events)} events", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
