"""safe_buy_report.py - created 2026-11-23. "Is it SAFE for new buying?" phone card -> reports/safe_buy.html + Telegram.

Mithil's daily paper sheet (TSX / QQQ / SPY / IWM), filled from our own data every evening
(trading_intel/market/safe_buy.py). Phone rule: everything written into the HTML, no scripts, big text,
no sideways scroll at 390 px. Descriptor only (rule 4) - not a buy or sell signal.

    python scripts/safe_buy_report.py [--date YYYY-MM-DD] [--telegram]
DSM: step on "TI equity daily" (18:45), after the day's bars are in.
"""
from __future__ import annotations

import argparse
import html
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trading_intel.market import safe_buy as sb  # noqa: E402

CSS = """
body{margin:0;background:#0d1117;color:#f0f3f6;font:18px/1.4 -apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:560px;margin:0 auto;padding:14px}
h1{font-size:24px;margin:4px 0 2px}.sub{color:#c9d1d9;font-size:15px;margin-bottom:12px}
.verdict{border-radius:12px;padding:14px;margin:10px 0 16px;font-size:21px;font-weight:700;text-align:center}
.v-no{background:#8b1d1d}.v-part{background:#8a5a00}.v-yes{background:#1f6f3a}
.verdict small{display:block;font-size:15px;font-weight:400;margin-top:4px}
h2{font-size:20px;margin:18px 0 6px}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th{font-size:16px;padding:6px 2px;color:#fff}th.q{text-align:left;width:46%}
td{padding:5px 2px;border-top:1px solid #30363d;font-size:16px}
td.q{color:#e6edf3}td.c{text-align:center}
.b{display:inline-block;width:34px;height:30px;line-height:30px;border-radius:6px;font-weight:700;font-size:19px}
.y{background:#1f8f4a}.n{background:#b42318}.u{background:#57606a}
tr.tot td{font-weight:700;border-top:2px solid #8b949e}
.mood div{padding:8px 0;border-top:1px solid #30363d;font-size:17px}
.tag{font-weight:700;padding:1px 8px;border-radius:6px;margin-right:6px}
.foot{color:#c9d1d9;font-size:14px;margin-top:18px}
"""


def _e(s):
    return html.escape(str(s), quote=True)


def _cell(v):
    if v is True:
        return '<span class="b y">✓</span>'
    if v is False:
        return '<span class="b n">✗</span>'
    return '<span class="b u">–</span>'


def _table(r, part, rows, total=False):
    head = "".join("<th>%s</th>" % _e(s) for s in sb.INDEXES)
    body = []
    for key, label in rows:
        cells = "".join('<td class="c">%s</td>' % _cell(None if r["indexes"][s].get("missing")
                                                       else r["indexes"][s][part].get(key)) for s in sb.INDEXES)
        body.append('<tr><td class="q">%s</td>%s</tr>' % (_e(label), cells))
    if total:
        cells = "".join('<td class="c">%s</td>' % ("no data" if r["indexes"][s].get("missing")
                                                    else "%d/9" % r["indexes"][s]["passed"]) for s in sb.INDEXES)
        body.append('<tr class="tot"><td class="q">Passed</td>%s</tr>' % cells)
    return '<table><tr><th class="q"></th>%s</tr>%s</table>' % (head, "".join(body))


def _tag(ok, yes, no):
    if ok is None:
        return '<span class="tag u">no data</span>'
    return '<span class="tag %s">%s</span>' % ("y" if ok else "n", _e(yes if ok else no))


def render(r) -> str:
    n, ready = r["n_safe"], sum(1 for v in r["indexes"].values() if not v.get("missing"))
    if n == 0:
        cls, head, note = "v-no", "NOT safe for new buying", "None of the indexes passes all 9 checks. Wait."
    elif n < ready:
        cls, head, note = "v-part", "Only partly safe", "%d of %d indexes pass all 9 checks." % (n, ready)
    else:
        cls, head, note = "v-yes", "SAFE for new buying", "Every index passes all 9 checks."
    m = r["mood"]
    mood = []
    v = m.get("vix")
    mood.append("<div>%s VIX %s (8-day EMA %s, 20-day EMA %s). Rising VIX = fear still building.</div>" % (
        _tag(None if not v else not (v["above8"] or v["above20"]), "calming", "rising"),
        "%.1f" % v["vix"] if v else "?", "%.1f" % v["ema8"] if v else "?", "%.1f" % v["ema20"] if v else "?"))
    nl = m.get("new_lows")
    mood.append("<div>%s New 52-week lows (NYSE+Nasdaq stocks): %s. Under 500 = selling has eased.</div>" % (
        _tag(None if not nl or nl["lows"] is None else nl["lows"] < 500, "under 500", "500 or more"),
        _e(nl["lows"]) if nl else "not banked yet"))
    sp = m.get("spike")
    if sp:
        txt = ("Spike of new lows on %s; bounce %s." % (sp["day"], "under way" if sp["bounce"] else "not yet")
               if sp["day"] else "No new-low spike in the last 10 sessions.")
        mood.append("<div>%s %s</div>" % (_tag(sp["bounce"] if sp["day"] else None, "bounce on", "no bounce"),
                                          _e(txt)))
    at = m.get("atr")
    mood.append("<div>%s SPX ATR model (14-day ATR, line 3 ATRs away): SPX %s vs line %s, since %s.</div>" % (
        _tag(None if not at else at["bull"], "BULL", "BEAR"),
        "%.0f" % at["spx"] if at else "?", "%.0f" % at["line"] if at else "?", _e(at["since"]) if at else "?"))
    rt = m.get("ret12m")
    mood.append("<div>%s SPX 12-month return %s (Antonacci: positive = stay in stocks).</div>" % (
        _tag(None if not rt else rt["pct"] > 0, "POSITIVE", "NEGATIVE"), "%+.1f%%" % rt["pct"] if rt else "?"))
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Safe for new buying? %(d)s</title><style>%(css)s</style></head><body><div class="wrap">
<h1>Is it SAFE for new buying?</h1><div class="sub">Close of %(d)s · ✓ yes · ✗ no · – no data</div>
<div class="verdict %(cls)s">%(head)s<small>%(note)s</small></div>
<h2>Safe for new buying? (all 9 must pass)</h2>%(safe)s
<h2>What is the market doing? (weekly trend)</h2>%(trend)s
<h2>Mood of the market</h2><div class="mood">%(mood)s</div>
<div class="foot">Not on this card: DANC model (rules unknown), CNN Fear &amp; Greed (not collected), AAII (the Cboe
put/call ratio is in the bottom checklist). Elder bar: green = trend and momentum both up, red = both down,
blue = mixed. Force Index = price change × volume, smoothed over 13 days. Description of the market, not a trade signal.</div>
</div></body></html>""" % {"d": _e(r["as_of"]), "css": CSS, "cls": cls, "head": _e(head), "note": _e(note),
                           "safe": _table(r, "safe", sb.SAFE_ROWS, total=True),
                           "trend": _table(r, "trend", sb.TREND_ROWS), "mood": "".join(mood)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports" / "safe_buy.html"))
    ap.add_argument("--date")
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args()
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    with make_session_factory(st)() as s:
        r = sb.read(s, date.fromisoformat(a.date) if a.date else None)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(r), encoding="utf-8", newline="\n")
    print("safe_buy_report", r["as_of"], "safe indexes:", r["n_safe"], "->", out)
    if a.telegram:
        from trading_intel.clients.telegram import TelegramClient

        cap = "Safe for new buying? %s - %d of 4 indexes pass" % (r["as_of"], r["n_safe"])
        print("telegram_sent=", TelegramClient(st).send_document(out, caption=cap))


if __name__ == "__main__":
    main()
