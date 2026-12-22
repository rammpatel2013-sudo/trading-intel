"""get_position_book - created 2026-11-30 (X-harvest build R1). Big lines (R4) and quiet builds (R2) = positions/lines.py.
get_far_builds - 2026-12-15: far-dated SPX builds, every expiry, unsigned (positions/far_builds.py).

Reads pos_book_daily (the OI-anchored signed SPX book) for one session and returns, in plain numbers:
  * dealer gamma by days to expiry, SIGNED (our book) next to NAIVE (calls +, puts -), $bn per 1%,
  * the score against VolSignals' disclosed positions (trading_intel/positions/labels.py) and their tenor signs.
Read-only. Descriptor, not a signal (rule 4).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from trading_intel.positions import labels as LB

_ROWS = """
SELECT date, root, expiry, strike, cp, oi, cust_pos, confidence, gamma, spot, mm_gamma_usd_1pct,
       naive_mm_gamma_usd_1pct, player_slug
  FROM pos_book_daily WHERE symbol = 'SPX' AND date = :d
"""


def _latest(session: Session, day: date | None) -> date | None:
    q = "SELECT max(date) FROM pos_book_daily WHERE symbol = 'SPX'" + (
        " AND date <= :d" if day else ""
    )
    v = session.execute(text(q), {"d": day} if day else {}).scalar()
    return v if (v is None or isinstance(v, date)) else date.fromisoformat(str(v)[:10])


def summarize(rows: list[dict], day: date, labels_book: dict | None = None) -> dict[str, Any]:
    """Pure: rows = pos_book_daily dicts for one session."""
    signed: dict[str, float] = {}
    naive: dict[str, float] = {}
    for r in rows:
        b = LB.tenor_bucket((r["expiry"] - day).days)
        signed[b] = signed.get(b, 0.0) + (r.get("mm_gamma_usd_1pct") or 0.0)
        naive[b] = naive.get(b, 0.0) + (r.get("naive_mm_gamma_usd_1pct") or 0.0)
    spot = next((r["spot"] for r in rows if r.get("spot")), None)
    order = ("1-7", "8-21", "22-45", "46-90", "91-180", ">180")
    split = {b: round(signed[b] / 1e9, 2) for b in order if b in signed}
    out = {
        "found": True,
        "date": str(day),
        "spot": spot,
        "dealer_gamma_bn_1pct": {
            "signed": round(sum(signed.values()) / 1e9, 2),
            "naive": round(sum(naive.values()) / 1e9, 2),
            "volsignals": LB.VS_TOTAL_GAMMA_BN.get(day),
        },
        "by_days_to_expiry_signed": split,
        "by_days_to_expiry_naive": {b: round(naive[b] / 1e9, 2) for b in order if b in naive},
        "tenor_vs_volsignals": LB.tenor_check(split),
        "note": "Signed = our OI-anchored book (customers' side from tape + packages + named players). "
        "Naive = dealers long every call, short every put. Descriptor, not a signal.",
    }
    if labels_book is not None:
        out["volsignals_label_score"] = LB.score(labels_book)
    return out


def position_book(session: Session, day: date | None = None) -> dict[str, Any]:
    d = _latest(session, day)
    if d is None:
        return {"found": False, "reason": "pos_book_daily is empty"}
    rows = [dict(r._mapping) for r in session.execute(text(_ROWS), {"d": d})]
    for r in rows:
        for k in ("expiry",):
            if not isinstance(r[k], date):
                r[k] = date.fromisoformat(str(r[k])[:10])
    lab: dict[tuple, float] = {}
    q = text(
        "SELECT date, expiry, strike, cp, cust_pos FROM pos_book_daily WHERE symbol='SPX' AND date = :d "
        "AND expiry = :e AND strike = :k AND cp = :c"
    )
    for lb in LB.LABELS:
        v = session.execute(
            q, {"d": lb.as_of, "e": lb.expiry, "k": float(lb.strike), "c": lb.cp}
        ).first()
        if v is not None:
            lab[(lb.as_of, lb.expiry, float(lb.strike), lb.cp)] = float(v[4] or 0.0)
    return summarize(rows, d, lab)


def repeat_traders(session: Session, slug: str | None = None, last: int = 15) -> dict[str, Any]:
    q = ("SELECT slug, name, status, description, first_seen, last_seen, n_sightings FROM flow_players "
         "WHERE slug LIKE 'habit-%'" + (" AND slug = :s" if slug else "") + " ORDER BY n_sightings DESC, slug")
    rows = [dict(r._mapping) for r in session.execute(text(q), {"s": slug} if slug else {})]
    out: dict[str, Any] = {"found": bool(rows), "traders": [
        {**r, "first_seen": str(r["first_seen"]), "last_seen": str(r["last_seen"])} for r in rows]}
    if slug and rows:
        t = text("SELECT date, action, structure, cp, expiry, strike, strike2, lots, clips, premium_usd, fingerprint "
                 "FROM flow_player_sightings WHERE player_slug = :s ORDER BY date DESC, lots DESC LIMIT :n")
        out["trades"] = [{**dict(r._mapping), "date": str(r.date), "expiry": str(r.expiry),
                          "time": str(r.fingerprint).split("|")[0]}
                         for r in session.execute(t, {"s": slug, "n": max(1, min(last, 200))})]
    return out


def register(mcp: Any, settings: Any, session_factory: sessionmaker[Session]) -> None:
    @mcp.tool()
    def get_position_book(date: str | None = None) -> dict[str, Any]:
        """SPX dealer position book (signed, from pos_book_daily) for one session (default newest, YYYY-MM-DD).

        Dealer gamma $bn per 1% by days to expiry - signed (our book) vs naive (calls +, puts -) - and how our
        book scores against VolSignals' disclosed positions and tenor signs. Descriptor, not a trade signal.
        """
        day = None if not date else __import__("datetime").date.fromisoformat(date[:10])
        with session_factory() as s:
            return position_book(s, day)

    @mcp.tool()
    def get_repeat_traders(slug: str | None = None, last: int = 15) -> dict[str, Any]:
        """SPX repeat traders found by pattern (nightly, no rule per trader): plain description, days seen, last date.

        With ``slug``: that trader's last trades (date, time, strikes, lots; action 'roll' = short strike moved).
        The tape cannot tell buy from sell on these. About 1 in 5 or fewer could be chance. Descriptor, not a signal.
        """
        with session_factory() as s:
            return repeat_traders(s, slug, last)

    @mcp.tool()
    def name_repeat_trader(slug: str, name: str) -> dict[str, Any]:
        """Give a repeat trader Mithil's name (slug from get_repeat_traders). Use only when he asked for it."""
        from trading_intel.scheduler.jobs.repeat_patterns import rename

        if not slug.startswith("habit-") or not name.strip():
            return {"ok": False, "reason": "slug must start with habit- and the name cannot be empty"}
        with session_factory() as s:
            return {"ok": rename(s, slug, name.strip()), "slug": slug, "name": name.strip()}

    @mcp.tool()
    def get_far_builds(day: str | None = None) -> dict[str, Any]:
        """SPX far-dated builds for one session (default: the newest whose OI change is known), every expiry.

        Upside calls >= 7% over the close / far puts >= 7% under that ADDED >= 2,000 open interest, block opens
        (>= 1,000 traded, >= half opened), the newest session's big far calls still waiting for OI; each with
        Convex buy-sell, our tape lots (% of volume seen), biggest print and the full-chain ledger position.
        Box / conversion legs are left out. NOT signed: on far-dated blocks the aggressor side was the opposite
        of VolSignals 3 of 3 times - ``volsignals_far_labels`` keeps that score. Descriptor, not a signal.
        """
        from trading_intel.positions import far_builds as FB

        d = None if not day else __import__("datetime").date.fromisoformat(day[:10])
        with session_factory() as s:
            out = FB.far_builds(s, d)
            out["volsignals_far_labels"] = FB.label_check(s)
            return out
