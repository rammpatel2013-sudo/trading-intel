"""Citrini's 2027 trade ideas (Citrini Research, report of 2026-12-20), kept as a hand list (created 2026-12-25).

Mithil 2026-12-25 12:29: "add this list of stocks in our letters page like Jaguar with new tab. Buy price is today's
close". 12/25 was a market holiday, so the buy price is the last close, Thursday 2026-12-24. Prices are NEVER typed
here: the buy price is read from equity_bars on that day each time the page is built.

A name = (symbol in equity_bars, company, side). side +1 = bought, -1 = sold short. Foreign names use the FMP spelling
and are priced in their own currency. ``more`` = names the report has beyond the ones we were shown.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

ENTRY_DAY = date(2026, 12, 24)
REPORT_DAY = date(2026, 12, 20)
BENCH = "SPY"


@dataclass(frozen=True)
class Idea:
    group: str
    name: str
    why: str
    names: tuple[tuple[str, str, int], ...] = ()
    more: int = 0
    note: str = ""


def _long(*pairs: tuple[str, str]) -> tuple[tuple[str, str, int], ...]:
    return tuple((s, n, 1) for s, n in pairs)


def _short(*pairs: tuple[str, str]) -> tuple[tuple[str, str, int], ...]:
    return tuple((s, n, -1) for s, n in pairs)


IDEAS: tuple[Idea, ...] = (
    Idea("AI", "AI content and ad tech", "Content gets cheap, attention stays scarce",
         _long(("U", "Unity"), ("RBLX", "Roblox"), ("APP", "AppLovin"), ("LFTO", "Liftoff"), ("ZETA", "Zeta Global"))),
    Idea("AI", "Cheaper memory", "Lower chip costs help device makers",
         _long(("HPQ", "HP"), ("SONO", "Sonos"), ("ZBRA", "Zebra"), ("RMBS", "Rambus"), ("DGII", "Digi")), more=17),
    Idea("AI", "Identity checks", "AI agents raise the need to prove who is human",
         _long(("OSPN", "OneSpan"), ("MITK", "Mitek"), ("YOU", "Clear Secure"), ("WAY", "Waystar"))),
    Idea("AI", "Data center noise control", "Neighbors object to the noise",
         _long(("CECO", "CECO Environmental"), ("SPXC", "SPX Technologies"), ("SMID", "Smith-Midland"))),
    Idea("AI", "Sovereign AI", "Governments step in as buyers",
         _long(("FRMI", "Fermi America"), ("OVH.PA", "OVHcloud"), ("PROX.BR", "Proximus"),
               ("3778.T", "Sakura Internet")), more=10),
    Idea("AI", "Online marketplaces", "Sold too hard on fear of AI",
         _long(("G24.DE", "Scout24"), ("REA.AX", "REA Group"), ("AUTO.L", "Auto Trader"), ("CARG", "CarGurus")), more=9),
    Idea("Cyclicals", "Meatpackers", "Cattle gets cheaper faster than beef",
         _long(("TSN", "Tyson"), ("JBS", "JBS"), ("MBRF3.SA", "MBRF"))),
    Idea("Cyclicals", "Sun Belt apartments", "Little new building ahead",
         _long(("MAA", "Mid-America"), ("CPT", "Camden"), ("NXRT", "NexPoint"))),
    Idea("Cyclicals", "Aggregates", "Pressure from diesel costs fades",
         _long(("VMC", "Vulcan"), ("MLM", "Martin Marietta"), ("CRH", "CRH"), ("AMRZ", "Amrize"),
               ("EXP", "Eagle Materials"))),
    Idea("Cyclicals", "US permitting bill", "Pipelines and geothermal could move faster",
         _long(("MTZ", "MasTec"), ("DTM", "DT Midstream"), ("ORA", "Ormat"), ("FRVO", "Fervo Energy"))),
    Idea("Health", "Gene editing", "First FDA review of editing inside the body, March",
         _long(("PRME", "Prime Medicine"), ("NTLA", "Intellia"), ("CRSP", "CRISPR"), ("BEAM", "Beam")), more=3),
    Idea("Health", "Dental", "Older patients and cosmetic demand",
         _long(("STMN.SW", "Straumann"), ("NVST", "Envista"), ("ALGN", "Align"), ("HSIC", "Henry Schein")), more=8),
    Idea("Health", "Estrogen patches", "More demand than supply", _long(("AMRX", "Amneal"))),
    Idea("Global", "Ukraine de-escalation", "The war discount could shrink",
         _long(("KYIV", "Kyivstar"), ("RBI.VI", "Raiffeisen"), ("VEON", "VEON"), ("WIZZ.L", "Wizz Air")), more=8),
    Idea("Global", "Swedish property", "Good buildings priced under book value",
         _long(("HUFV-A.ST", "Hufvudstaden"), ("FABG.ST", "Fabege"), ("ATRLJ-B.ST", "Atrium Ljungberg"),
               ("WALL-B.ST", "Wallenstam"), ("PLAZ-B.ST", "Platzer"))),
    Idea("Global", "Japan and Korea nuclear", "Idle reactors restart",
         _long(("7711.T", "Sukegawa Electric"), ("052690.KS", "KEPCO E&C"), ("6378.T", "Kimura Chemical")), more=6),
    Idea("Other", "Broadcast spectrum", "TV airwaves rented out for data",
         _long(("GTN", "Gray Media"), ("NXST", "Nexstar"), ("SBGI", "Sinclair"), ("SSP", "Scripps"))),
    Idea("Other", "Online dating", "Tinder's daily users are growing again",
         _long(("MTCH", "Match"), ("GRND", "Grindr"), ("6071.T", "IBJ"))),
    Idea("Other", "CEO pay signals", "Boards set high share price targets",
         _long(("YEXT", "Yext"), ("SMWB", "Similarweb")) + _short(("IEP", "Icahn Enterprises")), more=15),
    Idea("Short", "AI scarcity names", "High prices meet order delays",
         _short(("AAOI", "Applied Opto"), ("SIVE.ST", "Sivers"), ("042700.KS", "Hanmi Semi"),
                ("3081.TWO", "LandMark Opto")), more=3),
    Idea("Short", "Trading cards", "Hard to grow after a boom year",
         _short(("GME", "GameStop"), ("HAS", "Hasbro"), ("EBAY", "eBay"), ("DKS", "Dick's"), ("TGT", "Target"))),
    Idea("Short", "Manchester United", "Could drop out of the top league", _short(("MANU", "Manchester United"))),
    Idea("Short", "Puig", "Leans on one brand, Charlotte Tilbury", _short(("PUIG.MC", "Puig"))),
    Idea("Pairs", "Comcast vs Versant", "Broadband should outlast cable TV",
         _long(("CMCSA", "Comcast")) + _short(("VSNT", "Versant"))),
    Idea("Pairs", "Fund discount", "Fund priced about 23% under what it owns",
         _long(("STEW", "SRH Total Return")) + _short(("BRK-B", "Berkshire B"), ("JPM", "JPMorgan"), ("SPY", "S&P 500 fund")),
         more=4),
    Idea("Macro", "Rates tail hedge", "Pays if markets price in a shock",
         note="Dec 2028 SOFR 100 calls: not a stock, no price here"),
    Idea("Macro", "Weaker yuan", "China eases while the Fed tightens",
         note="Long USDCNY, target 7: not a stock, no price here"),
)


def symbols() -> list[str]:
    return sorted({s for i in IDEAS for s, _, _ in i.names})


def is_foreign(symbol: str) -> bool:
    return "." in symbol


# Foreign bars are in local currency: scans that read every symbol in equity_bars by price or dollar volume leave them out.
FOREIGN = frozenset(s for s in symbols() if is_foreign(s))

_CCY = {"PA": "EUR", "BR": "EUR", "DE": "EUR", "VI": "EUR", "MC": "EUR", "L": "pence", "T": "JPY", "AX": "AUD",
        "SA": "BRL", "SW": "CHF", "ST": "SEK", "KS": "KRW", "TWO": "TWD"}


def currency(symbol: str) -> str:
    return _CCY[symbol.rsplit(".", 1)[1]] if is_foreign(symbol) else "USD"
