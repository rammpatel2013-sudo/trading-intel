"""VolSignals position labels - the benchmark for the OI-anchored book (2026-11-30). Pure, no DB.

VolSignals (Cboe participant-tagged data) disclosed who holds these SPX lines; we use them ONLY to score our own
book (pos_book_daily.cust_pos), never as inputs. Source: project doc claude/vs-position-labels.md (weekly X
harvest). ``cust`` = customer net position VolSignals reported (+ long / - short), ``as_of`` = the session it held.
Labels are descriptors for scoring (CLAUDE.md rule 4), not signals.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Label:
    as_of: date
    expiry: date
    strike: float
    cp: str
    cust: float  # customer net contracts per VolSignals (+ long / - short)
    note: str


LABELS: tuple[Label, ...] = (
    Label(
        date(2026, 11, 20), date(2026, 12, 31), 7250, "P", 27200, "year-end put whale (bought Oct)"
    ),
    Label(date(2026, 11, 27), date(2026, 12, 31), 7250, "P", 27000, "year-end put whale, not sold"),
    Label(
        date(2026, 11, 20),
        date(2026, 11, 30),
        7450,
        "C",
        2700,
        "quiet clip build, 445 prints <= 77 lots",
    ),
    Label(date(2026, 11, 23), date(2026, 11, 30), 7450, "C", 0, "closed Monday 9:35-9:50"),
    Label(
        date(2026, 11, 20),
        date(2026, 12, 31),
        6000,
        "P",
        -57284,
        "weekly put-spread seller roll (short)",
    ),
    Label(
        date(2026, 11, 20),
        date(2026, 12, 31),
        5900,
        "P",
        57282,
        "weekly put-spread seller roll (wing)",
    ),
    Label(
        date(2026, 11, 20),
        date(2027, 1, 8),
        5900,
        "P",
        -58303,
        "weekly put-spread seller roll 2 (short)",
    ),
    Label(
        date(2026, 11, 20),
        date(2027, 1, 8),
        5800,
        "P",
        58302,
        "weekly put-spread seller roll 2 (wing)",
    ),
    Label(
        date(2026, 11, 27),
        date(2027, 3, 19),
        6950,
        "P",
        2500,
        "3-expiry print 11/27 11:04 (bought)",
    ),
    Label(
        date(2026, 11, 27), date(2027, 9, 17), 7000, "P", -1500, "3-expiry print 11/27 11:04 (sold)"
    ),
    Label(
        date(2026, 11, 27),
        date(2026, 12, 31),
        7000,
        "P",
        -1000,
        "3-expiry print 11/27 11:04 (sold)",
    ),
    Label(date(2026, 11, 27), date(2027, 3, 19), 8100, "C", 2000, "upside call bought 11/27 12:30"),
    Label(date(2026, 11, 27), date(2027, 6, 17), 9500, "C", 6000, "far upside calls bought 11/27"),
    Label(date(2026, 11, 25), date(2027, 6, 17), 9000, "C", -4000, "far calls sold Tue/Wed"),
    Label(date(2026, 11, 25), date(2027, 1, 15), 8000, "C", -7000, "Jan calls sold Tue/Wed"),
    # 2026-12-06 harvest (claude/x7d-vs-alma-20261206.md): the year-end put whale + Wed add, and the three Jan 8 2027
    # packages (customer bought put spread + call spread(s) struck around the index). Nov 24/25 sizes read off the
    # VS3D Positions-by-Strike bars (+-10%); the 11/30 five-leg print sizes are VS's own table.
    Label(date(2026, 12, 3), date(2026, 12, 31), 7250, "P", 29000, "year-end put whale + 1,400 added Wed 12/2"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7325, "P", -12500, "Jan 8 five-leg 11/30 (put spread, sold leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7350, "P", 12500, "Jan 8 five-leg 11/30 (put spread, bought leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7375, "C", 14000, "Jan 8 five-leg 11/30 (call spreads, bought leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7400, "C", -11000, "Jan 8 five-leg 11/30 (call spread, sold leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7425, "C", -3000, "Jan 8 five-leg 11/30 (call spread, sold leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7075, "P", -14000, "Jan 8 iron 11/25 (put spread, sold leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7100, "P", 13800, "Jan 8 iron 11/25 (put spread, bought leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7125, "C", 11000, "Jan 8 iron 11/25 (call spread, bought leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7150, "P", -6600, "Jan 8 iron 11/24 (put spread, sold leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7200, "C", 4700, "Jan 8 iron 11/24 (call spread, bought leg)"),
    Label(date(2026, 11, 30), date(2027, 1, 8), 7250, "C", -4800, "Jan 8 iron 11/24 (call spread, sold leg)"),
    # 2026-12-15: VS Exhibit 1 "Upside bought far out in time, week of Dec 7" (June-27 calls + call spreads ~29k,
    # 13-25% OTM, ~$65M) - the 12/9 block (tape + Convex both printed it SOLD; project doc
    # claude/far-upside-catch-test-20261215.md). Outside pos_book; scored by far_builds.label_check.
    Label(date(2026, 12, 9), date(2027, 6, 17), 8475, "C", 10000, "June-27 upside bought far out (12/9 block)"),
)

# dealer gamma split by days to expiry VolSignals showed (sign only; Fri 11/27 close)
VS_TENOR_SIGN = {"1-7": -1, "8-21": 1, "22-45": -1, "46-90": -1, "91-180": -1, ">180": -1}
VS_TOTAL_GAMMA_BN = {date(2026, 11, 20): -3.7, date(2026, 11, 27): -4.3, date(2026, 12, 3): -1.45}  # dealer $bn per 1%
# where VolSignals' all-expiry dealer gamma changes sign (next session's expiry left out), index points (2026-12-06 harvest)
VS_FLIP = {date(2026, 12, 3): 7500.0}
# 2026-12-19 (Mithil: "VolSignals is truth for now, keep scoring in background"): VolSignals' dealer vanna at the
# close, as ES contracts dealers trade per +1 implied-vol point (our hedge sign: + = dealers BUY when vol rises).
# Every one is negative = dealers LONG vanna = vol down -> dealers buy. Sources: claude/volsignals-image-findings.md
# (9/04 Vol 006 +1.00bn, 9/11 +2.079bn, 9/14 +1.81bn per vol pt -> ES = bn / (50 x spot)), x7d-vs-alma-20261122
# (11/20 ~1,000 ES), x7d-vs-alma-20261206 (11/30 ~5,000, 12/03 ~3,900 ES per vol pt lower).
VS_VANNA_ES = {date(2026, 9, 4): -2579.0, date(2026, 9, 11): -5430.0, date(2026, 9, 14): -4754.0,
               date(2026, 11, 20): -1000.0, date(2026, 11, 30): -5000.0, date(2026, 12, 3): -3900.0}
# Our naive book (dealers long calls / short puts, all OI) gets the SIGN right on all six but is 14-43x too big;
# the signed book covers <10% of OI and gets the sign wrong on all six (12/19 check). Until a book matches VS, the
# read we show = naive x this scale (median VS / naive over the six). vs_reads re-scores it nightly (vanna_score.json).
VANNA_VS_SCALE = 0.048
# their single-line split on the same day: the Dec 31 7,250P alone vs everything else ($bn per 1%)
VS_LINE_SPLIT = {date(2026, 12, 3): {"line": "2026-12-31 7250P", "line_bn": -1.60, "rest_bn": 0.15}}


def tenor_bucket(dte: int) -> str:
    for hi, name in ((7, "1-7"), (21, "8-21"), (45, "22-45"), (90, "46-90"), (180, "91-180")):
        if dte <= hi:
            return name
    return ">180"


def score(book: dict[tuple, float], labels: tuple[Label, ...] = LABELS) -> dict:
    """``book`` = {(as_of, expiry, strike, cp): our cust_pos}. Side right = same sign (a closed label, cust 0, is right
    when |ours| <= 25% of the opening size or <= 500). Size = ours / theirs for the open ones."""
    rows, right, n = [], 0, 0
    for lb in labels:
        ours = book.get((lb.as_of, lb.expiry, float(lb.strike), lb.cp))
        if ours is None:
            rows.append({"label": lb.note, "theirs": lb.cust, "ours": None, "side_ok": None})
            continue
        n += 1
        if lb.cust == 0:
            ok = abs(ours) <= 500
        else:
            ok = ours * lb.cust > 0
        right += ok
        rows.append(
            {
                "label": lb.note,
                "as_of": str(lb.as_of),
                "contract": f"{lb.expiry} {lb.strike:g}{lb.cp}",
                "theirs": lb.cust,
                "ours": round(ours),
                "side_ok": ok,
                "size_ratio": None if lb.cust == 0 else round(ours / lb.cust, 2),
            }
        )
    return {
        "scored": n,
        "side_right": right,
        "pct": None if not n else round(100 * right / n),
        "rows": rows,
    }


def tenor_check(split: dict[str, float]) -> dict:
    """Our dealer gamma by bucket vs VolSignals' signs: how many buckets carry the same sign."""
    same = [b for b, s in VS_TENOR_SIGN.items() if split.get(b) is not None and split[b] * s > 0]
    return {
        "buckets_same_sign": len(same),
        "of": sum(1 for b in VS_TENOR_SIGN if split.get(b) is not None),
    }
