# ruff: noqa: E501, RUF001, RUF002
"""day_plan_card - the SPX day plan as ONE picture for Discord (2026-12-20, Mithil 12/20 "I need this build and
posted into discord"; the layout follows the 12/18 dry run he approved: levels, IF / THEN, the plan's own caveat).

Input = the plan dict from ``synthesis/day_plan.build`` (+ Doc's parsed letter and the previous build, both
optional). Output = a 1080 px wide PNG (height follows the text) and a short Discord message. Descriptor only:
no signals row, no alert (rule 4). Pillow only, no scripts, no network.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from trading_intel.synthesis import day_plan as dp

W = 1080
M = 40
BG = (15, 20, 25)
FG = (216, 222, 228)
DIM = (154, 165, 177)
GOLD = (242, 193, 78)
LINE = (59, 68, 82)
COL = {"g": (126, 231, 135), "r": (255, 93, 115), "n": (154, 165, 177), "a": (242, 193, 78)}
ROWS = ("lean", "lid", "gate", "anchor", "chop", "fast", "uppath", "downpath", "rails", "overnight")
LABEL = {"uppath": "Up path", "downpath": "Down path", "rails": "Rails ±1×", "overnight": "Overnight"}


def _font(size: int, bold: bool = True):  # noqa: ANN202
    """DejaVu, else Liberation / FreeSans, else Arial (Windows), else Pillow's own scalable font."""
    from PIL import ImageFont

    names = (
        ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "arialbd.ttf")
        if bold else
        ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "arial.ttf")
    )
    for f in names:
        try:
            return ImageFont.truetype(f, size)
        except Exception:  # noqa: S112
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _wrap(dr: Any, text: str, font: Any, width: int) -> list[str]:  # noqa: ANN401
    out: list[str] = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split():
            t = word if not cur else cur + " " + word
            if dr.textlength(t, font=font) <= width:
                cur = t
            else:
                if cur:
                    out.append(cur)
                cur = word
        out.append(cur)
    return out or [""]


def rows(plan: Mapping, doc: Mapping | None) -> list[tuple[str, str, str]]:
    """(label, ours, Doc's) for the rows worth a picture; '–' rows are dropped."""
    out: list[tuple[str, str, str]] = []
    for role, ours, theirs in dp.rows_side_by_side(dict(plan), doc):
        if role not in ROWS or not ours or ours == "–":
            continue
        out.append((LABEL.get(role) or dp.ROLE_NAME.get(role, role), ours, theirs if theirs not in ("–", "") else ""))
    return out


def scenarios(plan: Mapping) -> list[Mapping]:
    return [x for x in plan.get("scenarios") or [] if x.get("if") != "CAVEAT"]


def caveat(plan: Mapping) -> str:
    for x in plan.get("scenarios") or []:
        if x.get("if") == "CAVEAT":
            return str(x.get("then") or "")
    return ""


def render(plan: Mapping, doc: Mapping | None, path: Path, changed: list[str] | None = None) -> Path:
    """Draw the card. Two passes: measure, then paint, so the height follows the text."""
    from PIL import Image, ImageDraw

    f_t, f_s, f_h = _font(44), _font(26, False), _font(28)
    f_l, f_b, f_if, f_sm = _font(26), _font(25, False), _font(27), _font(22, False)
    meas = ImageDraw.Draw(Image.new("RGB", (W, 10)))
    inner = W - 2 * M
    has_doc = any(r[2] for r in rows(plan, doc))
    c_label, c_ours = 170, (400 if has_doc else inner - 170)
    c_doc = inner - c_label - c_ours - 20

    def cmds() -> list[tuple]:
        c: list[tuple] = []
        y = 34
        c.append(("t", M, y, f"SPX PLAN {plan.get('when') or ''}  ·  {dp._k(plan.get('spot'))}", f_t, FG))
        y += 58
        sub = f"{plan.get('regime_word') or ''}  ·  straddle {plan.get('straddle')}  ·  {plan.get('basis') or ''}"
        for ln in _wrap(meas, sub, f_s, inner):
            c.append(("t", M, y, ln, f_s, DIM))
            y += 34
        if changed:
            y += 4
            for ln in _wrap(meas, "Changed: " + "; ".join(changed), f_b, inner):
                c.append(("t", M, y, ln, f_b, GOLD))
                y += 32
        y += 12
        c.append(("l", y))
        y += 18
        c.append(("t", M, y, "LEVELS" + ("   (ours | Doc's)" if has_doc else ""), f_h, GOLD))
        y += 46
        for lab, ours, theirs in rows(plan, doc):
            lo = _wrap(meas, ours, f_b, c_ours)
            ld = _wrap(meas, theirs, f_sm, c_doc) if theirs and has_doc else []
            c.append(("t", M, y, lab, f_l, FG))
            for i, ln in enumerate(lo):
                c.append(("t", M + c_label, y + i * 31, ln, f_b, FG))
            for i, ln in enumerate(ld):
                c.append(("t", M + c_label + c_ours + 20, y + 3 + i * 28, ln, f_sm, DIM))
            y += max(len(lo) * 31, len(ld) * 28) + 14
        y += 4
        c.append(("l", y))
        y += 18
        c.append(("t", M, y, "IF / THEN", f_h, GOLD))
        y += 46
        for x in scenarios(plan):
            col = COL.get(x.get("c"), DIM)
            li = _wrap(meas, x.get("if", ""), f_if, inner - 26)
            lt = _wrap(meas, x.get("then", ""), f_b, inner - 26) if x.get("then") else []
            h = len(li) * 34 + len(lt) * 31
            c.append(("bar", M, y, y + h, col))
            for i, ln in enumerate(li):
                c.append(("t", M + 26, y + i * 34, ln, f_if, col))
            for i, ln in enumerate(lt):
                c.append(("t", M + 26, y + len(li) * 34 + i * 31, ln, f_b, FG))
            y += h + 22
        cv = caveat(plan)
        if cv:
            c.append(("l", y))
            y += 16
            for ln in _wrap(meas, "Caveat: " + cv, f_sm, inner):
                c.append(("t", M, y, ln, f_sm, DIM))
                y += 28
        y += 6
        c.append(("t", M, y, "A map of levels, not a signal. Break = SPX, SPY and QQQ together.", f_sm, DIM))
        y += 40
        c.append(("h", y))
        return c

    cm = cmds()
    height = int(cm[-1][1])
    img = Image.new("RGB", (W, height), BG)
    dr = ImageDraw.Draw(img)
    for c in cm[:-1]:
        if c[0] == "t":
            dr.text((c[1], c[2]), c[3], font=c[4], fill=c[5])
        elif c[0] == "l":
            dr.line([(M, c[1]), (W - M, c[1])], fill=LINE, width=2)
        elif c[0] == "bar":
            dr.rectangle([c[1], c[2], c[1] + 8, max(c[3] - 6, c[2] + 6)], fill=c[4])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path


def discord_text(plan: Mapping, changed: list[str] | None = None) -> str:
    """The message above the picture: one headline, the lean, what changed. Under 600 characters."""
    s = f"**SPX plan {plan.get('when') or ''}** · SPX {dp._k(plan.get('spot'))} · {plan.get('regime_word') or ''}"
    if plan.get("lean"):
        s += f"\nLean: {plan['lean']}"
    if changed:
        s += "\nChanged: " + "; ".join(changed)
    return s[:600]
