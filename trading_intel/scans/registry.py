"""THE list of scans on the charts page (2026-12-22, Mithil "go for all"). One line = one scan = one formula.

Sources: Stockbee = stockbee.blogspot.com 2018-08-09 + 2016; Wish = wishingwealthblog.com (glossary, 2021-12, 2025-05);
Jeff = @jfsrev posts and filter screenshots (ids in project doc claude/live-scan-charts-plan-20261222.md).
V = shares, CAP / FLOAT = millions, SHORT = % of float sold short, SALESG / EPSG = % vs the same quarter a year ago.
Add a scan = add a line here (tests/scans checks that every formula reads and that the page engine agrees).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scan:
    id: str
    who: str
    name: str
    formula: str
    sort: str = "chg"        # index column the list opens on (largest first; "-x" = smallest first)
    top: int = 0             # keep only the first N after sorting (0 = all)
    note: str = ""


STRONG = "(C/C5>=1.2 OR C/C21>=1.3 OR C/C63>=1.5)"

SCANS: tuple[Scan, ...] = (
    Scan("stall", "Stage", "All lined up", "STAGEW=2 AND STAGED=2 AND STAGEH=2 AND C>=5 AND AVGV50>=100000", "rs",
         note="Weekly, daily and 4-hour are all in Stage 2."),
    Scan("stturn", "Stage", "Pullback turning",
         "STAGEW=2 AND STAGED=2 AND STAGEH=2 AND AGEH<=2 AND C>=5 AND AVGV50>=100000", "rs",
         note="Weekly and daily in Stage 2, and the 4-hour went back to Stage 2 on the last day."),
    Scan("my4", "Mithil", "Up 4% on strong volume", "C/C1>=1.04 AND V>AVGV50.1", "chg",
         note="Up 4% or more, with more shares traded than the 50-day average."),
    Scan("mygap", "Mithil", "Gap up 3%", "O/C1>=1.03", "gap", note="Opened 3% or more above yesterday's close."),
    Scan("sb4", "Stockbee", "4% breakout", "C/C1>=1.04 AND V>V1 AND V>=100000", "chg",
         note="Up 4% or more, more volume than the day before."),
    Scan("sbd", "Stockbee", "Dollar breakout", "C-O>=.90 AND V>=100000", "chg",
         note="Closed 90 cents or more above the open; for higher-priced stocks."),
    Scan("sblow", "Stockbee", "Early breakout",
         "MINV3.1>=100000 AND C>=3 AND AVGC7/AVGC65>=1.05 AND C>O AND C>C1 AND C/C1>C1/C2 AND C1/C2<1.02", "ti65",
         note="Already trending, quiet yesterday, starting to move today."),
    Scan("sb9", "Stockbee", "9 million shares", "V>=8900000 AND C>=3", "rvol",
         note="Unusually heavy trading. Sorted by volume against normal, so the unusual ones are on top."),
    Scan("sbti", "Stockbee", "Trend (TI65)", "AVGC7/AVGC65>=1.05 AND C>=3 AND MINV3.1>=100000", "ti65",
         note="7-day average at least 5% above the 65-day average."),
    Scan("sb4d", "Stockbee", "4% breakdown", "C/C1<=.96 AND V>V1 AND V>=100000", "-chg",
         note="Down 4% or more on more volume than the day before."),
    Scan("wglb", "Dr. Wish", "Green line breakout", "C>GL AND C1<=GL AND C>=5", "rvol",
         note="Closed above an all-time high that had stood for 3 months or more."),
    Scan("wnear", "Dr. Wish", "Near the all-time high", "MAXH100>=ATH AND C>.97*MAXH100 AND C>=5 AND AVGV50>=100000",
         "rs", note="All-time high within the last 100 days and still within 3% of it."),
    Scan("wblue", "Dr. Wish", "Blue dot",
         "STOC10.1>20 AND (REF(STOC10.1,1)<20 OR REF(STOC10.1,2)<20) AND MAXH63>=ATH AND C>15 AND V>20000 "
         "AND (C-L)/(H-L)>.5", "rs", note="A leader that dipped hard and is turning up."),
    Scan("wblack", "Dr. Wish", "Black dot",
         "COUNTTRUE(STOC10.1<=25,3)>=1 AND C>C1 AND (C>AVGC30 OR C>XAVGC21) AND RWB=1 AND C>=5 AND AVGV50>=100000",
         "rs", note="Oversold in the last 3 days, up today, back over its 30-day or 21-day line, in an up-trend."),
    Scan("wgreen", "Dr. Wish", "Green dot", "XUP(STOC10.4,STOC10.4.4) AND STOC10.4<50 AND RWB=1 AND C>=5 "
         "AND AVGV50>=100000", "rs", note="Slower stochastic turns up from the lower half, in an up-trend."),
    Scan("wrwb", "Dr. Wish", "Red-white-blue trend", "RWB=1 AND C>=5 AND AVGV50>=100000", "rs",
         note="All six short weekly averages above all six long ones."),
    Scan("j1w", "Jeff Sun", "Strongest 1 week", "C/C5>=1.2 AND AVGV30>=500000 AND CAP>=100", "w1",
         note="Up 20% or more in a week."),
    Scan("j1m", "Jeff Sun", "Strongest 1 month", "C/C21>1 AND AVGV30>=500000 AND CAP>=100", "m1", 100,
         note="The 100 biggest gains over a month."),
    Scan("j3m", "Jeff Sun", "Strongest 3 months", "C/C63>1 AND AVGV30>=500000 AND CAP>=100", "m3", 100,
         note="The 100 biggest gains over three months."),
    Scan("j6m", "Jeff Sun", "Strongest 6 months", "C/C126>1 AND AVGV30>=500000 AND CAP>=100", "m6", 100,
         note="The 100 biggest gains over six months."),
    Scan("jhot", "Jeff Sun", "Hottest, resting",
         "C/C21>1.3 AND C/C5>=.9 AND C/C5<=1.1 AND CAP>=25 AND AVGV60>300000 AND V>100000 AND C>=1 AND FLOAT<=75 "
         "AND ADR5>3", "m1", note="Up 30%+ in a month, quiet this week, few shares available."),
    Scan("jgrow", "Jeff Sun", "Fast growers",
         "SALESG>25 AND EPSG>25 AND C>=1.7*MINL250 AND C>=AVGC50 AND CAP>=300 AND AVGV60>500000 AND FLOAT<=150 "
         "AND ADR21>3", "salesg", note="Sales and earnings up 25%+ from a year ago, 70%+ above the 52-week low."),
    Scan("jrest", "Jeff Sun", "Growers, resting",
         "SALESG>25 AND CAP>=150 AND AVGV60>800000 AND ADR20>3 AND XAVGC10>AVGC20 AND C/C5>=.95 AND C/C5<=1.05 "
         "AND C>AVGC200", "rs", note="Sales up 25%+, up-trend, quiet this week."),
    Scan("jtight", "Jeff Sun", "Tight, inside the strong list",
         f"{STRONG} AND C>=XAVGC5 AND C<=1.05*XAVGC5 AND AVGC10>=AVGC20 AND C/C5<1.05 AND ADR21>3.5 AND AVGV30>=500000",
         "rs", note="A strong stock sitting just above its 5-day average."),
    Scan("jshort", "Jeff Sun", "High short interest", "SHORT>=20 AND ADR20>4 AND FLOAT<=150 AND AVGV30>=500000",
         "short", note="20%+ of the available shares sold short. His exact numbers are not public; these are ours."),
)

BY_ID = {s.id: s for s in SCANS}

# what the page's formula box may use besides prices (name -> plain words)
FIELDS: dict[str, str] = {
    "CAP": "company size, $ millions", "FLOAT": "shares available to trade, millions",
    "SHORT": "% of the float sold short", "SALESG": "sales vs a year ago, %",
    "EPSG": "earnings per share vs a year ago, %",
    "GL": "Dr. Wish's green line price", "ATH": "all-time high (in our history)", "RWB": "1 = red-white-blue up-trend",
    "RS": "1-month strength, 0 to 100", "THRUST": "thrust, -10 to 110", "X50": "normal daily moves above the 50-day",
    "STAGEW": "weekly stage, 1 to 4 (0 = base, side not clear yet)", "STAGED": "daily stage", "STAGEH": "4-hour stage",
    "AGEW": "weeks in the weekly stage", "AGED": "days in the daily stage", "AGEH": "4-hour bars in the 4-hour stage",
}
