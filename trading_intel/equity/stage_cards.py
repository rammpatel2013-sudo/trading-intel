"""Stage cards (2026-12-22): which way each index, sector and theme is moving, from the nightly stage scan.

Reads the ``etfs`` rows of stages.json (built by scheduler/jobs/stage_scan.py), five weekly readings each. No new
number is stored (rule 8) and nothing here is a signal (rule 4). Drawing: report_pages/stage_direction_card.py.

Direction over 4 weeks (Mithil 12/22, "direction of stages is imp"):
    up / down   the stage itself moved the good or the bad way (first reading against the last one), else
                the 0-10 strength moved 2 points or more. Anything smaller = steady.
Themes are picked each week, not from a fixed list (Mithil 12/22, "automatic"): the 3 strongest, the 2 biggest
movers, and chips always. One fund per theme (TWINS are left out), so the same idea is not counted twice.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

WEEKS, STRONG, MOVE = 4, 6, 2
TOP, MOVERS, PINNED = 3, 2, "SMH"
INDEXES = ("SPY", "QQQ", "MDY", "IWM", "RSP")
# second fund for an idea already covered: chips, cyber, biotech x3, banks, oil services, solar, gold, defense x2, builders, real estate
TWINS = {"SOXX", "BUG", "IBB", "PBE", "ARKG", "KRE", "XES", "ICLN", "GDXJ", "ITA", "XAR", "ITB", "SCHH"}
GOOD = {(4, 1), (4, 2), (1, 2), (3, 2)}
BAD = {(2, 3), (3, 4), (2, 4), (1, 4), (1, 3)}
NAMES = {
    "SPY": "S&P 500", "QQQ": "Nasdaq 100", "MDY": "Mid caps", "IWM": "Small caps", "RSP": "Average stock",
    "XLK": "Tech", "XLF": "Financials", "XLV": "Health care", "XLE": "Energy", "XLI": "Industrials", "XLY": "Consumer",
    "XLP": "Staples", "XLU": "Utilities", "XLB": "Materials", "XLRE": "Real estate", "XLC": "Comms",
    "SMH": "Chips", "IGV": "Software", "CIBR": "Cyber", "SKYY": "Cloud", "FDN": "Internet", "ARKK": "Innovation",
    "BOTZ": "Robotics", "XBI": "Biotech", "IHI": "Med devices", "XPH": "Pharma", "IHF": "Care providers",
    "KBE": "Banks", "IAI": "Brokers", "KIE": "Insurance", "KCE": "Capital mkts", "IPAY": "Payments",
    "XOP": "Oil producers", "OIH": "Oil services", "TAN": "Solar", "URA": "Uranium", "XME": "Metals",
    "GDX": "Gold miners", "SIL": "Silver miners", "COPX": "Copper miners", "LIT": "Lithium", "IYT": "Transports",
    "JETS": "Airlines", "PAVE": "Infrastructure", "XHB": "Homebuilders", "XRT": "Retail", "IBUY": "Online retail",
    "BETZ": "Betting", "CNBS": "Cannabis", "PEJ": "Leisure", "PBJ": "Food", "MOO": "Farming", "SHLD": "Defense tech",
    "ROKT": "Space", "PHO": "Water", "IGF": "Global infra",
}


@dataclass(frozen=True)
class Line:
    sym: str
    name: str
    was: int                 # strength 4 weeks ago
    now: int
    stage_was: int
    stage: int
    rank: int

    @property
    def change(self) -> int:
        return self.now - self.was

    @property
    def way(self) -> str:
        return direction(self.stage_was, self.stage, self.change)

    @property
    def strong(self) -> bool:
        return self.now >= STRONG


def stage_no(label: Any) -> int:  # noqa: ANN401
    """'2A-' -> 2, '4B' -> 4, '1/3' (side unknown) and blanks -> 0."""
    t = str(label or "")
    return int(t[0]) if t[:1] in "1234" and "/" not in t and t else 0


def direction(stage_was: int, stage: int, change: int) -> str:
    if (stage_was, stage) in GOOD:
        return "up"
    if (stage_was, stage) in BAD:
        return "down"
    return "up" if change >= MOVE else "down" if change <= -MOVE else "steady"


def line(row: dict[str, Any]) -> Line | None:
    """One ETF row -> Line; None when it has no full 4-week history (a new fund) or no stage yet."""
    h = row.get("hist") or []
    if len(h) <= WEEKS or h[0].get("sw") is None or h[WEEKS].get("sw") is None or not stage_no(h[0].get("stage")):
        return None
    sym = row["sym"]
    return Line(sym, NAMES.get(sym) or str(row.get("name") or sym)[:14], int(h[WEEKS]["sw"]), int(h[0]["sw"]),
                stage_no(h[WEEKS].get("stage")), stage_no(h[0].get("stage")), int(row.get("rank") or 999))


def by_change(lines: list[Line]) -> list[Line]:
    return sorted(lines, key=lambda x: ({"up": 0, "steady": 1, "down": 2}[x.way], -x.change, x.rank))


def pick_themes(themes: list[Line]) -> tuple[list[Line], list[Line], Line | None]:
    """(3 strongest, 2 biggest movers, chips). Ties: strongest by the scan's own rank; movers by a stage change first."""
    top = sorted(themes, key=lambda x: (-x.now, x.rank))[:TOP]
    left = [x for x in themes if x not in top]
    moved = [x for x in left if x.change]
    movers = sorted(moved, key=lambda x: (-abs(x.change), x.stage == x.stage_was, x.rank))[:MOVERS]
    pin = next((x for x in left if x.sym == PINNED and x not in movers), None)
    return top, movers, pin


def build(o: dict[str, Any]) -> dict[str, Any]:
    """stages.json -> everything the cards show."""
    rows = [r for r in o.get("etfs") or [] if (r.get("lev") or 1) == 1]
    got = {r["sym"]: x for r in rows if (x := line(r))}
    cat = {r["sym"]: r.get("cat") for r in rows}
    index = [got[s] for s in INDEXES if s in got]
    sector = by_change([x for s, x in got.items() if cat[s] == "Sectors"])
    themes = [x for s, x in got.items() if cat[s] not in ("Sectors", "Broad") and s not in TWINS]
    top, movers, pin = pick_themes(themes)
    dates = next((r["hist"] for r in rows if r["sym"] == "SPY" and len(r.get("hist") or []) > WEEKS), None)
    checks = {r["sym"]: [bool(x) for x in r.get("checks") or []] for r in rows}
    return {"asof": o.get("asof"), "since": dates[WEEKS]["wk"] if dates else None, "index": index, "sector": sector,
            "top": top, "movers": movers, "pin": pin, "themes": themes, "checks": checks}


def count(lines: list[Line]) -> dict[str, int]:
    return {k: sum(x.way == k for x in lines) for k in ("up", "down", "steady")}


def shown(b: dict[str, Any]) -> list[Line]:
    """Every line on the cards, in card order: index, sector, theme."""
    return [*b["index"], *b["sector"], *b["top"], *b["movers"], *([b["pin"]] if b["pin"] else [])]
