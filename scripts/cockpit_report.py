"""Cockpit report — SPX + SPY dealer positioning → one self-contained HTML,
pushed to Telegram.

Canonical generator + CLI for the dealer-positioning cockpit (see MEMORY
``cockpit-report``). Mirrors the other ``scripts/*_report.py`` generators: the
layout lives here once, the HTML template is INLINED (a module string).
``trading_intel.reports.build_cockpit`` loads this module's ``build()`` so the
MCP ``generate_cockpit_report`` tool produces the identical file.

PHONE RULE (report-deploy-workflow): rendered ENTIRELY SERVER-SIDE — every card
is a static HTML/SVG string emitted by Python, there is NO client-side <script>
and NO CDN, so it opens in Telegram's in-app phone viewer. The SPX/SPY/QQQ
toggle is a pure-CSS radio/label tab (works with JS disabled). Reads the
Convex-fed DB via ``api.positioning.build_positioning`` — ZERO added vendor
calls. Descriptor only (FlashAlpha rule 4).

Run:
    python scripts/cockpit_report.py            # build + push to Telegram
    python scripts/cockpit_report.py --no-push  # build only
"""
from __future__ import annotations

import html as _html
import math
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)

_SYMBOLS: tuple[str, ...] = ("SPX", "SPY", "QQQ")  # fallback; real default = config INDEX_ROOTS
_DEFAULT_OUT = None  # resolved per call in build() → cockpit_<date>_<HHMM>.html


# ── number formatting (server-side ports of the old JS helpers) ──────────────
def _finite(x: object) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def _fmtc(x: object, d: int = 2) -> str:
    return f"{float(x):,.{d}f}" if _finite(x) else "n/a"


def _abbr(x: object, d: int = 1) -> str:
    if not _finite(x):
        return "n/a"
    x = float(x)
    s = "−" if x < 0 else ""
    a = abs(x)
    if a >= 1e9:
        return f"{s}{a / 1e9:.{d}f}B"
    if a >= 1e6:
        return f"{s}{a / 1e6:.{d}f}M"
    if a >= 1e3:
        return f"{s}{a / 1e3:.{d}f}K"
    return f"{s}{a:.{d}f}"


def _pct(x: object, d: int = 2) -> str:
    return f"{float(x) * 100:.{d}f}%" if _finite(x) else "n/a"


def _signpct(x: object, d: int = 2) -> str:
    if not _finite(x):
        return "n/a"
    x = float(x)
    return ("+" if x >= 0 else "−") + f"{abs(x) * 100:.{d}f}%"


def _vols(x: object, d: int = 2) -> str | None:
    if not _finite(x):
        return None
    x = float(x)
    return ("+" if x >= 0 else "−") + f"{abs(x) * 100:.{d}f}"


def _g(obj: object, key: str, default: object = None) -> object:
    return obj.get(key, default) if isinstance(obj, dict) else default


# ── card renderers (server-side ports of the JS card functions) ──────────────
def _regime_card(p: dict) -> str:
    r = _g(p, "regime", {}) or {}
    short = _g(r, "amplifying")
    label = str(_g(r, "label") or "regime n/a").upper()
    col = "var(--mut)" if short is None else ("var(--red)" if short else "var(--grn)")
    pill = (
        ""
        if short is None
        else (
            '<div class="pill red">▼ BELOW FLIP</div>'
            if short
            else '<div class="pill grn">▲ ABOVE FLIP</div>'
        )
    )
    sub = "" if short is None else (
        "dealers amplify the move · spot below flip"
        if short
        else "dealers dampen the move · spot above flip"
    )
    edge = "rgba(255,93,106,.28)" if short else "rgba(47,224,166,.24)"
    return (
        f'<div class="card regime" style="border-color:{edge}">'
        f'<div class="row1"><div>'
        f'<div class="big" style="color:{col}">{_html.escape(label)}</div>'
        f'<div class="sub">{sub}</div></div>{pill}</div>'
        f'<div class="meta">'
        f'<div>SPOT<b>{_fmtc(_g(p, "spot"), 2)}</b></div>'
        f'<div>GAMMA FLIP<b>{_fmtc(_g(r, "gex_flip"), 2)}</b></div>'
        f'<div>DIST TO FLIP<b style="color:{col}">{_signpct(_g(r, "dist_to_flip"))}</b></div>'
        f"</div></div>"
    )


def _em_card(p: dict) -> str:
    e = _g(p, "expected_move")
    if not e:
        return ""
    lower, upper, spot = _g(e, "lower"), _g(e, "upper"), _g(p, "spot")
    mk = 50.0
    if _finite(lower) and _finite(upper) and _finite(spot) and upper > lower:
        mk = max(0.0, min(100.0, (float(spot) - float(lower)) / (float(upper) - float(lower)) * 100))
    dte = _g(e, "dte")
    dte_lbl = "0DTE" if dte == 0 else f"{dte}-day"
    return (
        '<div class="card emv">'
        f'<div class="lbl">Expected move · {dte_lbl}</div>'
        f'<div class="r"><div class="pct num">{_pct(_g(e, "pct"))}</div>'
        f'<div class="dol">±$${_fmtc(_g(e, "dollar"), 2)}</div></div>'.replace("$$", "$")
        + f'<div class="track"><div class="mk" style="left:{mk:.1f}%"></div></div>'
        '<div class="ends">'
        f'<div class="lo">MIN<b>{_fmtc(lower, 2)}</b></div>'
        f'<div class="sp">SPOT<b>{_fmtc(spot, 2)}</b></div>'
        f'<div class="hi">MAX<b>{_fmtc(upper, 2)}</b></div></div>'
        f'<div class="fine">ATM straddle · strike {_fmtc(_g(e, "atm_strike"), 0)} '
        f'· ATM IV {_pct(_g(e, "atm_iv"), 1)}</div></div>'
    )


def _dp_card(p: dict) -> str:
    g = _g(p, "gex", {}) or {}
    d = _g(p, "dex", {}) or {}
    by_dte = _g(g, "by_dte", []) or []
    bmax = max([abs(float(_g(b, "gex", 0) or 0)) for b in by_dte] + [1e-9])
    bars = []
    for b in by_dte:
        gv = float(_g(b, "gex", 0) or 0)
        w = abs(gv) / bmax * 50
        neg = gv < 0
        fill = "right:50%;background:var(--red)" if neg else "left:50%;background:var(--grn)"
        bars.append(
            f'<div class="bar"><div class="nm">{_html.escape(str(_g(b, "bucket", "")))} DTE</div>'
            f'<div class="tr"><div class="fill" style="{fill};width:{w:.1f}%"></div></div>'
            f'<div class="vl {"red" if neg else "grn"}">{_abbr(gv)}</div></div>'
        )
    gtot = _g(g, "total") or 0
    dtot = _g(d, "total") or 0
    gcol = "red" if gtot < 0 else "grn"
    dcol = "red" if dtot < 0 else "grn"
    flip = _g(d, "flip")
    if flip is None:
        flip_txt = '<span style="color:var(--amb)">pending persist</span>'
    else:
        flip_txt = (
            f'{_fmtc(flip, 2)} <span style="color:var(--mut)">'
            f'({_html.escape(str(_g(d, "side") or ""))} {_signpct(_g(d, "dist_to_flip"))})</span>'
        )
    return (
        '<div class="card"><div class="lbl">Dealer positioning</div>'
        '<div class="two">'
        '<div><div class="k">Net GEX <span style="color:#3a4448">· term</span></div>'
        f'<div class="v {gcol} num">{_abbr(_g(g, "total"))}</div>'
        f'<div class="u {"r" if gcol == "red" else "g"}">'
        f'{"short gamma" if gcol == "red" else "long gamma"} · near {_abbr(_g(g, "near_tenor"))}</div></div>'
        '<div><div class="k">Net DEX</div>'
        f'<div class="v {dcol} num">{_abbr(_g(d, "total"))}</div>'
        f'<div class="u {"r" if dcol == "red" else "g"}">{_html.escape(str(_g(d, "lean") or ""))}</div></div>'
        "</div>"
        '<div class="brk"><div class="h"><div class="t">GEX BREAKDOWN BY DTE <span style="color:#3a4448">· EOD</span></div>'
        f'<div class="tot">term total <b style="color:var(--{gcol})">{_abbr(_g(g, "total"))}</b></div></div>'
        f'{"".join(bars)}</div>'
        '<div class="lean"><div class="lt">Delta flip <span style="color:var(--mut)">(zero-DEX)</span>:</div>'
        f'<div class="rt">{flip_txt}</div></div></div>'
    )


def _flow_card(p: dict) -> str:
    f = _g(p, "flow", {}) or {}
    if _g(f, "pending"):
        return (
            '<div class="card"><div style="display:flex;justify-content:space-between;align-items:center">'
            '<div class="lbl">Put / Call volume</div>'
            '<div style="font-size:11px;color:var(--amb);font-weight:700;letter-spacing:.5px">PENDING</div></div>'
            '<div style="font-size:11px;color:var(--mut);margin-top:9px;line-height:1.5">Fills once '
            "<code>intraday_flow</code> is re-enabled for this index (set <code>INTRADAY_SYMBOLS</code>). "
            "Everything above is live from the Convex-fed DB.</div></div>"
        )
    cv = float(_g(f, "call_volume", 0) or 0)
    pv = float(_g(f, "put_volume", 0) or 0)
    tot = (cv + pv) or 1
    cf = cv / tot * 100
    pcr = _g(f, "pc_ratio")
    return (
        '<div class="card"><div class="lbl">Put / Call volume · live</div>'
        '<div style="text-align:center;margin:10px 0 2px">'
        f'<span class="num" style="font-size:22px;font-weight:700">{_fmtc(pcr, 2)}</span>'
        '<span style="font-size:12px;color:var(--mut)"> P/C</span></div>'
        f'<div class="pcbar"><div class="cf" style="width:{cf:.1f}%"></div>'
        f'<div class="pf" style="width:{100 - cf:.1f}%"></div></div>'
        f'<div class="pcrow"><div class="c">CALLS <b>{_abbr(cv, 0)}</b></div>'
        f'<div class="p"><b>{_abbr(pv, 0)}</b> PUTS</div></div>'
        '<div class="brk"><div class="h"><div class="t">TRADED Δ-NOTIONAL</div></div>'
        '<div class="pcrow" style="margin-top:2px">'
        f'<div class="c">calls <b>{_abbr(_g(f, "call_notional"))}</b></div>'
        f'<div class="p">puts <b>{_abbr(_g(f, "put_notional"))}</b></div></div></div></div>'
    )


def _skew_card(p: dict) -> str:
    s = _g(p, "skew", {}) or {}

    def cell(kk: str, v: object, ss: str) -> str:
        t = _vols(v)
        cls = "na" if t is None else ("red" if _finite(v) and float(v) >= 0 else "grn")
        return (
            f'<div class="cell"><div class="kk">{kk}</div>'
            f'<div class="vv {cls}">{"n/a" if t is None else t}</div>'
            f'<div class="ss">{ss}</div></div>'
        )

    return (
        '<div class="card sk"><div class="lbl">Skew · 25Δ risk-reversal (put − call, vols)' + _eod_tag(p) + '</div>'
        '<div class="grid">'
        f'{cell("0DTE RR25", _g(s, "rr25_0dte"), "put bid")}'
        f'{cell("30D RR25", _g(s, "rr25_30d"), "put bid")}'
        f'{cell("30D RR10", _g(s, "rr10_30d"), "tails")}'
        "</div>"
        f'<div class="fine">ATM IV {_pct(_g(s, "atm_iv"), 1)} · positive = downside puts richer (fear)</div></div>'
    )


# ── intraday "since open" strip (what CHANGED since the first snapshot today) ──
# Without this every intraday push looked identical: EM / skew / GEX-by-DTE are
# EOD-sourced (prior close) and never move intraday, so only spot/GEX/DEX/flip
# could differ -- and nothing showed HOW they moved. This card is the only part
# of the cockpit that is genuinely about "now vs this morning".
_STALE_MIN = 45  # RTH: newest index snapshot older than this ⇒ banner


def _rth_now() -> tuple[object, bool]:
    from trading_intel.timeutils import eastern_now

    now = eastern_now()
    mins = now.hour * 60 + now.minute
    return now, (now.weekday() < 5 and 9 * 60 + 30 <= mins <= 16 * 60 + 15)


def _spark(vals: list, *, w: int = 150, h: int = 30, col: str = "#9aa4a9") -> str:
    pts = [float(v) for v in vals if _finite(v)]
    if len(pts) < 2:
        return ""
    lo, hi = min(pts), max(pts)
    rng = (hi - lo) or 1.0
    step = w / (len(pts) - 1)
    xy = " ".join(f"{i * step:.0f},{h - 2 - (v - lo) / rng * (h - 4):.0f}" for i, v in enumerate(pts))
    return (f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<polyline points="{xy}" fill="none" stroke="{col}" stroke-width="1.6"/></svg>')


def _since_open_card(p: dict) -> str:
    rows = _g(p, "intraday") or []
    now, rth = _rth_now()
    last_ts = rows[-1]["ts"] if rows else None
    banner = ""
    if not rows and now.weekday() < 5:
        banner = ("no index snapshot written today — the DSM task is running "
                  "<code>cockpit_report</code> without <code>index_greeks_snapshot</code> "
                  "in front of it, so this page repeats the last stored row")
    elif rth and (now - last_ts).total_seconds() > _STALE_MIN * 60:
        banner = (f"newest index snapshot is {last_ts:%H:%M} ET "
                  f"({int((now - last_ts).total_seconds() // 60)} min old) — "
                  "<code>index_greeks_snapshot</code> did not run before this push")
    head = (f'<div class="card" style="border-color:rgba(244,185,66,.45)">'
            f'<div class="lbl" style="color:var(--amb)">⚠ stale</div>'
            f'<div class="fine" style="margin-top:6px;color:#d9c48f">{banner}</div></div>') if banner else ""
    if len(rows) < 2:
        only = "" if not rows else (
            '<div class="card"><div class="lbl">Since open</div>'
            f'<div class="fine">1 snapshot today ({rows[0]["ts"]:%H:%M} ET) — nothing to compare yet.</div></div>')
        return head + only
    a, b = rows[0], rows[-1]

    def dlt(key: str, fmt) -> str:
        x, y = a.get(key), b.get(key)
        if not (_finite(x) and _finite(y)):
            return '<b class="num" style="color:var(--mut)">n/a</b>'
        d = float(y) - float(x)
        col = "var(--grn)" if d > 0 else "var(--red)" if d < 0 else "var(--mut)"
        return f'<b class="num" style="color:{col}">{fmt(d)}</b>'

    def pc(r):
        cv, pv = r.get("call_volume"), r.get("put_volume")
        return (float(pv) / float(cv)) if (_finite(cv) and _finite(pv) and float(cv) > 0) else None

    a["pc"], b["pc"] = pc(a), pc(b)
    sp_pct = (lambda d: _signpct(d / float(a["spot"]))) if _finite(a.get("spot")) and a["spot"] else (lambda d: _fmtc(d))
    sgn = lambda f: (lambda d: ("+" if d >= 0 else "") + f(d))
    spots = [r.get("spot") for r in rows]
    gexs = [r.get("gex_total") for r in rows]
    return head + (
        '<div class="card"><div style="display:flex;justify-content:space-between;align-items:center">'
        '<div class="lbl">Since open · live</div>'
        f'<div style="font-size:11px;color:var(--mut)" class="num">{a["ts"]:%H:%M} → {b["ts"]:%H:%M} ET · {len(rows)} snaps</div></div>'
        '<div class="meta" style="border-top:0;padding-top:4px;margin-top:8px">'
        f'<div>SPOT{dlt("spot", sp_pct)}</div>'
        f'<div>NET GEX{dlt("gex_total", sgn(_abbr))}</div>'
        f'<div>NET DEX{dlt("dex_total", sgn(_abbr))}</div></div>'
        '<div class="meta">'
        f'<div>GAMMA FLIP{dlt("gex_flip", sgn(lambda d: _fmtc(d, 0)))}</div>'
        f'<div>DELTA FLIP{dlt("dex_flip", sgn(lambda d: _fmtc(d, 0)))}</div>'
        f'<div>P/C{dlt("pc", sgn(lambda d: _fmtc(d, 2)))}</div></div>'
        '<div style="display:flex;justify-content:space-between;margin-top:12px">'
        f'<div><div class="k">spot</div>{_spark(spots, col="#e9eef0")}</div>'
        f'<div><div class="k">net GEX</div>{_spark(gexs, col="#2fe0a6")}</div></div></div>'
    )


def _eod_tag(p: dict) -> str:
    return ('<span style="float:right;font-size:9.5px;letter-spacing:.6px;color:#5a656a">'
            'EOD · PRIOR CLOSE</span>')


def _opex_card(p: dict) -> str:
    """Monthly-OpEx morning only: dealer gamma by spot, NOW (AM+PM) vs POST-SET (PM 0DTE), with Alma's feature names."""
    o = _g(p, "opex")
    if not o:
        return ""
    grid, now, post, spot = o["grid"], o["now"], o["post"], o["spot"]
    W, H, L, R, T, B = 560, 170, 36, 548, 14, 150
    lo, hi = grid[0], grid[-1]
    vm = max([abs(v) for v in now + post] + [1e-9])
    x = lambda k: L + (R - L) * (k - lo) / (hi - lo)  # noqa: E731
    y = lambda v: (T + B) / 2 - (B - T) / 2 * v / vm  # noqa: E731
    path = lambda vals: " ".join(f"{'M' if i == 0 else 'L'}{x(grid[i]):.1f},{y(vals[i]):.1f}" for i in range(len(grid)))  # noqa: E731
    ticks = "".join(
        f'<line x1="{x(f["level"]):.1f}" y1="{T}" x2="{x(f["level"]):.1f}" y2="{B}" stroke="#56636a" stroke-dasharray="2 3"/>'
        f'<text x="{x(f["level"]) + 2:.1f}" y="{T + 10 + 11 * (i % 3)}" font-size="9" fill="#9aa4a9">{_html.escape(f["name"])} {f["level"]:,.0f}</text>'
        for i, f in enumerate(o["post_features"])
    )
    svg = (
        f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;margin-top:6px">'
        f'<line x1="{L}" y1="{(T + B) / 2:.1f}" x2="{R}" y2="{(T + B) / 2:.1f}" stroke="#2a3539"/>'
        f'{ticks}'
        f'<line x1="{x(spot):.1f}" y1="{T}" x2="{x(spot):.1f}" y2="{B}" stroke="#e9eef0" stroke-dasharray="4 3"/>'
        f'<path d="{path(now)}" fill="none" stroke="#b48cff" stroke-width="1.8"/>'
        f'<path d="{path(post)}" fill="none" stroke="#2fe0d6" stroke-width="1.8"/>'
        f'<text x="{L}" y="{H - 2}" font-size="9" fill="#9aa4a9">{lo:,.0f}</text>'
        f'<text x="{R - 30}" y="{H - 2}" font-size="9" fill="#9aa4a9">{hi:,.0f}</text>'
        f'<text x="{x(spot) + 3:.1f}" y="{B - 2}" font-size="9" fill="#e9eef0">spot {spot:,.0f}</text>'
        "</svg>"
    )
    def flips(k: str) -> str:
        v = o.get(k)
        return f"{v:,.0f}" if isinstance(v, (int, float)) else "—"
    feats = " · ".join(f'{_html.escape(f["name"])} <b>{f["level"]:,.0f}</b>' for f in o["post_features"]) or "no features in window"
    return (
        '<div class="card"><div class="lbl">OpEx morning · dealer gamma by spot — '
        '<span style="color:#b48cff">NOW (AM-settled + PM)</span> vs <span style="color:#2fe0d6">POST-SET (PM 0DTE only)</span></div>'
        f"{svg}"
        f'<div class="fine">Flip NOW {flips("now_flip")} → POST-SET {flips("post_flip")} · AM-settled {o["am_oi"]:,} OI in {o["am_contracts"]} contracts '
        f'leaves at the SET; PM book {o["pm_oi"]:,} OI stays.<br>After the SET: {feats}.<br>{_html.escape(o["read"])}</div></div>'
    )


def _panel(p: dict) -> str:
    """Full set of cards + a footer meta line for ONE symbol."""
    meta = _g(p, "meta", {}) or {}
    as_of = str(_g(p, "as_of") or "").replace("T", " ")
    footmeta = (
        f'{_html.escape(str(_g(p, "symbol", "")))} · {_g(meta, "n_contracts", "?")} contracts '
        f'· as of {_html.escape(as_of)} · source {_html.escape(str(_g(meta, "source", "")))}'
    )
    return (
        _since_open_card(p)
        + _opex_card(p)
        + _regime_card(p)
        + _em_card(p)
        + _dp_card(p)
        + _flow_card(p)
        + _skew_card(p)
        + f'<p class="pmeta">{footmeta}</p>'
    )


_STYLE = r"""<style>
  :root{
    --bg:#08090a; --card:#111618; --card2:#0d1214; --edge:#1c2427;
    --grn:#2fe0a6; --grn-dim:#1c8e6c; --red:#ff5d6a; --red-dim:#9e3540;
    --amb:#f4b942; --txt:#e9eef0; --mut:#6c777d;
    --mono:"SF Mono",ui-monospace,"Roboto Mono",Menlo,monospace;
  }
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:var(--bg);color:var(--txt);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
    -webkit-font-smoothing:antialiased;display:flex;justify-content:center;padding:16px 12px 40px}
  .app{width:100%;max-width:404px}
  .num{font-family:var(--mono);font-variant-numeric:tabular-nums;letter-spacing:-.02em}
  .tgr{position:absolute;opacity:0;pointer-events:none}

  .top{display:flex;align-items:center;justify-content:space-between;padding:4px 4px 12px}
  .toggle{display:flex;gap:6px}
  .toggle label{background:#12181a;border:1px solid var(--edge);color:var(--mut);
    font:600 13px/1 -apple-system,sans-serif;letter-spacing:1px;padding:8px 14px;border-radius:10px;cursor:pointer}
  .status{display:flex;align-items:center;gap:7px;font-size:11px;color:var(--mut);text-align:right}
  .dot{width:7px;height:7px;border-radius:50%;background:var(--grn)}

  .panel{display:none}
  .pmeta{font-size:10.5px;color:#5a656a;line-height:1.6;padding:2px 4px 0}

  .card{background:var(--card);border:1px solid var(--edge);border-radius:16px;padding:15px 16px;margin-bottom:10px}
  .lbl{font-size:10.5px;letter-spacing:1.6px;color:var(--mut);font-weight:700;text-transform:uppercase}
  .pill{font-size:10px;font-weight:700;letter-spacing:.6px;padding:4px 8px;border-radius:20px;display:inline-flex;gap:4px}
  .pill.red{background:rgba(255,93,106,.13);color:var(--red)}
  .pill.grn{background:rgba(47,224,166,.12);color:var(--grn)}

  .regime .row1{display:flex;justify-content:space-between;align-items:center;margin-bottom:9px}
  .regime .big{font-size:25px;font-weight:700;letter-spacing:.2px}
  .regime .sub{font-size:12.5px;color:#9aa4a9;margin-top:1px}
  .meta{display:flex;gap:16px;margin-top:13px;padding-top:12px;border-top:1px solid var(--edge)}
  .meta div{font-size:11px;color:var(--mut)}
  .meta b{display:block;font-size:14px;color:var(--txt);margin-top:3px;font-family:var(--mono)}

  .emv .r{display:flex;justify-content:space-between;align-items:flex-end;margin:10px 0 4px}
  .emv .pct{font-size:29px;font-weight:700}
  .emv .dol{font-size:16px;color:#aeb8bd;font-family:var(--mono)}
  .track{position:relative;height:5px;border-radius:3px;margin:20px 0 7px;
    background:linear-gradient(90deg,var(--red-dim),#2a3236 46%,#2a3236 54%,var(--grn-dim))}
  .track .mk{position:absolute;top:50%;width:12px;height:12px;border-radius:50%;background:#e9eef0;
    border:2px solid #08090a;transform:translate(-50%,-50%);box-shadow:0 0 0 1px #2fe0a6}
  .ends{display:flex;justify-content:space-between;font-size:11px}
  .ends .lo{color:var(--red)}.ends .hi{color:var(--grn)}.ends .sp{color:var(--mut);text-align:center}
  .ends b{display:block;font-family:var(--mono);font-size:12.5px;margin-top:2px;color:var(--txt)}
  .ends .lo b{color:var(--red)}.ends .hi b{color:var(--grn)}
  .fine{font-size:11px;color:var(--mut);margin-top:12px;line-height:1.5}

  .two{display:flex;gap:12px;margin:12px 0 4px}
  .two>div{flex:1}
  .k{font-size:11px;color:var(--mut);margin-bottom:5px}
  .v{font-size:22px;font-weight:700;font-family:var(--mono)}
  .v.red{color:var(--red)}.v.grn{color:var(--grn)}
  .u{font-size:10.5px;color:var(--mut);margin-top:3px}
  .u.g{color:var(--grn-dim)}.u.r{color:var(--red-dim)}
  .brk{margin-top:15px;padding-top:13px;border-top:1px solid var(--edge)}
  .brk .h{display:flex;justify-content:space-between;align-items:center;margin-bottom:11px}
  .brk .h .t{font-size:10.5px;letter-spacing:1.4px;color:var(--mut);font-weight:700}
  .brk .h .tot{font-size:11px;color:var(--mut);font-family:var(--mono)}
  .bar{display:flex;align-items:center;gap:10px;margin:8px 0}
  .bar .nm{width:60px;font-size:11px;color:#9aa4a9;flex-shrink:0}
  .bar .tr{flex:1;height:7px;background:#0c1113;border-radius:4px;position:relative;overflow:hidden}
  .bar .fill{position:absolute;top:0;height:100%;border-radius:4px;opacity:.9}
  .bar .vl{width:74px;text-align:right;font-family:var(--mono);font-size:12px;flex-shrink:0}
  .bar .vl.red{color:var(--red)}.bar .vl.grn{color:var(--grn)}
  .lean{margin-top:14px;padding:11px 12px;background:var(--card2);border:1px solid #26454a;border-radius:11px;
    display:flex;justify-content:space-between;align-items:center;gap:10px}
  .lean .lt{font-size:11px;color:#9aa4a9;line-height:1.45}
  .lean .lt b{color:var(--txt)}
  .lean .rt{font-size:12px;color:var(--txt);font-family:var(--mono);white-space:nowrap}

  .pcbar{position:relative;height:8px;border-radius:5px;margin:12px 0 8px;overflow:hidden;display:flex}
  .pcbar .cf{background:var(--grn-dim)}.pcbar .pf{background:var(--red-dim)}
  .pcrow{display:flex;justify-content:space-between;font-size:11px}
  .pcrow .c{color:var(--grn)}.pcrow .p{color:var(--red)}
  .pcrow b{font-family:var(--mono);color:var(--txt);font-weight:600}

  .sk .grid{display:flex;gap:9px;margin:12px 0 2px}
  .sk .cell{flex:1;background:var(--card2);border:1px solid var(--edge);border-radius:11px;padding:10px 11px}
  .sk .cell .kk{font-size:9.5px;color:var(--mut);letter-spacing:.5px;margin-bottom:6px}
  .sk .cell .vv{font-size:19px;font-weight:700;font-family:var(--mono)}
  .sk .cell .vv.red{color:var(--red)}.sk .cell .vv.grn{color:var(--grn)}
  .sk .cell .vv.na{color:var(--mut);font-size:14px}
  .sk .cell .ss{font-size:10px;color:var(--mut);margin-top:4px}

  .foot{margin-top:6px;padding:0 4px}
  .foot p{font-size:10.5px;color:#5a656a;line-height:1.6;margin-bottom:6px}
  .foot .ok{color:var(--grn-dim)}
__TOGGLE_CSS__
</style>"""


def _render_html(payloads: dict) -> str:
    symbols = [s for s in payloads if payloads.get(s)]
    if not symbols:
        symbols = []
    # radio inputs (first checked), toggle labels, per-symbol panels, and the
    # :checked CSS that shows one panel + highlights its tab — all JS-free.
    radios, labels, panels, toggle_css = [], [], [], []
    for i, s in enumerate(symbols):
        rid = f"tg-{_html.escape(s)}"
        chk = " checked" if i == 0 else ""
        radios.append(f'<input class="tgr" type="radio" name="sym" id="{rid}"{chk}>')
        labels.append(f'<label for="{rid}">{_html.escape(s)}</label>')
        panels.append(f'<section class="panel panel-{_html.escape(s)}">{_panel(payloads[s])}</section>')
        toggle_css.append(
            f'  #{rid}:checked~.top .toggle label[for="{rid}"]'
            "{background:rgba(47,224,166,.12);border-color:#2b5;color:var(--grn)}\n"
            f'  #{rid}:checked~.panels .panel-{_html.escape(s)}{{display:block}}'
        )
    if not symbols:
        panels.append('<section class="panel" style="display:block"><div class="card">No snapshot available.</div></section>')

    style = _STYLE.replace("__TOGGLE_CSS__", "\n".join(toggle_css))
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">\n'
        "<title>Dealer Positioning</title>\n"
        f"{style}\n</head>\n<body>\n<div class=\"app\">\n"
        f'{"".join(radios)}\n'
        '<div class="top"><div class="toggle">'
        f'{"".join(labels)}</div>'
        '<div class="status"><span class="dot"></span><span>snapshot</span></div></div>\n'
        f'<div class="panels">{"".join(panels)}</div>\n'
        '<div class="foot"><p><b class="ok">● Snapshot</b> from the Convex-fed DB '
        "(near-live at the scheduler cadence) — generated report, no live service, "
        "no added Convex calls.</p></div>\n"
        "</div>\n</body>\n</html>\n"
    )


def _intraday_rows(session, sym: str) -> list[dict]:
    """Today's (ET) greeks_snapshots rows for one index, oldest first, one per ts."""
    from sqlalchemy import select

    from trading_intel.market.house_gamma import gamma_source, gex_usd
    from trading_intel.memory.models import GreeksSnapshot as G
    from trading_intel.timeutils import EASTERN, eastern_now

    start = eastern_now().replace(hour=0, minute=0, second=0, microsecond=0)
    cols = ("spot", "gex_total", "dex_total", "gex_flip", "dex_flip", "call_volume", "put_volume")
    try:
        rs = session.execute(
            select(G).where(G.symbol == sym, G.source == gamma_source(session, sym), G.ts >= start).order_by(G.ts)
        ).scalars().all()
    except Exception as exc:  # noqa: BLE001 — the strip is additive; never kill the report
        log.warning("cockpit.intraday_failed", symbol=sym, error=str(exc))
        return []
    by_ts: dict = {}
    for r in rs:
        ts = r.ts
        # NAS Postgres returns tz-aware (UTC) datetimes; eastern_now() is naive ET,
        # so normalise every snapshot ts to naive ET or `now - last_ts` later raises
        # "can't subtract offset-naive and offset-aware datetimes".
        if ts is not None and getattr(ts, "tzinfo", None) is not None:
            ts = ts.astimezone(EASTERN).replace(tzinfo=None)
        by_ts[ts] = {"ts": ts, **{c: getattr(r, c, None) for c in cols},
                     "gex_total": gex_usd(r.gex_total, r.spot)}       # $ per 1% move, as on the other cards
    return list(by_ts.values())


def _collect(session, symbols: tuple[str, ...]) -> dict:
    """Build the per-symbol cockpit payloads from the Convex-fed DB (no vendor calls)."""
    from trading_intel.api.positioning import build_positioning

    payloads: dict = {}
    for sym in symbols:
        try:
            payloads[sym] = build_positioning(session, sym)
            payloads[sym]["intraday"] = _intraday_rows(session, sym)
            if sym == "SPX":
                try:
                    from trading_intel.synthesis.opex_split import build_opex_split

                    payloads[sym]["opex"] = build_opex_split(session, sym)   # None except monthly-OpEx mornings
                except Exception as exc:  # noqa: BLE001 — additive card
                    log.warning("cockpit.opex_split_failed", error=str(exc))
        except Exception as exc:  # noqa: BLE001 — one bad symbol shouldn't kill the report
            log.warning("cockpit.symbol_failed", symbol=sym, error=str(exc))
    return payloads


_REFRESH_AGE_MIN = 10  # an index row older than this ⇒ snapshot before rendering


def _ensure_fresh(settings, roots: tuple[str, ...]) -> None:
    """Self-heal: if any index's newest greeks_snapshots row is stale, take one now.

    The cockpit used to depend on the DSM task chaining ``index_greeks_snapshot``
    in front of it. The 11:45 task never did, so it re-sent the 09:45 numbers; the
    18:10 EOD pair ran as two separate tasks in the same minute (a race). Doing the
    snapshot here makes every push fresh no matter how it was scheduled. Cost is
    one ``exposures()`` call per index root, and ONLY when the stored row is
    >10 min old on a weekday -- a chained task (or a back-to-back rerun) skips it,
    so this never becomes the continuous live pull declined on 2026-07-30.
    Best-effort: any failure falls back to reading whatever is stored.
    """
    try:
        from sqlalchemy import func, select

        from trading_intel.memory.db import make_session_factory
        from trading_intel.memory.models import GreeksSnapshot as G
        from trading_intel.timeutils import EASTERN, eastern_now

        now = eastern_now()
        if now.weekday() >= 5:
            return
        cutoff = now.replace(second=0, microsecond=0)
        from datetime import timedelta

        cutoff -= timedelta(minutes=_REFRESH_AGE_MIN)
        factory = make_session_factory(settings)
        with factory() as s:
            newest = dict(s.execute(
                select(G.symbol, func.max(G.ts)).where(G.symbol.in_(roots)).group_by(G.symbol)
            ).all())
        def _naive_et(ts):
            # NAS Postgres hands back tz-aware (UTC) timestamps; cutoff is naive ET.
            # Comparing them raised TypeError, which the except below swallowed, so the
            # refresh silently never ran and every push repeated the stored row (seen 10/16-10/22).
            if ts is not None and getattr(ts, "tzinfo", None) is not None:
                return ts.astimezone(EASTERN).replace(tzinfo=None)
            return ts

        newest = {k: _naive_et(v) for k, v in newest.items()}
        stale = [r for r in roots if newest.get(r) is None or newest[r] < cutoff]
        if not stale:
            return
        from trading_intel.clients.convex import ConvexClient
        from trading_intel.scheduler.jobs import greeks_snapshot as gs

        log.info("cockpit.self_refresh", stale=stale)
        with factory() as s:
            gs.run(s, ConvexClient(settings), settings=settings, symbols=list(roots))
    except Exception as exc:  # noqa: BLE001 — never block the report on the refresh
        log.warning("cockpit.self_refresh_failed", error=str(exc))


def build(
    *,
    symbols: tuple[str, ...] | None = None,
    out_path: str | None = None,
    settings: object = None,
    session: object = None,
) -> str:
    """Render the latest positioning snapshot into one self-contained HTML file.

    Symbols default to the configured index roots (``INDEX_ROOTS`` = SPX/SPY/QQQ)
    when not given. Reads the Convex-fed DB via ``api.positioning.build_positioning``
    (no vendor calls). Rendered entirely server-side (no <script>) so it opens on
    the phone. Opens its own session unless one is passed. Returns the absolute path.
    """
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    roots = tuple(symbols) if symbols else tuple(getattr(settings, "index_roots", None) or _SYMBOLS)
    if session is not None:
        payloads = _collect(session, roots)
    else:
        from trading_intel.memory.db import make_session_factory

        _ensure_fresh(settings, roots)

        with make_session_factory(settings)() as s:
            payloads = _collect(s, roots)

    html = _render_html(payloads)
    if out_path:
        out = Path(out_path).resolve()
    else:
        from trading_intel.timeutils import eastern_now

        # Anchor to the project root (like flow_report._OUT / report_html._REPO_ROOT);
        # the MCP server's CWD is C:\Windows\System32, so a CWD-relative "reports"
        # path wrote to System32\reports and failed with Access denied.
        out = (Path(__file__).resolve().parent.parent / "reports"
               / f"cockpit_{eastern_now():%Y-%m-%d_%H%M}.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return str(out)


def _caption() -> str:
    from trading_intel.timeutils import eastern_now

    return f"Index dealer-positioning cockpit · {eastern_now():%a %H:%M} ET"


def run(
    *,
    symbols: tuple[str, ...] | None = None,
    push: bool = True,
    settings: object = None,
) -> str:
    """Build the cockpit and (optionally) push it to Telegram. Returns the path."""
    from trading_intel.config import get_settings

    settings = settings or get_settings()
    path = build(symbols=symbols, settings=settings)
    if push:
        from trading_intel.clients.telegram import TelegramClient

        sent = TelegramClient(settings).send_document(
            path, caption=_caption()
        )
        log.info("cockpit.pushed", path=path, telegram_sent=sent)
    return path


def main() -> None:
    """Manual/scheduled entrypoint: build the cockpit and push it to Telegram."""
    import argparse

    parser = argparse.ArgumentParser(description="Build the dealer-positioning cockpit report.")
    parser.add_argument("--no-push", action="store_true", help="build only; do not push to Telegram")
    parser.add_argument(
        "--symbols",
        default=",".join(_SYMBOLS),
        help="comma-separated index roots to bake in (default: config INDEX_ROOTS = SPX,SPY,QQQ)",
    )
    args = parser.parse_args()

    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )
    symbols = tuple(s.strip().upper() for s in args.symbols.split(",") if s.strip())
    path = run(symbols=symbols or _SYMBOLS, push=not args.no_push)
    print(f"cockpit written: {path}")


if __name__ == "__main__":
    main()
