"""SPX bottom watch - created 2026-12-19 (Mithil 12/19: Lakha's tell + VVIX + "watch, then wait while it keeps
firing, then buy on a technical turn"; "yes" to build it with the Discord cards).

The tell (one week, tested 2019-05 -> 2026-12, doc claude/lakha-fixed-strike-skew-test-20261219.md):
    FIRE  = SPX 5-day return in its bottom 25% (<= R5_Q25) and VIX up over 5 days,
            but 30-day fixed-strike IV NOT up (<= 0) and 25d-put-minus-ATM skew NOT up (<= 0) over the same 5 days.
            Plain words: fear is up, but option prices stop confirming the drop - sellers are running out of steam.
    VVIX  = shown as a confirmer (not part of the fire): not climbing over 5 days, or 5%+ off its 10-day high.

Steps (each night, rebuilt from the window - no stored state):
    WATCH  first fire                          -> start watching
    WAIT   it fires again                      -> the drop isn't done, don't buy yet
    BUY    close above its 5-day average or above the highest close of the 3 days before, within 20 sessions of
           the last fire (a fire day never buys)
    CUT    in a trade and it fires again       -> get out (the new fire starts a new watch)
    DONE   20 sessions after the buy           -> trade over
    EXPIRE 20 sessions after the last fire with no buy

Pure maths + the one signals-table writer (rule 4: only strategies/ write signals).
"""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

SIGNAL = "BOTTOM_WATCH"
R5_Q25 = -0.0093          # bottom-25% 5-day SPX return over the test sample (2019-05-07 -> 2026-12-18, 1,903 days)
VVIX_OFF_HIGH = 0.95
WATCH_DAYS = 20
HOLD_DAYS = 20
CHART_DAYS = 32
# These exact steps replayed over the test history (2019-05 -> 2026-12-18; exit = 20 sessions or the cut): what the
# card quotes. Above / below = SPX vs its 200-day average on the buy day. Hold-any-20-days baseline +1.1%.
RECORD = {"years": "2019-2026", "trades": 27, "avg": 2.3, "up": 63, "worst": -9.9, "base_f20": 1.1,
          "above": {"trades": 10, "avg": 4.1, "up": 90, "worst": -2.7},
          "below": {"trades": 17, "avg": 1.3, "up": 47, "worst": -9.9}}


def _pct(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None or b == 0 else a / b - 1


def features(days: list[date], close: dict[date, float], vix: dict[date, float], vvix: dict[date, float],
             cm: dict[date, dict[str, Any]], fs5: dict[date, float | None]) -> list[dict[str, Any]]:
    """One row per session (oldest first) with the 5-day changes, the fire flag and the buy trigger."""
    out: list[dict[str, Any]] = []
    for i, d in enumerate(days):
        row: dict[str, Any] = {"day": d, "close": close.get(d), "vix": vix.get(d), "vvix": vvix.get(d),
                               "fire": False, "trigger": False}
        c = cm.get(d) or {}
        row["skew"] = (c["p25"] - c["atm"]) if c.get("p25") is not None and c.get("atm") is not None else None
        row["rr"] = (c["p25"] - c["c25"]) if c.get("p25") is not None and c.get("c25") is not None else None
        if i >= 5:
            d5 = days[i - 5]
            row["r5"] = _pct(close.get(d), close.get(d5))
            row["dvix5"] = (vix[d] - vix[d5]) if d in vix and d5 in vix else None
            prev = out[i - 5]
            row["dskew5"] = (row["skew"] - prev["skew"]) if row["skew"] is not None and prev["skew"] is not None \
                else None
            row["fs5"] = fs5.get(d)
            dv = (vvix[d] - vvix[d5]) if d in vvix and d5 in vvix else None
            hi10 = max((vvix[x] for x in days[max(0, i - 9):i + 1] if x in vvix), default=None)
            row["dvvix5"], row["vvix_hi10"] = dv, hi10
            row["vvix_ok"] = (dv is not None and dv <= 0) or (hi10 is not None and d in vvix
                                                              and vvix[d] <= VVIX_OFF_HIGH * hi10)
            vals = (row["r5"], row["dvix5"], row["fs5"], row["dskew5"])
            row["fire"] = None not in vals and row["r5"] <= R5_Q25 and row["dvix5"] > 0 and row["fs5"] <= 0 \
                and row["dskew5"] <= 0
        if i >= 5 and close.get(d) is not None:
            last5 = [close.get(x) for x in days[i - 4:i + 1]]
            prior3 = [close.get(x) for x in days[i - 3:i]]
            avg5 = sum(last5) / 5 if None not in last5 else None
            hi3 = max(prior3) if None not in prior3 else None
            row["avg5"], row["hi3"] = avg5, hi3
            row["trigger"] = (avg5 is not None and close[d] > avg5) or (hi3 is not None and close[d] > hi3)
        out.append(row)
    return out


def walk(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Run the steps over the window. Returns the state at the last row, its event and the episode."""
    st: dict[str, Any] = {"state": "idle", "event": None, "fires": [], "entry": None, "result": None, "log": []}
    for i, r in enumerate(rows):
        ev = None
        if st["state"] == "trade":
            if r["fire"]:
                ev = "cut"
                st["result"] = _pct(r["close"], rows[st["entry"]]["close"])
                st.update(state="watch", fires=[i], entry=None)
            elif i - st["entry"] >= HOLD_DAYS:
                ev = "done"
                st["result"] = _pct(r["close"], rows[st["entry"]]["close"])
                st.update(state="idle", done_entry=st["entry"], entry=None)
        elif st["state"] in ("watch", "wait"):
            if r["fire"]:
                st["fires"].append(i)
                st["state"], ev = "wait", "wait"
            elif r["trigger"]:
                st.update(state="trade", entry=i, result=None)
                ev = "buy"
            elif i - st["fires"][-1] >= WATCH_DAYS:
                st["state"], ev = "idle", "expire"
        elif r["fire"]:
            st.update(state="watch", fires=[i], entry=None, result=None)
            ev = "watch"
        st["event"] = ev
        if ev:
            st["log"].append({"i": i, "event": ev, "result": st["result"] if ev in ("cut", "done") else None})
    return st


def payload(rows: list[dict[str, Any]], st: dict[str, Any], ma200: float | None) -> dict[str, Any]:
    """Everything the card, the Discord post and the story line need (JSON-safe)."""
    last = rows[-1]
    iso = lambda i: rows[i]["day"].isoformat()  # noqa: E731
    fires = [iso(i) for i in st["fires"]]
    entry = st.get("entry")
    out: dict[str, Any] = {
        "day": last["day"].isoformat(), "state": st["state"], "event": st["event"],
        "close": last["close"], "ma200": ma200,
        "below_200d": ma200 is not None and last["close"] is not None and last["close"] < ma200,
        "fires": fires,
        "entry": {"day": iso(entry), "close": rows[entry]["close"], "days_in": len(rows) - 1 - entry,
                  "pnl": _pct(last["close"], rows[entry]["close"])} if entry is not None else None,
        "result": st.get("result"),
        # 2026-12-21: every step in the replayed window, newest last (watch / wait / buy / cut / done / expire),
        # so pages can show how each bounce attempt ended (Rhodie-style log; read by market/regime_strip.py)
        "log": [{"day": iso(x["i"]), "event": x["event"], "close": rows[x["i"]]["close"], "result": x["result"]}
                for x in st.get("log") or []][-12:],
        "checks": {k: last.get(k) for k in ("r5", "dvix5", "fs5", "dskew5", "vvix", "vvix_hi10", "vvix_ok", "fire",
                                            "trigger", "avg5", "hi3")},
        "fire_checks": None, "record": RECORD,
        "chart": [{"day": r["day"].isoformat(), "close": r["close"], "fire": bool(r["fire"]),
                   "buy": entry is not None and i == entry} for i, r in enumerate(rows)][-CHART_DAYS:],
    }
    if st["fires"]:
        f = rows[st["fires"][-1]]
        out["fire_checks"] = {"day": f["day"].isoformat(),
                              **{k: f.get(k) for k in ("r5", "dvix5", "fs5", "dskew5", "vvix", "vvix_hi10",
                                                       "vvix_ok")}}
    out["headline"], out["status"] = words(out)
    return out


def _n(x: float | None, fmt: str = ",.0f") -> str:
    return "?" if x is None else format(x, fmt)


def _md(iso: str) -> str:
    return f"{int(iso[5:7])}/{iso[8:10]}"


def words(p: dict[str, Any]) -> tuple[str, str]:
    """(headline, one-line status) in plain words."""
    st, ev, fires, e = p["state"], p["event"], p["fires"], p["entry"]
    fd = ", ".join(_md(f) for f in fires)
    if ev == "watch":
        h, s = "Watch: sellers may be tiring.", f"Fired {_md(fires[-1])} at {_n(p['close'])}. Waiting for price to turn up."
    elif ev == "wait":
        h = "Wait: it fired again, the drop isn't done."
        s = f"Fired {fd}. Don't buy yet; buy on a close above the 5-day average or the 3-day high."
    elif ev == "buy":
        h, s = "Buy signal: sellers tired, price turned up.", f"Bought {_md(e['day'])} at {_n(e['close'])}. Cut if it fires again."
    elif ev == "cut":
        h = f"Cut: it fired again ({(p['result'] or 0) * 100:+.1f}%)."
        s = "Out of the trade; a new watch starts from today's fire."
    elif ev == "done":
        h, s = f"Trade done after {HOLD_DAYS} days: {(p['result'] or 0) * 100:+.1f}%.", "Back to idle."
    elif ev == "expire":
        h, s = "Watch over: no turn came.", "No buy within 20 sessions of the last fire."
    elif st == "trade":
        h = f"In trade, day {e['days_in']}: {e['pnl'] * 100:+.1f}%."
        s = f"Bought {_md(e['day'])} at {_n(e['close'])}, now {_n(p['close'])}. Cut if it fires again."
    elif st == "wait":
        h = "Wait: the drop isn't done."
        s = f"Fired {fd}. Don't buy yet; buy on a close above the 5-day average or the 3-day high."
    elif st == "watch":
        h, s = "Watching for a turn.", f"Fired {fd}. Buy on a close above the 5-day average or the 3-day high."
    else:
        h, s = "No bottom watch.", "The tell hasn't fired."
    if p["below_200d"] and p["state"] in ("watch", "wait", "trade"):
        s += f" SPX is below its 200-day ({_n(p['ma200'])}): keep size small."
    return h, s


def discord_text(p: dict[str, Any]) -> str:
    return (f"**SPX bottom watch · {_md(p['day'])}: {p['headline']}**\n{p['status']}\n"
            "_Tell: fear is up, but same-strike option prices and put skew stopped rising. A gauge, not a trade call._")


def story_line(p: dict[str, Any] | None) -> str | None:
    return None if not p else f"{p['headline']} {p['status']}"


def save_signal(session: Any, p: dict[str, Any]) -> Any:  # noqa: ANN401
    """One signals row per session (re-runs update it in place; keeps the 'posted' mark)."""
    from sqlalchemy import select

    from trading_intel.memory.models import Signal

    ts = datetime.combine(date.fromisoformat(p["day"]), time(18))
    row = session.execute(select(Signal).where(Signal.signal_type == SIGNAL, Signal.symbol == "SPX",
                                               Signal.ts == ts)).scalar_one_or_none()
    if row is None:
        row = Signal(ts=ts, symbol="SPX", signal_type=SIGNAL, payload=p, confidence=None)
        session.add(row)
    else:
        row.payload = {**p, "posted": (row.payload or {}).get("posted", False)}
    session.commit()
    return row


def mark_posted(session: Any, row: Any) -> None:  # noqa: ANN401
    row.payload = {**(row.payload or {}), "posted": True}
    session.commit()
