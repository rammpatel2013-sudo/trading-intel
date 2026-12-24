#!/usr/bin/env python
"""stock_feed.py - 2026-12-10, Claude for Mithil. The cockpit "Stock" tab's files + the flip-watch columns.

[stated] Mithil 12/10: "i want everything visible on cockpit, able to filter and see. for ex. lets say i want to see MU.
it should show me everything. and if possible use AI interpretation of all this knowledge" -> spec + simulation in
project doc claude/stock-tab-build-20261210.md (approved 11:27, "fine with this built"; 4H / Day / Week / Month added).

Writes, for the cockpit (http://192.168.1.211:8899, tab Stock):
  scripts/cvxmap/data/stock/index.json      the screener: every liquid name (5,000+ contracts a day, 50,000+ OI)
                                            + the watchlist, one row each, and the flip-watch record
  scripts/cvxmap/data/stock/<SYM>.json      one name's page: daily / weekly / monthly / 4-hour bars, walls + flip +
                                            OI build + skew + flow per session since 6/18, OI and gamma by strike
                                            (week / month / total), forward walls per expiry, auction / fib /
                                            stage / clouds, unusual contracts, earnings, the night's AI read
  scripts/cvxmap/data/stock.html            the page (copied from scripts/cvxmap/stock_page.html)
and on compass_daily (migration 0100, one row per name per session - hard rule 8):
  fw_drop / fw_skew / fw_calls / fw_n       the flip-watch checks for the session (watch-only: the 12/10 test found
                                            no edge, claude/skewflip-test-20261210.md)
  ai_read / ai_at / ai_model                written by --ai (local Ollama on the laptop; no paid AI, rule 7) - the
                                            files of the names read are patched in place

RUN (no new DSM task):
  DSM "TI compass late" 18:50  ... ; bash .../run_script.sh stock_feed           files + flip-watch columns
  DSM "TI letters_tag" 23:00   ... ; bash .../run_script.sh stock_feed --ai --no-h4   files again + the AI read
    python scripts/stock_feed.py --date 2026-12-09        one stored session
    python scripts/stock_feed.py --ai --symbols MU,NVDA   AI read for these names only
    python scripts/stock_feed.py --limit 50 --no-h4        dry run on the first 50 names (index keeps the rest)
Descriptors only (rule 4). Vendor calls: the 4-hour bars only (CVForge FMP passthrough, no Convex).

2026-12-10 v2 ([stated] "yes" to every stock with options data): universe = compass opt_oi on the day (~3,843 on
12/09) + the watchlist, each row flagged liq (the old 5k / 50k rule, 452 names; the page opens on liquid only).
Built in chunks of CHUNK names (bounded memory). 4-hour bars are incremental (names with bars on file fetch only
the last few days and merge; a failed fetch keeps them), rate-capped at H4_PER_MIN across the pool.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

DIR = Path(os.environ.get("STOCK_FEED_DIR") or HERE / "cvxmap" / "data" / "stock")   # env: dry runs elsewhere
PAGE_SRC = HERE / "cvxmap" / "stock_page.html"
HIST_FROM = date(2026, 6, 18)       # oi_chain_daily convex_eod starts here
LIQ_VOL, LIQ_OI = 5000, 50000       # same liquid rule as the 12/10 test (452 names on 12/09)
AI_MAX = 40                         # names read by the local model per night (~20-40 s each on the laptop)
H4_DAYS = 190                       # 4-hour bars kept (~6 months)
H4_PER_MIN = 300                    # CVForge calls a minute for the 4-hour bars (skew_history uses 450 of ~830)
CHUNK = 400                         # names read + written per pass (bounded memory on the NAS)

# flip-watch rule (12/10 test, claude/skewflip-test-20261210.md)
FW_DROP = -0.05      # price down 5%+ over 3 sessions
FW_SKEW_HI, FW_SKEW_LO = 0.90, 0.40   # skew rank >= 0.90 on one of the 3 sessions before, <= 0.40 today
FW_CALLS_X = 1.5     # call OI added >= 1.5x put OI added, and >= the name's own 80th percentile day (20 sessions)
OWN_RANK_MIN = 10    # own-rank fallback needs this many earlier skew readings (compass skew_rank needs 20)

# ledger tags shown next to every AI line / checklist row: (kind, label). kind -> colour on the page.
TAGS = {
    "flip": ("no", "no edge (12/10 test)"),
    "skewflip": ("no", "no edge (12/10 test)"),
    "calls": ("no", "no edge (12/10 test)"),
    "drop": ("no", "no edge on Mag7 (12/03 test)"),
    "rsi": ("no", "no edge on Mag7 (12/03 test)"),
    "dark": ("no", "no edge (dark-leg test)"),
    "unusual": ("wait", "picks on test"),
    "walls": ("wait", "on test"),
    "stage": ("none", "descriptor"),
    "value": ("none", "descriptor"),
    "earnings": ("none", "fact"),
    "iv": ("none", "not tested"),
    "flow": ("none", "not tested"),
}


# ---------------------------------------------------------------- pure helpers (tests/stock/test_stock_feed.py)
def fnum(x: object, n: int = 2) -> float | None:
    """Round to n places; None for missing / NaN / inf / non-numbers."""
    try:
        v = float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return round(v, n)


def clean(x: object) -> object:
    """JSON-safe copy: NaN / inf / NaT anywhere (dicts, lists) -> None. 2026-12-10: pandas gaps (close_vs_value,
    day_type, sa_stage, tc_setup) were written as bare NaN, which browsers refuse ("Unexpected token 'N'")."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (str, bool, int)) or x is None:
        return x
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else x
    try:
        return None if x != x else x  # numpy NaN, pd.NaT  # noqa: PLR0124
    except (TypeError, ValueError):  # pd.NA - default=str writes it as text
        return x


def dumps(obj: object) -> str:
    """The one writer for every Stock-tab JSON file (strict JSON: no NaN / Infinity tokens)."""
    return json.dumps(clean(obj), separators=(",", ":"), default=str, allow_nan=False)


def rsi(closes: Sequence[float], n: int = 14) -> float | None:
    """Wilder RSI of the last close; None with fewer than n+1 closes."""
    c = [float(x) for x in closes if x is not None]
    if len(c) < n + 1:
        return None
    d = [b - a for a, b in zip(c[:-1], c[1:])]
    up = [max(x, 0.0) for x in d]
    dn = [max(-x, 0.0) for x in d]
    au, ad = sum(up[:n]) / n, sum(dn[:n]) / n
    for i in range(n, len(d)):
        au = (au * (n - 1) + up[i]) / n
        ad = (ad * (n - 1) + dn[i]) / n
    return 100.0 if ad == 0 else 100.0 - 100.0 / (1.0 + au / ad)


def own_rank(history: Sequence[float | None], value: float | None, min_obs: int = OWN_RANK_MIN) -> float | None:
    """Share of earlier readings at or below ``value`` (0..1); None with too few readings."""
    h = [x for x in history if x is not None and math.isfinite(x)]
    if value is None or len(h) < min_obs:
        return None
    return sum(1 for x in h if x <= value) / len(h)


def quantile(xs: Sequence[float], q: float) -> float | None:
    """Linear-interpolated quantile (numpy default) of the non-missing values."""
    v = sorted(x for x in xs if x is not None and math.isfinite(x))
    if not v:
        return None
    pos = (len(v) - 1) * q
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def flip_checks(days: Sequence[dict]) -> list[dict]:
    """The three flip-watch checks per session for ONE name, oldest first.

    Each input dict: spot, coc (call OI change), poc (put OI change), skr (skew rank 0..1 or None).
    Returns dicts with drop / skew / calls (bool) and n (0-3), same length and order."""
    out = []
    for i, d in enumerate(days):
        spot = d.get("spot")
        p3 = days[i - 3].get("spot") if i >= 3 else None
        drop = bool(spot and p3 and spot / p3 - 1 <= FW_DROP)
        prior = [days[j].get("skr") for j in range(max(0, i - 3), i)]
        prior = [x for x in prior if x is not None]
        skr = d.get("skr")
        skew = bool(skr is not None and prior and skr <= FW_SKEW_LO and max(prior) >= FW_SKEW_HI)
        coc, poc = d.get("coc"), d.get("poc")
        past = [days[j].get("coc") for j in range(max(0, i - 20), i)]
        past = [x for x in past if x is not None]
        q80 = quantile(past, 0.8) if len(past) >= 10 else None
        calls = bool(coc is not None and coc > 0 and q80 is not None and coc >= q80
                     and coc / max(poc or 0, 1) >= FW_CALLS_X)
        out.append({"drop": drop, "skew": skew, "calls": calls, "n": int(drop) + int(skew) + int(calls)})
    return out


def score_fires(spots: Sequence[float | None], fired: Sequence[bool]) -> list[tuple[float | None, float | None]]:
    """1- and 5-session % move after each fired session (None when not yet known)."""
    out = []
    for i, f in enumerate(fired):
        if not f:
            continue
        s0 = spots[i]
        m1 = spots[i + 1] / s0 * 100 - 100 if s0 and i + 1 < len(spots) and spots[i + 1] else None
        m5 = spots[i + 5] / s0 * 100 - 100 if s0 and i + 5 < len(spots) and spots[i + 5] else None
        out.append((m1, m5))
    return out


def record(moves: Iterable[tuple[float | None, float | None]]) -> dict:
    """Count / average / share up of the scored fires."""
    mv = list(moves)
    m1 = [a for a, _ in mv if a is not None]
    m5 = [b for _, b in mv if b is not None]
    return {"n": len(mv), "n5": len(m5),
            "avg1": fnum(sum(m1) / len(m1), 2) if m1 else None,
            "avg5": fnum(sum(m5) / len(m5), 2) if m5 else None,
            "up5": fnum(sum(1 for x in m5 if x > 0) / len(m5) * 100, 0) if m5 else None}


def ai_facts(sym: str, scr: dict, det: dict) -> list[tuple[str, str]]:
    """Facts for the local model, each with the ledger key it must carry. Plain English, numbers only from our data."""
    from trading_intel.market.house_gamma import money

    f: list[tuple[str, str]] = []
    px, r1, r5 = scr.get("px"), scr.get("r1"), scr.get("r5")
    f.append(("value", f"{sym} closed at {px} ({r1:+.1f}% on the day, {r5:+.1f}% over 5 days)."
              if px is not None and r1 is not None and r5 is not None else f"{sym} closed at {px}."))
    t = det.get("tech") or {}
    if scr.get("st"):
        f.append(("stage", f"Weekly stage {scr['st']}; price that changes the stage {t.get('sa_next')}; "
                           f"strength vs SPY {t.get('sa_mrs')}%; above the 200-day: {scr.get('a200')}."))
    if scr.get("rsi") is not None:
        f.append(("rsi", f"Daily RSI {scr['rsi']:.0f}."))
    if t.get("close_vs_value") or t.get("vp_poc_3m"):
        f.append(("value", f"Last day closed {t.get('close_vs_value')} its value area (VAL {t.get('val')}, "
                           f"VAH {t.get('vah')}, POC {t.get('poc')}); 3-month POC {t.get('vp_poc_3m')}; "
                           f"nearest fib {t.get('tc_fib_near')} at {t.get('tc_fib_near_px')}."))
    rows = det.get("rows") or []
    if rows:
        r = rows[-1]
        f.append(("walls", f"Call wall {r[2]}, put wall {r[3]}, gamma flip {r[4]}; dealer gamma {money(scr.get('gx'))} per 1% move."))
        if r[5] is not None and r[6] is not None:
            f.append(("calls", f"Open interest change last session: calls {r[5]:+,.0f}, puts {r[6]:+,.0f}."))
    if scr.get("iv") is not None:
        f.append(("iv", f"30-day IV {scr['iv']}%, 30-day skew {scr.get('sk')} (puts minus calls, vol points)."))
    fw = scr.get("fw") or {}
    on = [k for k in ("drop", "skew", "calls") if fw.get(k)]
    if on:
        f.append(("flip", "Flip watch on: " + ", ".join({"drop": "price down 5%+ in 3 days",
                  "skew": "skew let go of puts", "calls": "calls building vs puts"}[k] for k in on) + "."))
    if scr.get("un"):
        f.append(("unusual", f"{scr['un']} unusual option contracts flagged on the last session"
                             f"{'; one is a PICK (short list)' if scr.get('pk') else ''}."))
    if scr.get("dk") is not None:
        f.append(("dark", f"Dark pool short ratio {scr['dk']} (z {scr.get('dkz')})."))
    if scr.get("cs") is not None:
        f.append(("flow", f"Calls were {scr['cs']}% of option premium on the last session."))
    if scr.get("ed") is not None:
        f.append(("earnings", f"Earnings in {scr['ed']} days."))
    return f


def ai_prompt(sym: str, facts: list[tuple[str, str]]) -> str:
    lines = "\n".join(f"{i + 1}. [{k}] {t}" for i, (k, t) in enumerate(facts))
    return (
        "You write a short stock read for a trader's dashboard. Use ONLY the numbered facts below - no outside "
        "knowledge, no news, no predictions, no advice, no buy/sell words. Write 3 to 5 lines in plain English, "
        "short sentences, most important first. Each line must start with the bracket key of the fact it mainly "
        "uses, e.g. [walls]. Copy numbers exactly.\n\n"
        f"Facts for {sym}:\n{lines}\n\nAnswer as JSON: {{\"lines\": [\"[key] text\", ...]}}"
    )


_KEY = re.compile(r"^\s*\[([a-z]+)\]\s*(.+)$")


def parse_ai(text: str, allowed: Iterable[str]) -> list[list[str]]:
    """The model's JSON -> [[text, kind, label], ...] with the ledger tag looked up (never the model's own)."""
    ok = set(allowed)
    try:
        obj = json.loads(text)
        raw = obj.get("lines") if isinstance(obj, dict) else obj
    except (ValueError, AttributeError):
        raw = [x for x in (text or "").splitlines() if x.strip()]
    out = []
    for x in raw or []:
        m = _KEY.match(str(x))
        if not m:
            continue
        key, body = m.group(1), m.group(2).strip()
        if key not in ok or key not in TAGS or not body:
            continue
        kind, label = TAGS[key]
        out.append([body[:400], kind, label])
        if len(out) == 5:
            break
    return out


def screen_filter_ai(screen: Sequence[dict], watch: Iterable[str], cap: int = AI_MAX) -> list[str]:
    """Tonight's AI list: watchlist first, then alerts (PICK, 2+ flip checks, 5%+ day), capped. 2026-12-11: MOD-like
    dropped as a trigger (100-500 a live day = noise), PICK is the unusual-flow trigger."""
    by = {x["s"]: x for x in screen}
    out = [s for s in watch if s in by]

    def alert(x: dict) -> float:
        return ((x.get("pk") and 4) or 0) + ((x.get("fwn") or 0) >= 2) * 2 \
            + (abs(x.get("r1") or 0) >= 5) * 1 + abs(x.get("r1") or 0) / 100

    rest = sorted((x for x in screen if x["s"] not in out and alert(x) >= 1), key=alert, reverse=True)
    out += [x["s"] for x in rest]
    return out[:cap]


# ---------------------------------------------------------------- DB
def _df(sess, sql: str, **params):  # noqa: ANN001, ANN202
    import pandas as pd
    from sqlalchemy import text

    res = sess.execute(text(sql), params)
    return pd.DataFrame(res.fetchall(), columns=list(res.keys()))


def latest_day(s) -> date:  # noqa: ANN001
    return _df(s, "SELECT max(date) d FROM compass_daily WHERE opt_oi IS NOT NULL").d.iloc[0]


def universe(s, day: date, watch: Sequence[str]) -> dict[str, bool]:  # noqa: ANN001
    """Every name with options data on the day (compass opt_oi) + the watchlist -> {symbol: liquid?}.

    2026-12-10 v2 ([stated] "yes" to every stock with options data, ~3,843 on 12/09): liquid = the old rule
    (5,000+ contracts a day over 20 sessions and 50,000+ open interest); the page starts on liquid only."""
    d = _df(s, "SELECT symbol, (opt_vol20 >= :v AND opt_oi >= :o) AS liq FROM compass_daily WHERE date = :d "
               "AND (opt_oi IS NOT NULL OR symbol = ANY(:w)) AND close IS NOT NULL",
            d=day, v=LIQ_VOL, o=LIQ_OI, w=list(watch))
    return {r.symbol: bool(r.liq) for r in d.sort_values("symbol").itertuples()}


def pick_names(uni: dict[str, bool], symbols: Sequence[str] | None = None, limit: int | None = None) -> list[str]:
    """--symbols / --limit for dry runs: the named ones (if in the universe), else the first N (liquid first)."""
    if symbols:
        want = [x.strip().upper() for x in symbols if x.strip()]
        return [x for x in want if x in uni]
    names = sorted(uni, key=lambda k: (not uni[k], k))
    return names[:limit] if limit else sorted(uni)


def chunks(xs: Sequence[str], n: int = CHUNK) -> list[list[str]]:
    return [list(xs[i:i + n]) for i in range(0, len(xs), n)]


class RateLimiter:
    """Spaces calls evenly at ``per_min`` across threads (CVForge key ~830/min: skew_history takes 450)."""

    def __init__(self, per_min: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        import threading

        self.gap = 60.0 / per_min
        self._next = 0.0
        self._lock = threading.Lock()
        self._clock, self._sleep = clock, sleep

    def wait(self) -> float:
        """Block until this caller's slot; returns the seconds slept."""
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self.gap
        d = slot - now
        if d > 0:
            self._sleep(d)
        return d


def h4_from(old: Sequence[list], day: date, days: int = H4_DAYS, overlap: int = 3) -> date:
    """First day to fetch: 3 days before the newest bar on file (re-checks the last bars), else the full window."""
    if old:
        try:
            return max(date.fromisoformat(str(old[-1][0])[:10]) - timedelta(days=overlap), day - timedelta(days=days))
        except ValueError:
            pass
    return day - timedelta(days=days)


def merge_h4(old: Sequence[list], new: Sequence[list], day: date, days: int = H4_DAYS) -> list:
    """Old + new 4-hour bars, one per timestamp (new wins), oldest first, only the last ``days``."""
    by = {str(b[0]): list(b) for b in old or []}
    by.update({str(b[0]): list(b) for b in new or []})
    lo = (day - timedelta(days=days)).isoformat()
    return [by[k] for k in sorted(by) if k[:10] >= lo]


def fetch_h4(settings, syms: Sequence[str], day: date, old: dict | None = None,  # noqa: ANN001
             limiter: RateLimiter | None = None) -> dict:
    """4-hour bars from FMP via CVForge, incremental: names with bars on file fetch only the last few days and
    merge; a failed fetch keeps the bars on file. Rate-capped (H4_PER_MIN) across the thread pool."""
    old = old or {}
    try:
        from trading_intel.clients.cvforge import CVForgeClient

        cv = CVForgeClient(settings, timeout=15)
    except Exception as exc:  # noqa: BLE001
        print(f"stock_feed.h4 SKIP: {exc}", flush=True)
        return {k: v for k, v in old.items() if v}
    lim = limiter or RateLimiter(H4_PER_MIN)

    def one(sym: str):  # noqa: ANN202
        prev = old.get(sym) or []
        lo = h4_from(prev, day).isoformat()
        try:
            lim.wait()
            d = cv.fmp("historical-chart/4hour", {"symbol": sym, "from": lo, "to": day.isoformat()})
            rows = [[x["date"][:16], fnum(x.get("open")), fnum(x.get("high")), fnum(x.get("low")),
                     fnum(x.get("close")), int(x.get("volume") or 0)] for x in (d or [])]
            return sym, merge_h4(prev, rows, day)
        except Exception:  # noqa: BLE001
            return sym, list(prev)

    out = {}
    with ThreadPoolExecutor(6) as ex:
        for sym, v in ex.map(one, syms):
            if v:
                out[sym] = v
    return out


def _old_h4(sym: str) -> list:
    """The 4-hour bars already on file (a --no-h4 run, or a name whose fetch failed tonight, keeps them)."""
    try:
        return json.loads((DIR / f"{sym}.json").read_text(encoding="utf-8")).get("h4") or []
    except (OSError, ValueError):
        return []


def _bars_json(df) -> list:  # noqa: ANN001
    return [[x.d.strftime("%Y-%m-%d"), fnum(x.o), fnum(x.h), fnum(x.l), fnum(x.c), int(x.v or 0)] for x in df.itertuples()]


HIST_COLS = ("symbol, date, close, ret1, ret5, iv30, skew25, skew_rank, skew25_60, dark_ratio, gex, gex_flip, ai_read, ai_at, "
             "ai_model, vn_near_oi, vn_z, vn_room")   # vn_*: 2026-12-19 near-dated vanna (trading_intel/greeks/vanna_near.py)
LAST_COLS = ("symbol, close, ret1, ret5, iv30, skew25, dark_ratio, dark_z, call_share, gex, gex_flip, "
             "auc_open, auc_high, auc_low, auc_close, vwap, poc, vah, val, ib_high, ib_low, day_type, open_vs_value, "
             "close_vs_value, poor_high, poor_low, vp_poc_3m, vp_val_3m, vp_vah_3m, vp_poc_1y, vp_val_1y, vp_vah_1y, "
             "tc_c512_d, tc_c3450_d, tc_c512_w, tc_c3450_w, tc_swing_hi, tc_swing_lo, tc_fib_pos, tc_fib_near, "
             "tc_fib_near_px, tc_setup, tc_above200, tc_atr14, tc_relvol, bb_pctb, sa_w, sa_d, sa_stage, sa_mrs, sa_next")


_ST = """SELECT c.symbol, c.strike,
         sum(oi) FILTER (WHERE cp='C' AND {dte}<=7) c_w, sum(oi) FILTER (WHERE cp='P' AND {dte}<=7) p_w,
         sum(gxoi) FILTER (WHERE cp='C' AND {dte}<=7) gc_w, sum(gxoi) FILTER (WHERE cp='P' AND {dte}<=7) gp_w,
         sum(oi) FILTER (WHERE cp='C' AND {dte}<=35) c_m, sum(oi) FILTER (WHERE cp='P' AND {dte}<=35) p_m,
         sum(gxoi) FILTER (WHERE cp='C' AND {dte}<=35) gc_m, sum(gxoi) FILTER (WHERE cp='P' AND {dte}<=35) gp_m,
         sum(oi) FILTER (WHERE cp='C') c_t, sum(oi) FILTER (WHERE cp='P') p_t,
         sum(gxoi) FILTER (WHERE cp='C') gc_t, sum(gxoi) FILTER (WHERE cp='P') gp_t FROM {src} GROUP BY 1, 2"""
# the walls of each expiry: SQL twin of greeks/wall_def.py (open interest only, call wall at or above the close, put wall at or
# below it, ties to the nearer strike), kept equal by tests/test_full_chain_walls.py
_FW = """SELECT symbol, expiry, cp, strike, g, n FROM (
         SELECT x.symbol, x.expiry, x.cp, x.strike, x.g, row_number() OVER (PARTITION BY x.symbol, x.expiry, x.cp
                ORDER BY x.g DESC NULLS LAST, abs(x.strike - p.close)) n
         FROM (SELECT c.symbol, c.expiry, c.cp, c.strike, sum(c.gxoi) g FROM {src} AND {dte} BETWEEN 0 AND 120 GROUP BY 1, 2, 3, 4) x
         JOIN compass_daily p ON p.symbol = x.symbol AND p.date = :day AND ((x.cp = 'C' AND x.strike >= p.close)
              OR (x.cp = 'P' AND x.strike <= p.close))) w WHERE n <= 2 ORDER BY symbol, expiry, cp, n"""


def one_wall_each(rows) -> list[tuple]:  # noqa: ANN001
    """The best strike per name, expiry and side from ``_FW``'s best two. Price exactly on a strike can put both walls on it: the
    side with more gamma keeps it, the other takes its next one, so the put wall is always below the call wall (wall_def rule 3)."""
    top: dict[tuple, list] = {}
    for sym, exp, cp, k, g, _n in rows:
        top.setdefault((sym, exp, cp), []).append((k, g or 0.0))
    out = []
    for (sym, exp, cp), best in top.items():
        other = top.get((sym, exp, "P" if cp == "C" else "C"))
        clash = other and other[0][0] == best[0][0]
        loses = clash and (other[0][1] > best[0][1] if cp == "C" else other[0][1] >= best[0][1])
        pick = best[1:2] if loses else best[:1]
        out += [(sym, exp, cp, k) for k, _ in pick]
    return out


def strike_books(s, syms: list[str], day: date):  # noqa: ANN001, ANN201
    """(open interest and gamma by strike for 7 days / 35 days / all, walls per expiry). 2026-12-23: a stock from its full
    closing chain, same rule as the index; SPY / QQQ, and a stock whose full chain is missing that day, from the evening pull."""
    import pandas as pd

    from trading_intel.chain_bank.closing import FULL_SQL, INDEX3, full_days

    d0 = datetime.combine(day, datetime.min.time())
    st, fw = [], []
    stamp = full_days(s, day)
    stocks = [x for x in syms if x not in INDEX3] if stamp else []
    if stocks:
        kw = {"syms": stocks, "full": stamp[0], "day": day}
        st.append(_df(s, _ST.format(dte="(c.expiry - CAST(:day AS date))", src=FULL_SQL), **kw))
        fw.append(_df(s, _FW.format(dte="(c.expiry - CAST(:day AS date))", src=FULL_SQL), **kw))
    done = set(st[0].symbol) if st and len(st[0]) else set()
    if rest := [x for x in syms if x not in done]:
        src = ("oi_chain_eod c WHERE c.ts >= :d0 AND c.ts < :d1 AND c.source = 'convex_eod' AND c.symbol = ANY(:syms) "
               "AND c.oi > 0")
        kw = {"syms": rest, "d0": d0, "d1": d0 + timedelta(days=1)}
        st.append(_df(s, _ST.format(dte="c.dte", src=src), **kw))
        fw.append(_df(s, _FW.format(dte="c.dte", src=src), **kw, day=day))
    keep = [[x for x in part if len(x)] or part[:1] for part in (st, fw)]
    fwd = pd.concat(keep[1], ignore_index=True)
    walls = pd.DataFrame(one_wall_each(fwd[["symbol", "expiry", "cp", "strike", "g", "n"]].itertuples(index=False)),
                         columns=["symbol", "expiry", "cp", "strike"])
    return pd.concat(keep[0], ignore_index=True), walls


def read_chunk(s, syms: list[str], day: date) -> dict:  # noqa: ANN001
    """Everything the page needs for one chunk of names, grouped by symbol."""
    import pandas as pd

    from trading_intel.flow import unusual_context as UC

    d0 = datetime.combine(day, datetime.min.time())     # range on ts keeps the (symbol, ts) index in play
    d1 = d0 + timedelta(days=1)
    comp = _df(s, f"SELECT {HIST_COLS} FROM compass_daily WHERE symbol = ANY(:syms) AND date >= :f AND date <= :d "
                  "ORDER BY symbol, date", syms=syms, f=HIST_FROM - timedelta(days=380), d=day)
    last = _df(s, f"SELECT {LAST_COLS} FROM compass_daily WHERE symbol = ANY(:syms) AND date = :d", syms=syms, d=day)
    ch = _df(s, """SELECT symbol, ts::date AS date, spot, call_wall, put_wall, call_oi_change,
                   put_oi_change, atm_iv_30d FROM oi_chain_daily WHERE source IN ('convex_eod', 'cvforge_bank')
                   AND symbol = ANY(:syms) AND ts >= :f AND ts < :d1""", syms=syms, f=datetime.combine(HIST_FROM, datetime.min.time()), d1=d1)
    fl = _df(s, """SELECT trade_date AS date, root AS symbol, call_notional, put_notional, buy_notional,
                   sell_notional FROM tas_daily_flow WHERE trade_date >= :f AND trade_date <= :d
                   AND root = ANY(:syms)""", syms=syms, f=HIST_FROM, d=day)
    uc = _df(s, f"""SELECT trade_date, symbol, expiry, strike, cp, lots, x_oi, premium_usd, informed, source,
                    move_1d, move_5d, otm_pct, dte, buy_lots, sell_lots, build,
                    CASE WHEN {UC.pick_sql()} THEN 1 ELSE 0 END AS pick
                    FROM tas_unusual_contract WHERE trade_date >= :f AND trade_date <= :d
                    AND symbol = ANY(:syms)""", syms=syms, f=HIST_FROM, d=day)
    ee = _df(s, "SELECT symbol, date FROM earnings_events WHERE symbol = ANY(:syms) AND date >= :f",
             syms=syms, f=HIST_FROM)
    bars = _df(s, """SELECT symbol, date AS d, open o, high h, low l, close c, volume v FROM equity_bars
                     WHERE symbol = ANY(:syms) AND date >= :f AND date <= :d ORDER BY symbol, date""",
               syms=syms, f=day - timedelta(days=440), d=day)
    agg = """SELECT symbol, max(date) d, (array_agg(open ORDER BY date))[1] o, max(high) h, min(low) l,
             (array_agg(close ORDER BY date DESC))[1] c, sum(volume) v FROM equity_bars
             WHERE symbol = ANY(:syms) AND date >= :f AND date <= :d
             GROUP BY symbol, date_trunc('{u}', date) ORDER BY 1, 2"""
    wk = _df(s, agg.format(u="week"), syms=syms, f=date(2021, 1, 1), d=day)
    mo = _df(s, agg.format(u="month"), syms=syms, f=date(2014, 1, 1), d=day)
    st, fw = strike_books(s, syms, day)
    for df, col in ((comp, "date"), (ch, "date"), (fl, "date"), (uc, "trade_date"), (ee, "date")):
        if len(df):
            df[col] = pd.to_datetime(df[col])
    ch = ch.drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    G = {k: dict(tuple(df.groupby("symbol"))) if len(df) else {}
         for k, df in (("comp", comp), ("ch", ch), ("fl", fl), ("uc", uc), ("ee", ee), ("bars", bars),
                       ("wk", wk), ("mo", mo), ("st", st), ("fw", fw))}
    try:        # 2026-12-21: GEX + dark pool chart
        from trading_intel.market import gex_dark

        G["gd"] = gex_dark.load(s, syms, day)
    except Exception as exc:  # noqa: BLE001 - the page builds without that chart
        s.rollback()
        G["gd"] = {}
        print("stock_feed.gex_dark_failed", str(exc)[:200], flush=True)
    G["last"] = {r.symbol: r for _, r in last.drop_duplicates("symbol", keep="last").iterrows()}
    return G


VN_DAYS = 60   # sessions of the near-vanna strip on the page


def vn_series(cs) -> list:  # noqa: ANN001
    """compass rows (oldest first) -> [[date, vn_z, room 0/1, vn_near_oi $/contract], ...] for the page's
    "Room to move" card (2026-12-19; descriptor - not an up signal, claude/nve-near-test-20261219.md)."""
    import pandas as pd

    if "vn_near_oi" not in cs.columns:
        return []
    x = cs[cs.vn_near_oi.notna()].tail(VN_DAYS)
    return [[r.date.strftime("%Y-%m-%d"), fnum(r.vn_z, 2) if r.vn_z is not None and not pd.isna(r.vn_z) else None,
             int(bool(r.vn_room)) if r.vn_room is not None and not pd.isna(r.vn_room) else 0, fnum(r.vn_near_oi, 2)]
            for r in x.itertuples()]


def one_symbol(sym: str, liq: bool, G: dict, H4: dict, day: date):  # noqa: ANN201
    """One name's page file + screener row. Returns (screener row, flip-watch DB row or None, fires 2+, fires 3)
    or None when the name has no compass row on the day."""
    import pandas as pd

    from trading_intel.market.house_gamma import gex_usd

    dts = pd.Timestamp(day)
    cs = G["comp"].get(sym)
    last = G["last"].get(sym)
    if cs is None or not len(cs) or last is None:
        return None
    cs = cs.sort_values("date")
    cc = {r.date: r for r in cs.itertuples()}     # session -> compass row (last one wins); dict = fast lookups
    # skew rank per session: compass's 1-year rank, else the name's own rank over earlier compass readings
    sk_hist = cs.skew25.tolist()
    skr_by = {}
    for i, (dd, v, rk) in enumerate(zip(cs.date, cs.skew25, cs.skew_rank)):
        r = rk if rk is not None and not pd.isna(rk) else own_rank(sk_hist[max(0, i - 250):i], fnum(v, 6))
        skr_by[dd] = r
    ds = G["ch"].get(sym)
    if ds is not None and len(ds):
        ds = ds.reset_index(drop=True)
    else:   # no chain stored for this name: price / skew / dark rows from compass alone (OI columns empty)
        cx = cs[cs.date >= pd.Timestamp(HIST_FROM)]
        ds = pd.DataFrame({"symbol": sym, "date": cx.date.values, "spot": cx.close.values, "call_wall": None,
                           "put_wall": None, "call_oi_change": None, "put_oi_change": None,
                           "atm_iv_30d": cx.iv30.values})
    days_in = [{"spot": fnum(x.spot, 4), "coc": fnum(x.call_oi_change, 0), "poc": fnum(x.put_oi_change, 0),
                "skr": skr_by.get(x.date)} for x in ds.itertuples()]
    chk = flip_checks(days_in)
    spots = [d["spot"] for d in days_in]
    f2 = score_fires(spots, [c["n"] >= 2 for c in chk])
    f3 = score_fires(spots, [c["n"] == 3 for c in chk])
    # the chain's OI change for a session lands a day later, so "today" = the newest chain session (<= 5 days old)
    fresh = bool(len(ds)) and (dts - ds.date.iloc[-1]).days <= 5
    today_chk = chk[-1] if fresh else {"drop": False, "skew": False, "calls": False, "n": 0}
    fw_day = ds.date.iloc[-1].date() if fresh else None
    flx = G["fl"].get(sym)
    fmap = {x.date: x for x in flx.itertuples()} if flx is not None else {}
    rows = []
    for x, c in zip(ds.itertuples(), chk):
        cr = cc.get(x.date)
        f = fmap.get(x.date)
        bs = (f.buy_notional or 0) + (f.sell_notional or 0) if f is not None else 0
        skr = skr_by.get(x.date)
        rows.append([x.date.strftime("%Y-%m-%d"), fnum(x.spot), fnum(x.call_wall), fnum(x.put_wall),
                     fnum(cr.gex_flip) if cr is not None else None, fnum(x.call_oi_change, 0),
                     fnum(x.put_oi_change, 0), fnum(cr.gex, 1) if cr is not None else None,   # the full chain; net_gxoi is near-price strikes only
                     fnum(x.atm_iv_30d * 100, 1) if x.atm_iv_30d is not None else None,
                     fnum(cr.skew25 * 100, 1) if cr is not None and cr.skew25 is not None else None,
                     fnum(cr.skew25_60 * 100, 1) if cr is not None and cr.skew25_60 is not None else None,
                     fnum(cr.dark_ratio, 3) if cr is not None else None,
                     fnum(f.call_notional / 1e6, 2) if f is not None and f.call_notional is not None else None,
                     fnum(f.put_notional / 1e6, 2) if f is not None and f.put_notional is not None else None,
                     fnum((f.buy_notional or 0) / bs * 100, 0) if bs else None,
                     int(c["drop"]), int(c["skew"]), int(c["calls"]),
                     fnum(skr * 100, 0) if skr is not None else None])
    u = G["uc"].get(sym)
    un, ud, upk, utoday = [], {}, [], None
    if u is not None and len(u):
        u = u.copy()   # PICK = the biggest-premium passing line per session (as on the Unusual tab), not every pass
        best = u[u.pick == 1].groupby("trade_date").premium_usd.transform("max")
        u["pick"] = ((u.pick == 1) & (u.premium_usd == best.reindex(u.index))).astype(int)
        for t in u.sort_values("premium_usd", ascending=False).head(80).itertuples():
            b, sl = (0 if pd.isna(t.buy_lots) else int(t.buy_lots)), (0 if pd.isna(t.sell_lots) else int(t.sell_lots))
            un.append([t.trade_date.strftime("%Y-%m-%d"),
                       f"{pd.Timestamp(t.expiry).strftime('%b %d %y')} {fnum(t.strike, 1):g}{t.cp}", int(t.lots),
                       fnum(t.x_oi, 1), fnum((t.premium_usd or 0) / 1e3, 0),
                       int(t.informed) if t.informed is not None and not pd.isna(t.informed) else None,
                       t.source, fnum(t.move_1d, 1), fnum(t.move_5d, 1), fnum(t.otm_pct, 0),
                       int(t.dte) if t.dte is not None and not pd.isna(t.dte) else None, int(t.pick or 0),
                       round(100 * b / (b + sl)) if (b + sl) else None, bool(t.build) if not pd.isna(t.build) else False])
        g = u.groupby(u.trade_date.dt.strftime("%Y-%m-%d"))
        ud = {k: int(v.informed.fillna(0).max()) for k, v in g}      # session -> best MOD-like score
        upk = sorted(k for k, v in g if int(v.pick.max()))               # sessions with a PICK
        utoday = u[u.trade_date == dts]
    e = G["ee"].get(sym)
    eds = sorted({x.strftime("%Y-%m-%d") for x in e.date}) if e is not None else []
    nxt = [x for x in eds if x > day.isoformat()]
    b = G["bars"].get(sym)
    tech = {}
    for k in ("auc_open auc_high auc_low auc_close vwap poc vah val ib_high ib_low day_type open_vs_value "
              "close_vs_value poor_high poor_low vp_poc_3m vp_val_3m vp_vah_3m vp_poc_1y vp_val_1y vp_vah_1y "
              "tc_c512_d tc_c3450_d tc_c512_w tc_c3450_w tc_swing_hi tc_swing_lo tc_fib_pos tc_fib_near "
              "tc_fib_near_px tc_setup tc_above200 tc_atr14 tc_relvol bb_pctb sa_w sa_d sa_stage sa_mrs "
              "sa_next iv30").split():
        v = last.get(k)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            tech[k] = None
        elif isinstance(v, (bool,)) or type(v).__name__ == "bool_":
            tech[k] = bool(v)
        elif isinstance(v, (int, float)) or type(v).__name__.startswith(("float", "int")):
            tech[k] = fnum(v, 4)
        else:
            tech[k] = str(v)
    stx = G["st"].get(sym)
    spot = fnum(last.close)
    strikes = []
    if stx is not None and spot:
        stx = stx[(stx.strike >= spot * 0.65) & (stx.strike <= spot * 1.35)].sort_values("strike")
        keys = ("c_w", "p_w", "gc_w", "gp_w", "c_m", "p_m", "gc_m", "gp_m", "c_t", "p_t", "gc_t", "gp_t")
        strikes = [[fnum(x.strike)] + [fnum(getattr(x, k), 0 if k[0] in "cp" else 1) for k in keys]
                   for x in stx.itertuples()]
    fwx = G["fw"].get(sym)
    fwd = []
    if fwx is not None:
        ex: dict = {}
        for x in fwx.itertuples():
            ex.setdefault(pd.Timestamp(x.expiry).strftime("%Y-%m-%d"), {})[x.cp] = fnum(x.strike)
        fwd = [[k, v.get("C"), v.get("P")] for k, v in sorted(ex.items())][:10]
    ai = None
    if "ai_read" in cs.columns:
        ar = cs[cs.ai_read.notna()]
        if len(ar):     # the newest read on file (tonight's is written later by --ai)
            a_ = ar.iloc[-1]
            try:
                ai = {"lines": json.loads(a_.ai_read), "at": str(a_.ai_at)[:16], "model": a_.ai_model,
                      "day": a_.date.strftime("%Y-%m-%d")}
            except (ValueError, TypeError):
                ai = None
    det = {"rows": rows, "un": un, "ud": ud, "upk": upk, "earn": eds, "stage": last.get("sa_stage"),
           "setup": last.get("tc_setup"), "tech": tech, "strikes": strikes, "fwd": fwd,
           "bars": _bars_json(b) if b is not None else [],
           "wk": _bars_json(G["wk"][sym]) if sym in G["wk"] else [],
           "mo": _bars_json(G["mo"][sym]) if sym in G["mo"] else [], "h4": H4.get(sym) or [], "ai": ai,
           "vn": vn_series(cs), "gd": G.get("gd", {}).get(sym)}

    def pct(v):  # noqa: ANN001, ANN202
        return fnum(v * 100, 1) if v is not None and not pd.isna(v) else None

    scr = {"s": sym, "px": spot, "r1": pct(last.ret1), "r5": pct(last.ret5),
           "iv": fnum(last.iv30 * 100, 0) if last.iv30 is not None and not pd.isna(last.iv30) else None,
           "sk": pct(last.skew25), "dk": fnum(last.dark_ratio, 2), "dkz": fnum(last.dark_z, 1),
           "cs": fnum(last.call_share * 100, 0) if last.call_share is not None and not pd.isna(last.call_share) else None,
           "gx": fnum(gex_usd(last.gex, spot), 0), "fp": fnum(last.gex_flip), "st": last.get("sa_stage"),
           "set": last.get("tc_setup"),
           "ed": (date.fromisoformat(nxt[0]) - day).days if nxt else None,
           "un": int(len(utoday)) if utoday is not None else 0,
           "mod": int(utoday.informed.fillna(0).max()) if utoday is not None and len(utoday) else 0,
           "pk": bool(utoday.pick.max()) if utoday is not None and len(utoday) else False,
           "fw": {k: today_chk[k] for k in ("drop", "skew", "calls")}, "fwn": today_chk["n"],
           "fwday": fw_day.isoformat() if fw_day else None,
           "rsi": fnum(rsi(b.c.tolist()), 0) if b is not None and len(b) > 30 else None,
           "a200": bool(last.tc_above200) if last.get("tc_above200") is not None and not pd.isna(last.tc_above200) else None,
           "fib": fnum(last.get("tc_fib_pos"), 2), "cvv": last.get("close_vs_value"),
           "dt": last.get("day_type"), "ai": bool(ai), "st_n": len(strikes) > 0, "liq": bool(liq),
           "vn": (det["vn"][-1][1] if det["vn"] and det["vn"][-1][0] == day.isoformat() else None)}
    (DIR / f"{sym}.json").write_text(dumps(det), encoding="utf-8")
    dbr = None
    if fw_day is not None and pd.Timestamp(fw_day) in cc:
        dbr = {"symbol": sym, "date": fw_day, "fw_drop": today_chk["drop"], "fw_skew": today_chk["skew"],
               "fw_calls": today_chk["calls"], "fw_n": today_chk["n"]}
    return scr, dbr, f2, f3



def _read_index() -> dict | None:
    try:
        return json.loads((DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def make_index(screen: list[dict], day: date, fires_n2: list, fires_all: list, watch: Sequence[str],
               prev: dict | None = None) -> dict:
    """index.json. A partial run (--symbols / --limit) only swaps its own rows into the index already on file
    and keeps that index's record, so a dry run never shrinks the page."""
    rows = {x["s"]: x for x in (prev or {}).get("screen", [])} if prev and prev.get("asof") == day.isoformat() else {}
    rows.update({x["s"]: x for x in screen})
    allr = [rows[k] for k in sorted(rows)]
    rec = prev["record"] if rows.keys() - {x["s"] for x in screen} and prev and prev.get("record") else \
        {"two": record(fires_n2), "three": record(fires_all)}
    return {"asof": day.isoformat(), "built": datetime.now().isoformat(timespec="seconds"), "screen": allr,
            "n_liq": sum(1 for x in allr if x.get("liq")), "record": rec, "tags": TAGS,
            "ai_names": screen_filter_ai(allr, watch)}


def build(sf: Callable, day: date | None = None, *, h4: bool = True, write_db: bool = True,
          symbols: Sequence[str] | None = None, limit: int | None = None, chunk: int = CHUNK) -> dict:
    """Read everything for the session chunk by chunk (bounded memory), write one file per name + index.json
    (+ the flip-watch columns); returns the index."""
    from trading_intel.config import get_settings

    settings = get_settings()
    watch = settings.watchlist_symbols
    t0 = time.time()
    with sf() as s:
        day = day or latest_day(s)
        uni = universe(s, day, watch)
    if write_db and not (symbols or limit):     # 2026-12-19: near-dated vanna columns first (the pages read them)
        try:
            from trading_intel.greeks import vanna_near as VN

            with sf() as s:
                print(f"stock_feed.vanna_near day={day} names={len(VN.build_day(s, day))}", flush=True)
        except Exception as exc:   # never stop the page build for this read
            print("stock_feed.vanna_near_failed", str(exc)[:200], flush=True)
    names = pick_names(uni, symbols, limit)
    print(f"stock_feed.universe day={day} all={len(uni)} liquid={sum(uni.values())} run={len(names)}", flush=True)
    DIR.mkdir(parents=True, exist_ok=True)
    lim = RateLimiter(H4_PER_MIN)
    screen, db_rows, fires_n2, fires_all, n_h4 = [], [], [], [], 0
    for k, part in enumerate(chunks(names, chunk)):
        t1 = time.time()
        with sf() as s:
            G = read_chunk(s, part, day)
        t2 = time.time()
        old = {x: _old_h4(x) for x in part}
        H4 = fetch_h4(settings, part, day, old, lim) if h4 else old
        n_h4 += sum(1 for x in part if H4.get(x))
        t3 = time.time()
        for sym in part:
            res = one_symbol(sym, uni.get(sym, False), G, H4, day)
            if res is None:
                continue
            scr, dbr, f2, f3 = res
            screen.append(scr)
            fires_n2 += f2
            fires_all += f3
            if dbr:
                db_rows.append(dbr)
        print(f"stock_feed.chunk {k + 1} names={len(part)} read={t2 - t1:.0f}s h4={t3 - t2:.0f}s "
              f"write={time.time() - t3:.0f}s total={time.time() - t0:.0f}s", flush=True)
        del G, H4, old
    index = make_index(screen, day, fires_n2, fires_all, watch,
                       prev=_read_index() if (symbols or limit) else None)
    (DIR / "index.json").write_text(dumps(index), encoding="utf-8")
    copy_page()
    if write_db and db_rows:
        from trading_intel.equity.store import upsert
        from trading_intel.memory.models_compass import CompassDaily

        with sf() as s:
            upsert(s, CompassDaily, db_rows, ["symbol", "date"])
    print(f"stock_feed.done day={day} names={len(screen)} liquid={index['n_liq']} "
          f"flip2={sum(1 for x in screen if x['fwn'] >= 2)} h4={n_h4} s={time.time() - t0:.0f}", flush=True)
    return index


def copy_page() -> None:
    dst = DIR.parent / "stock.html"
    try:
        src = PAGE_SRC.read_bytes()
        if not dst.exists() or dst.read_bytes() != src:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src)
    except OSError as exc:
        print(f"stock_feed.page ERROR: {exc}", flush=True)


def ai_reads(sf: Callable, names: Sequence[str], day: date) -> int:
    """Local-Ollama read per name from the files just written; stored on compass_daily (ai_read as JSON lines)."""
    from trading_intel.config import get_settings
    from trading_intel.equity.store import upsert
    from trading_intel.memory.models_compass import CompassDaily
    from trading_intel.synthesis.llm import OllamaProvider

    settings = get_settings()
    llm = OllamaProvider(settings, timeout=180, purpose="stock_read")
    idx = json.loads((DIR / "index.json").read_text(encoding="utf-8"))
    by = {x["s"]: x for x in idx["screen"]}
    done = 0
    for sym in names:
        if sym not in by or not (DIR / f"{sym}.json").exists():
            continue
        det = json.loads((DIR / f"{sym}.json").read_text(encoding="utf-8"))
        facts = ai_facts(sym, by[sym], det)
        t0 = time.time()
        try:
            txt = llm.complete_json(ai_prompt(sym, facts), max_tokens=700)
        except Exception as exc:  # noqa: BLE001 - laptop asleep / model busy: the page keeps last night's read
            print(f"stock_feed.ai ERROR {sym}: {str(exc)[:160]}", flush=True)
            if "timed out" in str(exc).lower() or "connect" in str(exc).lower():
                break
            continue
        lines = parse_ai(txt, {k for k, _ in facts})
        if not lines:
            print(f"stock_feed.ai EMPTY {sym}", flush=True)
            continue
        at = datetime.now().replace(microsecond=0)
        with sf() as s:
            upsert(s, CompassDaily, [{"symbol": sym, "date": day, "ai_read": json.dumps(lines), "ai_at": at,
                                      "ai_model": settings.LLM_DAILY_MODEL[:40]}], ["symbol", "date"])
        det["ai"] = {"lines": lines, "at": at.isoformat(sep=" ")[:16], "model": settings.LLM_DAILY_MODEL[:40],
                     "day": day.isoformat()}
        (DIR / f"{sym}.json").write_text(dumps(det), encoding="utf-8")
        by[sym]["ai"] = True
        (DIR / "index.json").write_text(dumps(idx), encoding="utf-8")
        done += 1
        print(f"stock_feed.ai {sym} lines={len(lines)} s={time.time() - t0:.0f}", flush=True)
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYY-MM-DD (default: latest compass session)")
    ap.add_argument("--ai", action="store_true", help="local-model read for tonight's names, then rewrite the files")
    ap.add_argument("--symbols", help="comma list: build only these (and read them with --ai); the index keeps the rest")
    ap.add_argument("--limit", type=int, help="build only the first N names (liquid first) - dry runs")
    ap.add_argument("--no-h4", action="store_true", help="skip the 4-hour bars (no vendor calls)")
    ap.add_argument("--vn-backfill", metavar="FROM", help="one-time: near-dated vanna columns FROM..--date (or latest), "
                                                         "oldest first, then exit")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    sf = make_session_factory(get_settings())
    day = date.fromisoformat(a.date) if a.date else None
    syms = a.symbols.split(",") if a.symbols else None
    if a.vn_backfill:
        from trading_intel.greeks import vanna_near as VN

        with sf() as s:
            end = day or latest_day(s)
        n = VN.backfill(sf, date.fromisoformat(a.vn_backfill), end)
        print(f"stock_feed.vn_backfill rows={n}", flush=True)
        return 0
    idx = build(sf, day, h4=not a.no_h4, symbols=syms, limit=a.limit)
    if not (a.ai or syms or a.limit):      # 2026-12-21: the VWAP swing columns for every stock, off the bars just stored
        try:
            sys.path.insert(0, str(HERE))
            import stock_vwap

            stock_vwap.scan(sf, date.fromisoformat(idx["asof"]))
        except Exception as exc:  # noqa: BLE001 - the Stock tab files are already written
            print(f"stock_feed.vwap_failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        try:                               # 2026-12-22: the flip-through charts page, every stock + every scan
            import charts_feed

            charts_feed.build(sf, date.fromisoformat(idx["asof"]), settings=get_settings())
        except Exception as exc:  # noqa: BLE001 - the Stock tab files are already written
            print(f"stock_feed.charts_failed {type(exc).__name__}: {str(exc)[:200]}", flush=True)
    if a.ai:
        names = [x.strip().upper() for x in a.symbols.split(",")] if a.symbols else idx["ai_names"]
        n = ai_reads(sf, names, date.fromisoformat(idx["asof"]))
        print(f"stock_feed.ai_done names={n} of {len(names)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
