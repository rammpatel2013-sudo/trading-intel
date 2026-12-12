"""Positions by strike (2026-12-11, Mithil: VS3D screenshot "data verification n visual improvements" + "Rule: never
drop a trade"). Display feed only - descriptors, never signals (rule 4); no new table (rule 8: every number is read
from its owner table at build time and written to a test-page JSON).

For one book session it lists every SPX contract (expiry <= MAX_DTE days, strike within STRIKE_PCT of the close) with:
  oi, cust (customers net, + = long), known (OI whose side was measured) - pos_book_daily
  used  = single-leg tape + decided package legs the book signed with (tape_buy + tape_sell + pkg_buy + pkg_sell)
  seen  = every stored print that day (tas_prints), leg = spread-leg lots, fin = financing / box lots
  vol   = the day's real traded volume (oi_chain_eod cvx_full / cvx_full_set; from 2026-11-23)
  g     = gamma per contract at the session close
so the page can show what traded, what we stored, what we signed and what stays unsigned (grey) - nothing hidden.

Blend (tested read-only 12/11, doc claude/book-every-trade-replay-20261211.md): dealers = -cust + W x naive sign x the
unsigned OI (matched call / put OI at the same strike taken out first: box / conversion financing). On the 12/11 VS3D
shot it matched best (corr +0.63 vs signed +0.19). One screenshot only: W stays fixed at 0.3 until 3-5 more VS checks.
Signing with small prints or vendor-side spread legs made the book worse (0DTE corr +0.56 -> ~0), so they are only
counted here, never signed.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

W_BLEND = 0.3
MAX_DTE = 35  # calendar days of expiries kept in the feed
STRIKE_PCT = 8.0  # strikes within +-8% of the close
KEEP_DAYS = 15  # dated feed files kept
VOL_SOURCES = {"cvx_full": "SPXW", "cvx_full_set": "SPX"}

# VS3D checks done by hand (screenshot digitized vs this book). Shown on the page; add a row per new screenshot.
VS_CHECKS = [
    {
        "vs_shot": "2026-12-11 08:20",
        "book": "2026-12-10",
        "expiries": "12/11-12/18 (8)",
        "signed_corr": 0.19,
        "blend_corr": 0.63,
        "sign_signed": "16/24",
        "sign_blend": "17/24",
        "size_signed": 0.34,
        "size_blend": 0.80,
    },
]

_BOOK_SQL = """
SELECT root, expiry, strike, cp, oi, cust_pos, known, d_oi, tape_buy, tape_sell, pkg_buy, pkg_sell, gamma, spot
  FROM pos_book_daily
 WHERE date = :d AND symbol = 'SPX' AND expiry > :d AND expiry <= :e
"""
_SEEN_SQL = """
SELECT root, expiry, strike, cp, sum(size) AS seen,
       sum(CASE WHEN spread_leg THEN size ELSE 0 END) AS leg,
       sum(CASE WHEN is_financing THEN size ELSE 0 END) AS fin
  FROM tas_prints
 WHERE trade_date = :d AND root IN ('SPX', 'SPXW') AND cp IN ('C', 'P') AND expiry > :d AND expiry <= :e
 GROUP BY root, expiry, strike, cp
"""
_VOL_SQL = """
SELECT source, expiry, strike, cp, max(volume) AS vol
  FROM oi_chain_eod
 WHERE symbol = 'SPX' AND source IN ('cvx_full', 'cvx_full_set') AND ts >= :d AND ts < :d1
   AND expiry > :d AND expiry <= :e
 GROUP BY source, expiry, strike, cp
"""


def _dt(v) -> date:  # noqa: ANN001
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _n(v) -> float:  # noqa: ANN001
    return float(v) if v is not None else 0.0


def book_session(session: Session, day: date) -> date | None:
    """Newest book session on or before ``day`` (row date T = positions after session T)."""
    v = session.execute(
        text("SELECT max(date) FROM pos_book_daily WHERE date <= :d"), {"d": day}
    ).scalar()
    return _dt(v) if v is not None else None


def build(book_rows: list[dict], seen: dict, vol: dict, d: date) -> dict:
    """Pure: the page feed from the book rows + per-contract seen / volume dicts keyed (root, expiry, strike, cp)."""
    spot = next((float(r["spot"]) for r in book_rows if r.get("spot")), None)
    lo, hi = (spot * (1 - STRIKE_PCT / 100), spot * (1 + STRIKE_PCT / 100)) if spot else (0.0, 1e9)
    keys: dict[tuple, dict] = {}
    for r in book_rows:
        k = (r["root"], _dt(r["expiry"]), float(r["strike"]), r["cp"])
        keys[k] = r
    for k in set(seen) | set(vol):
        keys.setdefault(k, {})
    exps = sorted({(k[1], k[0]) for k in keys if lo <= k[2] <= hi})
    eidx = {e: i for i, e in enumerate(exps)}
    rows, tot = [], {"vol": 0.0, "seen": 0.0, "used": 0.0, "leg": 0.0, "fin": 0.0}
    for k, r in keys.items():
        root, exp, strike, cp = k
        if not lo <= strike <= hi:
            continue
        s = seen.get(k, {})
        used = (
            _n(r.get("tape_buy"))
            + _n(r.get("tape_sell"))
            + _n(r.get("pkg_buy"))
            + _n(r.get("pkg_sell"))
        )
        v = _n(vol.get(k))
        row = [
            eidx[(exp, root)],
            strike,
            1 if cp == "C" else 0,
            round(_n(r.get("oi"))),
            round(_n(r.get("cust_pos")), 1),
            round(_n(r.get("known"))),
            round(used),
            round(_n(s.get("seen"))),
            round(_n(s.get("leg"))),
            round(_n(s.get("fin"))),
            round(v),
            round(_n(r.get("d_oi"))),
            float(f"{_n(r.get('gamma')):.6g}"),
        ]
        if row[3] == 0 and row[4] == 0 and row[7] == 0 and row[10] == 0:
            continue
        rows.append(row)
        tot["vol"] += v
        tot["seen"] += _n(s.get("seen"))
        tot["used"] += used
        tot["leg"] += _n(s.get("leg"))
        tot["fin"] += _n(s.get("fin"))
    rows.sort(key=lambda x: (x[0], x[1], x[2]))
    return {
        "session": d.isoformat(),
        "spot": spot,
        "w_blend": W_BLEND,
        "cols": [
            "e",
            "strike",
            "call",
            "oi",
            "cust",
            "known",
            "used",
            "seen",
            "leg",
            "fin",
            "vol",
            "doi",
            "g",
        ],
        "expiries": [{"e": e.isoformat(), "root": root, "dte": (e - d).days} for e, root in exps],
        "rows": rows,
        "day_totals": {k: round(v) for k, v in tot.items()},
        "vol_from": "2026-11-23",
        "vs_checks": VS_CHECKS,
    }


def load(session: Session, d: date) -> dict:
    e = d + timedelta(days=MAX_DTE)
    args = {"d": d, "e": e, "d1": d + timedelta(days=1)}
    book = [dict(r._mapping) for r in session.execute(text(_BOOK_SQL), args)]
    seen = {}
    for r in session.execute(text(_SEEN_SQL), args):
        m = r._mapping
        if m["expiry"] is None or m["strike"] is None:
            continue
        seen[(m["root"], _dt(m["expiry"]), float(m["strike"]), m["cp"])] = {
            "seen": m["seen"],
            "leg": m["leg"],
            "fin": m["fin"],
        }
    vol = {}
    try:
        for r in session.execute(text(_VOL_SQL), args):
            m = r._mapping
            if m["expiry"] is None or m["strike"] is None or m["cp"] not in ("C", "P"):
                continue
            vol[(VOL_SOURCES[m["source"]], _dt(m["expiry"]), float(m["strike"]), m["cp"])] = m[
                "vol"
            ]
    except Exception:  # noqa: BLE001 - volume is extra; the page still shows the book without it
        session.rollback()
    return build(book, seen, vol, d)


def write(
    session: Session,
    day: date,
    data_dir: Path,
    page_src: Path | None = None,
    made: str | None = None,
) -> dict:
    """pos_strikes.json (newest) + pos_strikes_YYYYMMDD.json + index under data_dir/test; copies the page."""
    d = book_session(session, day)
    if d is None:
        return {"found": False}
    feed = load(session, d) | {"made": made or day.isoformat()}
    out = data_dir / "test"
    out.mkdir(parents=True, exist_ok=True)
    body = json.dumps(feed, separators=(",", ":"))
    (out / f"pos_strikes_{d.strftime('%Y%m%d')}.json").write_text(
        body, encoding="utf-8", newline="\n"
    )
    files = sorted(out.glob("pos_strikes_2*.json"))
    for f in files[:-KEEP_DAYS]:
        f.unlink(missing_ok=True)
    days = [f.stem.split("_")[-1] for f in files[-KEEP_DAYS:]]
    newest = days[-1] if days else d.strftime("%Y%m%d")
    if newest == d.strftime("%Y%m%d"):
        (out / "pos_strikes.json").write_text(body, encoding="utf-8", newline="\n")
    (out / "pos_strikes_index.json").write_text(
        json.dumps({"days": [f"{x[:4]}-{x[4:6]}-{x[6:]}" for x in days]}),
        encoding="utf-8",
        newline="\n",
    )
    if page_src is not None and page_src.exists():
        (out / "positions.html").write_text(
            page_src.read_text(encoding="utf-8"), encoding="utf-8", newline="\n"
        )
    return {
        "found": True,
        "session": d.isoformat(),
        "rows": len(feed["rows"]),
        "expiries": len(feed["expiries"]),
        "day_totals": feed["day_totals"],
    }
