"""Beta-reset monitor (Phase 5 B1, 2026-11-04) — pure, no I/O.

Mithil's rule: timing low beta is hard, so wait for the moment low beta finally
breaks (correlations -> 1) and check that high beta holds up vs the market AND vs
its own beta. That washout is the reset. Spec: project doc
``claude/beta-reset-build-plan.md``.

Q1 "has low beta broken?" — three checks, each on SPLV (S&P low volatility):
  absolute    SPLV >= 3% off its 20-day high while SPX is down on the week
  relative    SPLV/SPX made a 60-day high within the last 20 sessions and now
              closes below its 20-day average (the hedge stopped working)
  correlation SPLV's 20-day beta to SPX >= its 1-year median + 1 sd, OR the
              COR3M 5-day change is in the top decile of the last year
  state = broken (3/3) · breaking (2/3) · intact
Q2 "did high beta hold?" — SPHB (S&P high beta) residual vs SPX using a beta
  FROZEN the day before the episode started (a live beta absorbs the very
  outperformance being measured). Cumulative residual >= 0 -> holding.
Context — Cboe correlation skew: COR10D (upside wing) / COR90D (downside wing).
Q3 (EPS revision breadth by cohort) needs SPHB/SPLV constituents — not built yet.
Q4 "is credit confirming?" (2026-12-01) — HYG/IEI (junk bonds vs safe 3-7y Treasuries):
  calm     ratio at or above its 20-day average (lenders relaxed)
  nervous  below its 20-day average
  panic    down >= 2.3% over 20 sessions (bottom 5% of 2016-2026)
  turning  ratio at or above its own 5-day average (stopped falling)
  verdict = label + credit. 2016-12 .. 2026-11 check (SPX next 20 sessions, overlapping days):
  reset-forming days with credit calm 79% up, avg worst dip -1.3% (n 53); with credit still
  falling 58% up, avg worst dip -4.3%, worst -27.6% (n 43, incl. Feb 2020). Project doc
  ``claude/beta-reset-credit-20261201.md``.

Descriptor only (rule 4): states, never signals.
"""

from __future__ import annotations

import math
import statistics as stx
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date

ABS_OFF_HIGH = -0.03
HIGH_WIN = 20
REL_HIGH_WIN = 60
REL_MA = 20
BETA_WIN = 20
FROZEN_BETA_WIN = 60
YEAR = 252
COR_CHG_DAYS = 5
COR_TOP = 0.90
IDLE_RESID_WIN = 20  # no episode: residual over the last 20 sessions, beta frozen before it
CREDIT_MA = 20
CREDIT_CHG = 20
CREDIT_PANIC = -0.023  # HYG/IEI 20-session change at or below this = panic (5th pctile 2016-2026)
CREDIT_TURN = 5


@dataclass(slots=True)
class BetaResetRow:
    date: date
    spx: float
    splv: float
    sphb: float
    cor3m: float | None = None
    cor10d: float | None = None
    cor90d: float | None = None
    cor_skew_ratio: float | None = None
    splv_off_high: float | None = None
    spx_wk: float | None = None
    abs_break: bool = False
    rel_break: bool = False
    splv_beta20: float | None = None
    beta_hi: bool = False
    cor_jump: bool = False
    corr_break: bool = False
    low_beta_state: str = "intact"
    episode_start: date | None = None
    beta_frozen: float | None = None
    sphb_resid: float | None = None
    high_beta_state: str = "n/a"
    label: str = "no reset"
    hyg_iei: float | None = None
    credit_vs_ma: float | None = None
    credit_chg20: float | None = None
    credit_state: str | None = None
    credit_turning: bool | None = None
    verdict: str | None = None

    def as_dict(self) -> dict:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, date):
                d[k] = v.isoformat()
            elif isinstance(v, float):
                d[k] = round(v, 5)
        return d


def _rets(px: Sequence[float]) -> list[float]:
    return [math.log(px[i] / px[i - 1]) for i in range(1, len(px))]


def _beta(y: Sequence[float], x: Sequence[float]) -> float | None:
    n = len(x)
    if n < 5:
        return None
    mx, my = sum(x) / n, sum(y) / n
    vx = sum((a - mx) ** 2 for a in x)
    if vx <= 1e-14:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / vx


def compute(
    spx: dict[date, float],
    splv: dict[date, float],
    sphb: dict[date, float],
    cor: dict[str, dict[date, float]] | None = None,
    hyg: dict[date, float] | None = None,
    iei: dict[date, float] | None = None,
) -> list[BetaResetRow]:
    """Rows on the common SPX/SPLV/SPHB calendar, ascending. ``cor`` keys: COR3M/COR10D/COR90D.

    ``hyg`` / ``iei`` (optional) add the credit leg; rows without both closes keep credit None."""
    cor = cor or {}
    credit = _credit(hyg or {}, iei or {})
    days = sorted(
        d for d in set(spx) & set(splv) & set(sphb) if spx[d] > 0 and splv[d] > 0 and sphb[d] > 0
    )
    P = [spx[d] for d in days]
    L = [splv[d] for d in days]
    H = [sphb[d] for d in days]
    rP, rL, rH = [0.0] + _rets(P), [0.0] + _rets(L), [0.0] + _rets(H)
    ratio = [l / p for l, p in zip(L, P)]
    c3 = cor.get("COR3M", {})
    c3_chg_hist: list[float] = []
    beta_hist: list[float] = []
    rows: list[BetaResetRow] = []
    episode: int | None = None
    for i, d in enumerate(days):
        r = BetaResetRow(date=d, spx=P[i], splv=L[i], sphb=H[i])
        r.cor3m = c3.get(d)
        r.cor10d = cor.get("COR10D", {}).get(d)
        r.cor90d = cor.get("COR90D", {}).get(d)
        if r.cor10d and r.cor90d:
            r.cor_skew_ratio = r.cor10d / r.cor90d
        if i >= HIGH_WIN:
            r.splv_off_high = L[i] / max(L[i - HIGH_WIN + 1 : i + 1]) - 1.0
        if i >= 5:
            r.spx_wk = P[i] / P[i - 5] - 1.0
        r.abs_break = bool(
            r.splv_off_high is not None and r.splv_off_high <= ABS_OFF_HIGH and (r.spx_wk or 0) < 0
        )
        if i >= REL_HIGH_WIN + REL_MA:
            ma = sum(ratio[i - REL_MA + 1 : i + 1]) / REL_MA
            recent_hi = any(
                ratio[j] >= max(ratio[j - REL_HIGH_WIN + 1 : j + 1])
                for j in range(i - REL_MA + 1, i + 1)
            )
            r.rel_break = recent_hi and ratio[i] < ma
        if i >= BETA_WIN:
            r.splv_beta20 = _beta(rL[i - BETA_WIN + 1 : i + 1], rP[i - BETA_WIN + 1 : i + 1])
            if r.splv_beta20 is not None:
                hist = beta_hist[-YEAR:]
                if len(hist) >= 60:
                    r.beta_hi = r.splv_beta20 >= stx.median(hist) + stx.pstdev(hist)
                beta_hist.append(r.splv_beta20)
        # COR3M 5-day change vs the last year of 5-day changes
        prev = days[i - COR_CHG_DAYS] if i >= COR_CHG_DAYS else None
        if prev is not None and r.cor3m is not None and c3.get(prev) is not None:
            chg = r.cor3m - c3[prev]
            if len(c3_chg_hist) >= 60:
                h = sorted(c3_chg_hist[-YEAR:])
                r.cor_jump = chg >= h[int(COR_TOP * (len(h) - 1))]
            c3_chg_hist.append(chg)
        r.corr_break = r.beta_hi or r.cor_jump
        n = int(r.abs_break) + int(r.rel_break) + int(r.corr_break)
        r.low_beta_state = "broken" if n == 3 else "breaking" if n == 2 else "intact"

        # episode bookkeeping: opens on the first non-intact day, closes after 10 intact days
        if r.low_beta_state != "intact":
            if episode is None:
                episode = i
        elif (
            episode is not None
            and all(x.low_beta_state == "intact" for x in rows[-9:])
            and len(rows) >= 9
        ):
            episode = None
        start = episode if episode is not None else max(1, i - IDLE_RESID_WIN + 1)
        r.episode_start = days[episode] if episode is not None else None
        b0, b1 = start - FROZEN_BETA_WIN, start  # beta window ends the day BEFORE the start
        if b0 >= 1:
            r.beta_frozen = _beta(rH[b0:b1], rP[b0:b1])
        if r.beta_frozen is not None:
            r.sphb_resid = sum(rH[j] - r.beta_frozen * rP[j] for j in range(start, i + 1))
            r.high_beta_state = "holding" if r.sphb_resid >= 0 else "lagging"
        if r.low_beta_state == "broken" and r.high_beta_state == "holding":
            r.label = "RESET"
        elif r.low_beta_state != "intact" and r.high_beta_state == "holding":
            r.label = "reset forming"
        elif r.low_beta_state != "intact":
            r.label = "low beta breaking, high beta not holding"
        c = credit.get(d)
        if c is not None:
            r.hyg_iei, r.credit_vs_ma, r.credit_chg20, r.credit_state, r.credit_turning = c
        r.verdict = verdict(r.label, r.credit_state, r.credit_turning)
        rows.append(r)
    return rows


def _credit(
    hyg: dict[date, float], iei: dict[date, float]
) -> dict[date, tuple[float, float | None, float | None, str | None, bool | None]]:
    """HYG/IEI per day -> (ratio, vs 20-day avg, 20-session change, state, turning)."""
    days = sorted(d for d in set(hyg) & set(iei) if hyg[d] > 0 and iei[d] > 0)
    r = [hyg[d] / iei[d] for d in days]
    out: dict = {}
    for i, d in enumerate(days):
        vs = chg = st = turn = None
        if i >= CREDIT_MA - 1:
            vs = r[i] / (sum(r[i - CREDIT_MA + 1 : i + 1]) / CREDIT_MA) - 1.0
        if i >= CREDIT_CHG:
            chg = r[i] / r[i - CREDIT_CHG] - 1.0
        if vs is not None and chg is not None:
            st = "calm" if vs >= -1e-9 else "panic" if chg <= CREDIT_PANIC else "nervous"
            turn = r[i] >= sum(r[i - CREDIT_TURN + 1 : i + 1]) / CREDIT_TURN
        out[d] = (r[i], vs, chg, st, turn)
    return out


def verdict(label: str, credit_state: str | None, turning: bool | None) -> str:
    """Stock label + credit in one plain line (label alone when there is no credit data)."""
    if credit_state is None:
        return label
    if label in ("RESET", "reset forming"):
        if credit_state == "calm":
            return f"{label} · credit confirms"
        if turning:
            return f"{label} · credit turning up"
        return f"{label} · credit still falling - wait"
    if label.startswith("low beta breaking") and credit_state == "panic" and not turning:
        return "risk-off · credit falling hard"
    if credit_state == "panic":
        return f"{label} · credit stress"
    return label


def credit_words(state: str | None, turning: bool | None) -> str:
    """One plain sentence for the credit leg."""
    if state == "calm":
        return "Yes - junk bonds are keeping up with safe Treasuries (lenders relaxed)."
    if turning:
        return (
            "Getting better - junk bonds were slipping vs safe Treasuries "
            "but are ticking back up."
        )
    if state == "panic":
        return "No - junk bonds are falling hard vs safe Treasuries (lenders scared)."
    return "No - junk bonds are slipping vs safe Treasuries (lenders getting nervous)."


def simple_read(r: BetaResetRow | None) -> dict:
    """Plain-English card for the cockpit: a headline plus three yes/no answers."""
    if r is None:
        return {"headline": "No data yet.", "answers": []}
    lo_ok = r.low_beta_state != "intact"
    hi_ok = r.high_beta_state == "holding"
    cr_ok = r.credit_state == "calm" or bool(r.credit_state and r.credit_turning)
    answers = [
        {
            "q": "Have the safe stocks finally cracked?",
            "ok": lo_ok,
            "a": (
                "Yes - even the safe, low-beta stocks are being sold. That is the flush."
                if lo_ok
                else "No - money is still hiding in safe, low-beta stocks."
            ),
        },
        {
            "q": "Are the risky stocks holding up?",
            "ok": hi_ok,
            "a": (
                "Yes - high-beta stocks are doing better than their usual swing says."
                if hi_ok
                else "No - high-beta stocks are doing worse than their usual swing says."
            ),
        },
    ]
    if r.credit_state:
        answers.append(
            {
                "q": "Is the bond market calm?",
                "ok": cr_ok,
                "a": credit_words(r.credit_state, r.credit_turning),
            }
        )
    n = sum(a["ok"] for a in answers)
    if r.label == "RESET" and n == len(answers):
        head = "RESET: the flush is done and the bond market agrees. Best odds for buying risk."
    elif r.label in ("RESET", "reset forming") and not cr_ok:
        head = "Stocks look like a flush, but the bond market is still falling. Wait."
    elif r.label in ("RESET", "reset forming"):
        head = "A reset is forming. Watch for the safe stocks to finish cracking."
    elif r.credit_state == "panic":
        head = "No reset, and the bond market is under stress. Stay careful."
    else:
        head = "No reset. Safe stocks are still the hiding place - not the moment to buy risk yet."
    return {"headline": head, "answers": answers, "score": f"{n}/{len(answers)}"}


def plain_read(r: BetaResetRow | None) -> str:
    if r is None:
        return "No SPLV/SPHB history yet."
    parts = [
        f"Low beta (SPLV) is {r.low_beta_state}: "
        f"{'≥3% off its 20-day high in a down week' if r.abs_break else 'not falling with the market'}; "
        f"{'the low-beta hedge stopped working vs SPX' if r.rel_break else 'still holding vs SPX'}; "
        f"{'correlation is spiking' if r.corr_break else 'correlation normal'}."
    ]
    if r.sphb_resid is not None:
        where = (
            f"since {r.episode_start.isoformat()}"
            if r.episode_start
            else "over the last 20 sessions"
        )
        parts.append(
            f"High beta (SPHB) is {r.high_beta_state} vs its own beta ({r.beta_frozen:.2f}, frozen before the window): "
            f"{r.sphb_resid * 100:+.2f}% residual {where}."
        )
    if r.cor10d and r.cor90d:
        parts.append(
            f"Correlation skew COR10D/COR90D = {r.cor10d:.1f}/{r.cor90d:.1f} — the downside wing is what spikes when "
            f"correlations go to 1."
        )
    if r.credit_state:
        parts.append(
            f"Credit (HYG/IEI) is {r.credit_state}"
            f"{', turning up' if r.credit_turning and r.credit_state != 'calm' else ''}: "
            f"{(r.credit_vs_ma or 0) * 100:+.2f}% vs its 20-day average, "
            f"{(r.credit_chg20 or 0) * 100:+.2f}% over 20 sessions."
        )
    v = r.verdict or r.label
    parts.append(f"Overall: {v.upper() if v == 'RESET' else v}.")
    return " ".join(parts)
