"""The words behind each Turn watch sign (2026-12-24): its detail card and the questions every build answers.

Rules, grades and test numbers live in market/turn_checks.py (CHECKS). A number shown here must be in that sign's
``numbers`` there; tests/market/test_turn_checks.py checks it, so the two can't drift apart.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Detail:
    """What the detail card says on the day a sign fires (Mithil 12/24 01:17: "when each fired, better to have details")."""
    means: str                                        # what it says about the market
    then: str                                         # what usually came next, from the test in CHECKS
    watch: str                                        # what to do with it
    wrong: str                                        # what would prove it wrong
    tiles: tuple[tuple[str, str, str], ...]           # number, title, text
    line: float | None = None                         # the rule's line on the sign's own chart
    chart: str = ""                                   # name of that chart


EARLY = "A bottom sign often comes before the low. Let price prove it: a big up day whose next 3 closes hold."
NEW_LOW = "A close at a new low. Then the selling was not finished."
SLOW = "Tighten stops on swing longs and add less. Price can keep rising for weeks after this sign."
DETAILS: dict[str, Detail] = {
    "b_big": Detail("Buyers did not just jump in for one day, they kept the gain. One-day jumps in a falling market usually fade.",
                    "New lows were much rarer than after a big day that failed. Chop in between is normal.",
                    "The low from before the jump is the line that matters. While it holds, dips are tests.",
                    "A close under the low from before the jump.",
                    (("24%", "made a new low", "When it failed: 79%."), ("69%", "higher 60 sessions later", "When it failed: 52%."))),
    "b_rsi": Detail("The S&P has fallen so fast that sellers are stretched. It says stretched, not finished.",
                    "Higher 60 sessions later a bit more often than normal, but a lower low nearly always came first.",
                    EARLY, NEW_LOW,
                    (("77%", "higher 60 sessions later", "Any day in a drop: 67%."), ("85%", "made a lower low first", "So it is early.")), 30, "14-day RSI"),
    "b_vvix": Detail("Demand for crash insurance was extreme and is now fading. The panic part of the drop is easing.",
                     "Higher 60 sessions later a bit more often than on other days in a drop.",
                     EARLY, "VVIX back above its recent peak: the fear came back.",
                     (("80%", "higher 60 sessions later", "Any day in a drop: 72%."), ("30", "past cases", "Since 2006.")), 110, "VVIX"),
    "b_curve": Detail("For days the market paid more for this week's fear than next month's. That just ended, so the urgent fear is gone.",
                      "Only a little better than other days in a drop. It marks calm returning more than a bottom.",
                      EARLY, "9-day VIX back over VIX: the urgent fear is back.",
                      (("84%", "higher 60 sessions later", "Any day in a drop: 80%."), ("37", "past cases", "Since 2011.")), 1.0, "9-day VIX / VIX"),
    "b_breadth": Detail("Sellers gave up on almost everything at once. That often comes near a low, but it can come more than once.",
                        "A small edge over the next 4 weeks, and no better than normal since 2017.",
                        "Look for a 90% up day, or two 80% up days in a row. Buyers coming back as hard is what lows look like.",
                        "A second washout day, or a close at a new low.",
                        (("68%", "higher 4 weeks later", "Any day in a drop: 63%."), ("62", "past cases", "No better since 2017.")), 300, "Rising stocks per 1,000, 5-day average"),
    "b_norse": Detail("The S&P fell to the line 10% under its high, the bull / bear line, and buyers held it for the week.",
                      "Higher 60 sessions later more often than on other days in a drop. Before 1990 it did not help.",
                      "The line is the level to watch at each Friday close. Moves through it during the week do not count.",
                      "A weekly close under the line. One can be survived, a second one is the serious warning.",
                      (("78%", "higher 60 sessions later", "Any day in a drop: 67%."), ("41", "past cases", "Since 1990.")), 0, "S&P distance from the line, %"),
    "b_fixed": Detail("The S&P is falling, but traders stopped paying more for the same protection. Fear is no longer growing.",
                      "A bounce over the next 20 days in most cases. It fails in long bear markets.",
                      "The bottom watch has the steps: watch, wait, bounce, cut.", "Same-strike vol and put skew rising again.",
                      (("75%", "higher 20 days later", "Average +4.25%."), ("21", "past cases", "Since 2019."))),
    "t_breadth": Detail("The index looks healthy only because of its biggest names. The average stock is already in a downtrend.",
                        "Bigger drops followed two to three times as often as normal.",
                        SLOW, "The average stock back over its own 200-day: the rally is broad again.",
                        (("29-39%", "fell 8%+ within 60 days", "Normal: 12.5%."),), 0, "Average stock vs its 200-day, %"),
    "t_norse": Detail("The S&P made a new high and the average stock did not. Fewer stocks are carrying the market.",
                      "An 8% drop followed about three times as often as normal, on few cases.",
                      SLOW, "RSP, the average stock, making its own new high.",
                      (("25%", "fell 8%+ within 40 days", "Normal: 8%."), ("20", "past cases", "Since 2003, so not many.")), -0.5, "Average stock vs its 60-day high, %"),
    "t_curve": Detail("Near the high, traders are paying up for protection now rather than later. Someone is getting nervous early.",
                      "A 5% drop followed more often than normal. For 8% drops there was no difference.",
                      SLOW, "VIX falling back against 3-month VIX while price holds.",
                      (("30%", "fell 5%+ within 40 days", "Normal: 20%."), ("81", "past cases", "Since 2009.")), 0.05, "Change in VIX / VIX3M, 10 days"),
}

# The questions every build answers first (Mithil 12/24), shown on the card.
QA: tuple[tuple[str, str], ...] = (
    ("What is it?", "One table of every sign we use for a top or a bottom in the S&P."),
    ("Why?", "One place to look, instead of five alerts that each tell part of the story."),
    ("How does it work?", "Each sign has its own fixed rule. It stays on for 20 sessions after it fires. Bottom signs count only "
     "when the S&P is 5%+ under its 1-year high, top signs only near the high."),
    ("What data?", "S&P, RSP and QQEW closes (equity_bars), VIX family (vix_data), rising and falling stocks (breadth_snapshots), "
     "and the bottom watch (signals)."),
    ("Where is it saved?", "Table signals, one TURN_WATCH row per session. No new table."),
    ("When does it post?", "Discord, only when a tested sign newly fires or a big-day hold starts, holds or fails. The post opens "
     "with a detail card for that sign: what it means, what usually came next, what to watch, what proves it wrong."),
    ("What does the arrow mean?", "Compared with 5 sessions ago: is the number moving closer to the sign or further away."),
    ("What can go wrong?", "Bottom signs often come early. A sign without today's data says NO DATA and is never guessed."),
    ("Is there a score?", "No. Many signs share the same cause, and adding them up has not been tested."),
    ("How do we add a sign?", "One new line in trading_intel/market/turn_checks.py, graded after a test."),
)
