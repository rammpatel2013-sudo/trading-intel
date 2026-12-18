"""Tests for synthesis/day_plan.py v4 (our SPX plan beside Doc's, in the 0DTE card) - 2026-12-17."""
from __future__ import annotations

from trading_intel.synthesis import day_plan as dp

S = 7100.0
IV = 0.20


def _legs(spot: float = S, oi: dict | None = None) -> list[dict]:
    """Calls heavy at 7,150 / 7,200 (long-gamma peaks above), puts heavy at 7,050 and 7,000, a call peak at 7,060
    below (first test A) and 7,030 (B), small everywhere else."""
    oi = oi or {}
    out = []
    for k in range(6900, 7305, 5):
        c = oi.get(("C", k), 100)
        p = oi.get(("P", k), 100)
        out += [{"strike": float(k), "cp": "C", "oi": c, "volume": 0, "vol_buy": 0, "vol_sell": 0},
                {"strike": float(k), "cp": "P", "oi": p, "volume": 0, "vol_buy": 0, "vol_sell": 0}]
    return out


BIG = {("C", 7150): 9000, ("C", 7200): 8000, ("C", 7060): 7000, ("C", 7030): 6000, ("C", 7105): 5000,
       ("P", 7080): 9000}


def test_parity_and_straddle() -> None:
    legs = [{"strike": 7100.0, "cp": "C", "bid": 30.0, "ask": 31.0}, {"strike": 7100.0, "cp": "P", "bid": 20.0, "ask": 21.0},
            {"strike": 7105.0, "cp": "C", "bid": 27.0, "ask": 28.0}, {"strike": 7105.0, "cp": "P", "bid": 22.0, "ask": 23.0}]
    assert dp.parity_spot(legs, 7100.0) == 7110.0
    assert dp.straddle_mid(legs, 7104.0) == 50.0


def test_profile_signs_and_tape() -> None:
    legs = _legs(oi=BIG)
    legs.append({"strike": 7150.0, "cp": "C", "oi": 0, "volume": 0, "vol_buy": 3000, "vol_sell": 100})
    prof = {p["k"]: p for p in dp.profile(legs, S, IV)}
    assert prof[7150.0]["g"] > 0 and prof[7080.0]["g"] < 0
    assert prof[7150.0]["cb"] == 3000
    assert "bought calls" in dp.tape(list(prof.values()), 7150, 7150)


def test_roles_from_profile() -> None:
    prof = dp.profile(_legs(oi=BIG), S, IV)
    r = dp.roles(prof, S, 40.0, 5.0, flip0=7085.0)
    assert r["lid"]["lo"] >= 7105 and r["lid"]["lo"] <= 7150
    assert r["a"]["hi"] <= 7095
    assert r["gate"]["lo"] == 7085
    assert r["fast"]["sign"] == "-"
    assert "chop" in r and r["chop"]["lo"] == r["a"]["hi"] and r["chop"]["hi"] == r["lid"]["lo"]


def test_zone_never_spans_price() -> None:
    prof = dp.profile(_legs(oi={("C", 7095): 9000, ("C", 7100): 9000, ("C", 7105): 9000}), S, IV)
    for z in dp.zones(prof, S, 100, 5):
        assert z["hi"] <= S or z["lo"] > S


def test_build_agreement_and_scenarios() -> None:
    spx = {"spot": S, "step": 5.0, "legs": _legs(oi=BIG)}
    ratio = 710.0 / S
    spy_oi = {(cp, round(k * ratio)): v for (cp, k), v in BIG.items()}
    spy_legs = []
    for k in range(690, 731):
        spy_legs += [{"strike": float(k), "cp": "C", "oi": spy_oi.get(("C", k), 50)},
                     {"strike": float(k), "cp": "P", "oi": spy_oi.get(("P", k), 50)}]
    p = dp.build(spx, {"SPY": {"spot": 710.0, "step": 1.0, "legs": spy_legs, "straddle": 4.0}},
                 {"straddle": 40.0, "one_sigma": 50.0, "regime": "pos", "flip0": 7085.0, "when": "09:45",
                  "basis": "OI", "t_left": 6 / (24 * 365), "prior": {"vah": 7090.0}, "vwap": 7070.0,
                  "overnight": {"high": 7120.0, "low": 7060.0}, "prior_close": 7080.0})
    assert p["found"] and p["rails"] == [7060, 7140] and p["half"] == [7075, 7125]
    assert p["roles"]["lid"]["agree"]["SPY"]["ok"]
    ifs = [x["if"] for x in p["scenarios"]]
    assert ifs[0].startswith("BASE") and any(x.startswith("IF A") for x in ifs) and ifs[-1] == "CAVEAT"
    rows = dict((r, o) for r, o, _ in dp.rows_side_by_side(p, None))
    assert "SPY" in rows["lid"] and rows["rails"].startswith("7,060 / 7,140")
    html = dp.plan_html(p, None)
    assert "Today's plan" in html and "Doc's letter not in yet" in html
    assert "<b>SPX plan 09:45</b>" in dp.telegram_text(p, None, None)


DOC = """🎯 MY READ
LEAN: Green over 7,075
LEVELS & LINES
• 7,165 biggest sticky area
• 7,100 moves speed up through it
• 7,075 the gate
• 7,025 the door. Under it, moves speed up toward 7,000
🔒 BELOW THE LINE
🗂️ CHEAT CARD
Upside: 7,100 → 7,125 / 7,145
Downside: 7,050 → 7,025 → 7,000
AM straddle ~49: 7,005 / 7,105
🗺️ ROAD MAP
Zones:
• 7,095 XYLD lid, until the roll
Above: 7,075 converts → 7,100. Through 7,100 moves speed up
Below: 7,050 gives way → 7,025
🛠️ TRADE CONSTRUCTION
Put side: 6,980 agg
"""


def test_parse_doc_roles_paths_roadmap() -> None:
    d = dp.parse_doc(DOC)
    assert d["lean"] == "Green over 7,075"
    assert d["roles"]["gate"]["lo"] == 7075 and d["roles"]["big"]["lo"] == 7165 and d["roles"]["lid"]["lo"] == 7095
    assert d["roles"]["fast"]["lo"] == 7100
    assert d["rails"] == [7005, 7105] and d["straddle"] == 49
    assert d["uppath"].startswith("7,100") and d["downpath"].startswith("7,050")
    sc = [x["if"] for x in d["scenarios"]]
    assert sc == ["Above: 7,075 converts → 7,100. Through 7,100 moves speed up", "Below: 7,050 gives way → 7,025"]
    assert [x["icon"] for x in d["scenarios"]] == ["▲", "▼"]


def test_changes() -> None:
    a = {"regime": "pos", "roles": {"lid": {"lo": 7150, "hi": 7150}, "a": {"lo": 7060, "hi": 7060}}}
    b = {"regime": "neg", "roles": {"lid": {"lo": 7200, "hi": 7200}}}
    ch = dp.changes(a, b)
    assert ch[0].startswith("gamma long") and "Lid 7,150 → 7,200" in ch and "A 7,060 gone" in ch
    assert dp.changes(None, b) == []
