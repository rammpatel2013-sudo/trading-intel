"""Theme baskets (created 2026-11-28, build-queue 0n; from the Rhodie House "Macro & Thematic Stacks" pillar).

Hand-kept member lists - edit freely, nothing else needs to change. Names outside the S&P 1500 (small caps such
as AAOI, USAR, LAC, SERV - [stated] 2026-11-28 "Yes" to including them) get daily bars from the theme_baskets
job (equity_bars, same owner table as the 1500). A name with no bars yet is listed as "no bars" on the page and
left out of the basket numbers. Members as of 2026-11-28.
"""

from __future__ import annotations

BASKETS: dict[str, tuple[str, ...]] = {
    "AI Capital": ("NVDA", "AVGO", "AMD", "TSM", "MU", "MRVL", "ANET", "VRT", "SMCI", "DELL", "CEG", "VST", "ETN"),
    "AI Software": ("PLTR", "MSFT", "NOW", "ORCL", "CRM", "SNOW", "DDOG", "MDB", "PATH", "AI"),
    "Cyber": ("CRWD", "PANW", "ZS", "FTNT", "NET", "OKTA", "S", "QLYS", "TENB"),
    "Defense": ("LMT", "RTX", "NOC", "GD", "LHX", "HII", "LDOS", "KTOS", "AVAV"),
    "Medical AI": ("ISRG", "TEM", "GEHC", "VEEV", "RXRX", "SDGR"),
    "Photonics": ("COHR", "LITE", "CIEN", "FN", "AAOI", "IPGP", "CRDO"),
    "Robotics": ("ISRG", "TER", "ROK", "ZBRA", "SYM", "SERV", "RR"),
    "Critical Minerals": ("MP", "FCX", "ALB", "SQM", "LAC", "USAR", "UUUU"),
    "Shipping & Energy": ("XOM", "CVX", "OXY", "SLB", "FRO", "STNG", "DHT", "INSW", "ZIM"),
}

BENCH = "SPY"


def all_names() -> list[str]:
    return sorted({s for v in BASKETS.values() for s in v})
