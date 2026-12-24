"""Story read (2026-12-18, Mithil: "we know what's happening but interpretation is missing ... combine bit technical
n simple read ... I want this kind of interpretation of data for almost all report. Discord post going forward").

Turns the day's numbers into a short plain story: what happened -> what's behind it -> why it matters -> vol ->
the key line -> what to watch next. Every sentence comes from a fixed rule below (no AI, no paid model), so the same
numbers always give the same words and each rule can be graded later.

    compose(inp)            pure: inputs dict -> {"title", "parts": [{"k", "text"}], "watch": [...], "text"}
    collect(session, ...)   reads the inputs we already store (prices, VIX, RV/IV, spot-vol beta, the position
                            book's biggest dealer-short line, the house flip) + today's 0DTE flow from live.json

Posted by the one_read job's evening run (19:05 ET) to Discord ("internal" channel) and shown at the top of the
Read tab. Descriptor, not a trade signal (rule 4).
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

MARGIN = 1.03       # buy vs sell must differ by 3%+ before we call a side
FLAT_PCT = 0.30     # |move| under 0.3% = quiet day


def _f(x: Any) -> float | None:  # noqa: ANN401
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _k(n: float | None) -> str:
    """1,296,174 -> 1.30M; 32,350 -> 32k."""
    if n is None:
        return "?"
    a = abs(n)
    if a >= 1e6:
        return f"{n / 1e6:.2f}M"
    if a >= 1e3:
        return f"{n / 1e3:.0f}k"
    return f"{n:.0f}"


def _p(x: float | None) -> str:
    return "?" if x is None else f"{x:,.0f}"


# ===================================================================== pure composer
def flow_case(chg_pct: float | None, f: dict[str, Any]) -> str:
    """Which story today's 0DTE flow tells: hedge_unwind / real_demand / fear / calm_drop / even / quiet / none."""
    cb, cs, pb, ps = (_f(f.get(k)) for k in ("calls_bought", "calls_sold", "puts_bought", "puts_sold"))
    if chg_pct is None:
        return "none"
    if abs(chg_pct) < FLAT_PCT:
        return "quiet"
    if None in (cb, cs, pb, ps):
        return "none"
    if chg_pct > 0:
        if cb > cs * MARGIN:
            return "real_demand"
        if cs > cb * MARGIN and ps > pb * MARGIN:
            return "hedge_unwind"
        return "even"
    if pb > ps * MARGIN:
        return "fear"
    if ps > pb * MARGIN:
        return "calm_drop"
    return "even"


def vix_lows(series: list[float]) -> tuple[float, float, float] | None:
    """Lows of three 7-session blocks, oldest first (needs 21 values, newest last)."""
    s = [v for v in series if v is not None]
    if len(s) < 21:
        return None
    s = s[-21:]
    return min(s[0:7]), min(s[7:14]), min(s[14:21])


def compose(inp: dict[str, Any]) -> dict[str, Any]:
    close, prev, prev2 = _f(inp.get("close")), _f(inp.get("prev_close")), _f(inp.get("prev2_close"))
    vix, vix_prev = _f(inp.get("vix")), _f(inp.get("vix_prev"))
    vix_hist = [_f(v) for v in (inp.get("vix_hist") or [])]          # oldest first, excludes today
    flow = inp.get("flow") or {}
    parts: list[dict[str, str]] = []
    watch: list[str] = []
    if close is None or prev is None:
        return {"title": "No story today", "parts": [], "watch": [],
                "text": "No story today: the close is missing.", "case": "none"}

    chg = (close / prev - 1) * 100
    up = chg > 0
    # ---------------- what happened
    s = f"SPX {'up' if up else 'down'} {abs(chg):.1f}% today to {_p(close)}."
    if prev2 and (prev / prev2 - 1) * chg > 0 and abs(chg) >= FLAT_PCT:
        two = (close / prev2 - 1) * 100
        s = f"SPX {'up' if up else 'down'} {abs(two):.1f}% in two days ({_p(prev2)} → {_p(close)})."
    if vix is not None and vix_prev is not None:
        s += f" VIX {vix_prev:.1f} → {vix:.1f}."
    parts.append({"k": "What happened", "text": s})

    # ---------------- what's behind it
    case = flow_case(chg, flow)
    cb, cs, pb, ps = (_f(flow.get(k)) for k in ("calls_bought", "calls_sold", "puts_bought", "puts_sold"))
    behind = {
        "hedge_unwind": (f"Not new buyers. In today's same-day options, more calls were sold than bought ({_k(cs)} vs "
                         f"{_k(cb)}) and more puts were sold than bought ({_k(ps)} vs {_k(pb)}). People are dropping "
                         "their protection, and the dealers who sold it are buying back their hedges. That lifts the "
                         "index without fresh demand."),
        "real_demand": f"Real buyers. More calls were bought than sold ({_k(cb)} vs {_k(cs)}): new money is betting on higher.",
        "fear": f"Fear is real. More puts were bought than sold ({_k(pb)} vs {_k(ps)}): people are paying for protection into the drop.",
        "calm_drop": (f"Selling without panic. More puts were sold than bought ({_k(ps)} vs {_k(pb)}): nobody is "
                      "rushing for protection."),
        "even": "Options buying and selling were about even: no big new bets either way.",
        "quiet": "A quiet day: not much to read from the options.",
        "none": "Today's options flow isn't in, so no read on who pushed the move.",
    }[case]
    parts.append({"k": "What's behind it", "text": behind})
    matters = {
        "hedge_unwind": ("A rally built on hedges coming off can stall once the unwinding is done, because there's "
                         "no big call buying behind it."),
        "real_demand": "With real buyers behind it, dips are more likely to get bought.",
        "fear": "Drops with heavy put buying often end when that fear peaks. Watch for puts being sold again.",
        "calm_drop": ("A drop where nobody buys protection usually means hedging pressure is easing, so it can be "
                      "near a turn. If VIX lows keep rising at the same time, don't trust that calm."),
    }.get(case)
    if matters:
        parts.append({"k": "Why it matters", "text": matters})

    # ---------------- vol
    vl: list[str] = []
    lows = vix_lows(vix_hist)
    recent_low = min([v for v in vix_hist[-20:] if v is not None], default=None)
    if vix is not None and recent_low is not None and vix < recent_low:
        vl.append(f"VIX {vix:.1f} broke below its recent lows (~{recent_low:.1f}): fear is gone for now.")
    elif lows and lows[1] - lows[0] >= 1 and lows[2] - lows[1] >= 1:
        vl.append(f"VIX lows keep rising ({lows[0]:.1f} → {lows[1]:.1f} → {lows[2]:.1f}): a floor under fear is forming.")
    if up and vix is not None and vix_prev and vix / vix_prev - 1 <= -0.10:
        vl.append(f"Fear fades fast on bounces: VIX fell {abs(vix / vix_prev - 1) * 100:.0f}% today.")
    rv, iv = _f(inp.get("rv20")), _f(inp.get("iv1m"))
    if rv is not None and iv is not None:
        if rv - iv >= 3:
            vl.append(f"The market is moving more ({rv:.0f}%) than options price ({iv:.0f}%): options are cheap against real moves.")
        elif iv - rv >= 3:
            vl.append(f"Options price more movement ({iv:.0f}%) than we're getting ({rv:.0f}%): calm days pay option sellers.")
    b_now, b_then = _f(inp.get("beta_now")), _f(inp.get("beta_then"))
    if b_now is not None and b_then is not None and b_then < 0 and b_now < 0 and abs(b_now) < 0.8 * abs(b_then):
        vl.append(f"Vol reacts less to drops than a month ago (beta {b_then:.1f} → {b_now:.1f}).")
    if vl:
        parts.append({"k": "Vol", "text": " ".join(vl[:3])})

    # ---------------- key line (biggest dealer-short line near price)
    ln = inp.get("line") or {}
    k, cp = _f(ln.get("strike")), ln.get("cp")
    if k and cp in ("P", "C"):
        size = _k(_f(ln.get("customer_position")))
        exp = str(ln.get("expiry") or "")[:10]
        try:
            when = datetime.strptime(exp, "%Y-%m-%d").strftime("%b %d")
        except ValueError:
            when = exp
        above = close > k
        kind = "put" if cp == "P" else "call"
        if cp == "P":
            effect = ("Above it, that put loses value every day and dealers keep buying back futures: support into "
                      f"{when}." if above else
                      f"Below it, dealers have to sell more futures as {when} gets closer: a headwind.")
        else:
            effect = ("Above it, dealers have to buy more futures as " f"{when} gets closer: fuel for the move." if above
                      else f"Below it, that call loses value and dealers sell back their hedges: a lid into {when}.")
        parts.append({"k": f"Key line: {_p(k)}", "text": (f"Customers hold about {size} of the {when} {_p(k)} {kind}, the biggest "
                                                          f"dealer risk near price. SPX closed {'above' if above else 'below'} it. {effect}")})
        watch.append(f"{_p(k)}: a close {'back under' if above else 'over'} it flips dealers to "
                     f"{'selling' if (cp == 'P') == above else 'buying'}.")

    # ---------------- house flip
    flip = _f(inp.get("flip"))
    if flip:
        if close >= flip:
            parts.append({"k": "Dealers", "text": f"Price is over the gamma flip ({_p(flip)}): dealers calm moves down here."})
        else:
            parts.append({"k": "Dealers", "text": f"Price is under the gamma flip ({_p(flip)}): dealers add to moves until it's back over."})

    # ---------------- what to watch
    if vix is not None:
        if recent_low is not None and vix < recent_low:
            watch.insert(0, f"VIX near {vix:.0f}: if it holds, fear is really gone. Back over {max(20.0, vix + 3):.0f} on a "
                            "small dip means protection went back on fast.")
        else:
            watch.insert(0, f"VIX {vix:.1f}: a jump of 3+ points on a small dip means fear is coming back.")
    if case in ("hedge_unwind", "even") and up:
        watch.append("Call buying on up days. If it shows up, the rally has real demand. If not, expect it to stall.")
    elif case == "real_demand":
        watch.append("Whether calls keep getting bought on the next push higher.")
    elif case == "fear":
        watch.append("Puts being sold again after the drop: that's fear peaking, and a bounce is near.")
    elif case == "calm_drop":
        watch.append("A sudden jump in put buying: that would turn a calm drop into a real one.")

    bwl = inp.get("bottom_watch")
    if bwl:  # 2026-12-19 SPX bottom watch status (strategies/bottom_watch.py), every night it is stored
        parts.append({"k": "Bottom watch", "text": bwl})

    title = {"hedge_unwind": "Rally on hedges coming off, not new buyers",
             "real_demand": "Rally with real buyers",
             "fear": "Drop with real fear",
             "calm_drop": "Drop without panic",
             "even": "Move without a clear push",
             "quiet": "Quiet day",
             "none": "Day recap"}[case]
    day = str(inp.get("day") or "")
    lines = [f"**SPX story · {day}: {title}**"]
    lines += [f"**{p['k']}:** {p['text']}" for p in parts]
    if watch:
        lines.append("**Watch next:**\n" + "\n".join(f"{i}. {w}" for i, w in enumerate(watch[:4], 1)))
    lines.append("_A read on what the data means, not a trade call._")
    return {"title": title, "case": case, "parts": parts, "watch": watch[:4], "text": "\n\n".join(lines)}


# ===================================================================== inputs (impure)
def key_line(big: dict[str, Any] | None, close: float | None) -> dict[str, Any] | None:
    """The biggest dealer-short line within 4% of price (the whale line), else the biggest one."""
    lines = (big or {}).get("lines") or []
    if not lines:
        return None
    if close:
        near = [x for x in lines if x.get("strike") and abs(float(x["strike"]) / close - 1) <= 0.04]
        if near:
            return min(near, key=lambda x: x.get("dealer_gamma_usd_1pct") or 0)
    return lines[0]


def live_flow(data_dir: Path, day: date) -> dict[str, Any]:
    """Today's SPX 0DTE flow from the cockpit's live.json (only when the file is from today)."""
    from trading_intel.mcp.cockpit_live import summarize_live

    p = data_dir / "live.json"
    if not p.exists():
        return {}
    live = json.loads(p.read_text(encoding="utf-8"))
    if not str(live.get("ts") or "").startswith(day.isoformat()):
        return {}
    s = summarize_live(live, "SPX")
    if not s.get("found"):
        return {}
    return {"flow": s.get("flow_0dte") or {}, "spot": s.get("spot"), "open": s.get("open"), "vix": s.get("vix")}


def collect(session: Any, day: date, data_dir: Path, house: dict | None = None) -> dict[str, Any]:  # noqa: ANN401
    from trading_intel.market.prices import price
    from trading_intel.mcp import extra_tools as et
    from trading_intel.mcp import vol_tools as vt
    from trading_intel.positions.lines import big_lines

    def safe(fn: Any, default: Any = None) -> Any:  # noqa: ANN401
        try:
            return fn()
        except Exception:  # noqa: BLE001 - a missing piece just drops its sentence
            return default

    lv = safe(lambda: live_flow(data_dir, day), {}) or {}
    tc = safe(lambda: price(session, "SPX", "todays_close", day=day), {}) or {}
    lc = safe(lambda: price(session, "SPX", "last_close", day=day), {}) or {}
    close = _f(tc.get("value"))      # 2026-12-23: the one close; the live file's last pull is not a close
    prev = _f(lc.get("value"))
    prev2 = None
    if lc.get("at"):
        p2 = safe(lambda: price(session, "SPX", "last_close", day=lc["at"]), {}) or {}
        prev2 = _f(p2.get("value"))
    vx = (safe(lambda: et.get_vix(session, days=30), {}) or {}).get("rows") or []
    vrows = [r for r in vx if r.get("vix") is not None]
    today_v = [r for r in vrows if str(r.get("date"))[:10] == day.isoformat()]
    hist = [r["vix"] for r in vrows if str(r.get("date"))[:10] < day.isoformat()]
    vix = (today_v[-1]["vix"] if today_v else None) or _f(lv.get("vix"))
    box = safe(lambda: vt.get_rv_iv_box(session, days=10), {}) or {}
    beta = safe(lambda: vt.get_spot_vol_beta(session, window=21, days=30), {}) or {}
    bser = [x.get("beta") for x in (beta.get("series") or []) if x.get("beta") is not None]
    big = safe(lambda: big_lines(session, symbol="SPX", top=8))
    rv, iv = _f(box.get("rv20")), _f(box.get("iv_1m"))
    return {
        "day": day.isoformat(), "close": close, "prev_close": prev, "prev2_close": prev2,
        "vix": vix, "vix_prev": hist[-1] if hist else None, "vix_hist": hist,
        "flow": lv.get("flow") or {},
        "rv20": rv * 100 if rv is not None and rv < 3 else rv, "iv1m": iv * 100 if iv is not None and iv < 3 else iv,
        "beta_now": bser[-1] if bser else None, "beta_then": bser[0] if len(bser) >= 15 else None,
        "line": key_line(big, close), "flip": (house or {}).get("flip"),
        "bottom_watch": safe(lambda: bottom_watch_line(session, day)),
    }


def bottom_watch_line(session: Any, day: date) -> str | None:  # noqa: ANN401
    """The newest SPX bottom watch status (signals BOTTOM_WATCH) for this session or the one before."""
    from datetime import time, timedelta

    from sqlalchemy import select

    from trading_intel.memory.models import Signal
    from trading_intel.strategies import bottom_watch as bw

    row = session.execute(select(Signal).where(Signal.signal_type == bw.SIGNAL, Signal.symbol == "SPX",
                                               Signal.ts <= datetime.combine(day, time(23, 59)))
                          .order_by(Signal.ts.desc()).limit(1)).scalar_one_or_none()
    if row is None or not row.payload or row.ts.date() < day - timedelta(days=4):
        return None
    line = bw.story_line(row.payload)
    if line and row.ts.date() != day:      # 12/22 posted "now 7,349" (12/21's close) as if it were that evening's
        line += f" (as of the {row.ts:%m/%d} close, tonight's update is not in)"
    return line
