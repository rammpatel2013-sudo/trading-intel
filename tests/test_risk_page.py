"""Merged Risk page (scripts/risk_page.py + risk_page_html.py) - 2026-11-22. Pure functions, no network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import risk_page as rp  # noqa: E402
import risk_page_html as rh  # noqa: E402


def _risk():
    dates = [f"2025-{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, 29)][:300]
    tile = lambda tid, grp, v, pct, lift: {  # noqa: E731
        "id": tid, "group": grp, "label": tid, "role": "score" if tid == "vix" else "context", "lift5": lift,
        "value": v, "unit": "", "pct": pct, "thr": 25.0, "long": [15 + (i % 20) for i in range(300)], "verdict": ""}
    return {
        "asof": "2026-11-20", "tile_dates": dates,
        "score": {"p5": 0.28, "p10": 0.21, "base5": 0.09, "base10": 0.067, "band_label": "Very high",
                  "inputs": [{"id": "vix", "label": "VIX", "value": 28.4}], "contrib": [0.5],
                  "similar": {"n": 300, "drop_rate": 0.27, "median_worst5": -1.6, "p10_worst5": -5.2}},
        "flags": {"false_allclear": {"on": True, "rate": 0.36}, "fear_release": {"on": False}},
        "hist": [[d, 5000 + i, 0.05 + i / 3000, 0.04, 0, 0] for i, d in enumerate(dates)],
        "tiles": [tile("vix", "score", 28.4, 0.97, 2.7), tile("pct200_low", "breadth", 49.0, 0.5, 2.3),
                  {"id": "kurt_bear", "group": "kurt", "role": "context", "value": 3, "rates": {"3": 0.14, "4": 0.31},
                   "parts": [{"name": "Gamma", "bear": True}, {"name": "Flow", "bear": False}]}],
        "volmon": {"combos": [{"id": "broad", "title": "Broad stress", "meaning": "m", "on": True, "color": "#f00",
                               "stats": {"episodes": 26, "up20": 0.66, "drop5": 0.27}},
                              {"id": "x", "title": "Other", "meaning": "m2", "on": False}]},
    }


def _zones():
    y = {"rank": 0.2, "q10": 1.0, "q25": 1.5, "q75": 2.5, "q90": 3.0, "base5": 0.09,
         "rec": {"top": {"n": 80, "rate": 0.2}, "bottom": {"n": 70, "rate": 0.25}}, "vals": [2.0] * 50, "v2wk": 2.4}
    return {"asof": "2026-11-20", "cards": [
        {"id": "EQ_RATIO", "value": 1.6, "z": -2.8, "year": y, "dates3y": ["2026-01-01"] * 50},
        {"id": "VXN", "value": 40.0, "z": 3.0, "year": {**y, "rank": 0.95}, "dates3y": ["2026-01-01"] * 50}]}


def test_build_order_groups_and_sides(tmp_path):
    o = rp.build(_risk(), {"phase": "TRANSMITTING", "phase5": "RELEASING", "score": {"F": 0, "T": 6, "R": 1},
                           "score5": {"F": 3, "T": 1, "R": 6}, "count": {"F": 8, "T": 7, "R": 7}}, _zones())
    ids = [c["id"] for c in o["cards"]]
    want = [k.split(":")[1] for _, k, *_ in rp.CARDS if k.split(":")[1] in ids]
    assert ids == want                                            # fixed reading order
    eq = next(c for c in o["cards"] if c["id"] == "EQ_RATIO")
    assert eq["two"] and abs(eq["rank"] - 0.8) < 1e-9 and eq["rate"] == 0.25   # both-ends gauge: low end used
    vxn = next(c for c in o["cards"] if c["id"] == "VXN")
    assert vxn["rank"] == 0.95 and vxn["rate"] == 0.2 and vxn["fast"]
    vix = next(c for c in o["cards"] if c["id"] == "vix")
    assert abs(vix["rate"] - 2.7 * 0.09) < 1e-9


def test_page_static_and_plain(tmp_path):
    for name, obj in (("risktab.json", _risk()), ("zonecards.json", _zones()),
                      ("fusetab.json", {"phase": "QUIET", "phase5": "QUIET", "score": {"F": 1, "T": 0, "R": 0},
                                        "score5": {}, "count": {"F": 8, "T": 7, "R": 7}})):
        (tmp_path / name).write_text(json.dumps(obj), encoding="utf-8")
    rp.write(tmp_path)
    page = (tmp_path / "risk.html").read_text(encoding="utf-8")
    assert page.count("<script") == 1                              # one small click-to-enlarge script
    assert "28%" in page and "false all-clear" in page and "Broad stress" in page
    assert "Very high for this year" in page
    assert page.count('class="card"') + page.count('class="card combo"') >= 4


def test_missing_files_still_build(tmp_path):
    rp.write(tmp_path)
    assert "Not built yet tonight" in (tmp_path / "risk.html").read_text(encoding="utf-8")


def test_record_words():
    c = {"id": "x", "rate": 0.27, "base": 0.09, "hi_bad": True, "src": "r", "role": "context"}
    assert "useful warning" in rh.record(c) and "27 times in 100" in rh.record(c)
    assert "not much of a warning" in rh.record({**c, "rate": 0.1})


def test_stage_cards_render(tmp_path):
    st = {"asof": "2026-11-20", "n_members": 3, "counts": {"breakouts": 1, "breakdowns": 0},
          "mix": {"dates": [f"2026-{m:02d}-{d:02d}" for m in range(1, 12) for d in range(1, 26)][:200],
                  "s1": [10.0] * 200, "s2": [40.0] * 200, "s3": [30.0] * 200, "s4": [20.0] * 200},
          "cards": [{"id": "STAGE2", "value": 40.0, "z": 0.1, "dates3y": ["2026-01-01"] * 50,
                     "year": {"rank": 0.2, "q10": 20, "q25": 30, "q75": 50, "q90": 60, "base5": 0.06,
                              "rec": {"top": {"n": 40, "rate": 0.05}, "bottom": {"n": 40, "rate": 0.12}},
                              "vals": [40.0] * 50, "v2wk": 38.0}}],
          "breakouts": [{"symbol": "AAA", "sector": "Technology", "ret20": 4.2}], "breakdowns": [],
          "sectors": [{"etf": "XLK", "name": "Technology", "n": 3, "s1": 10, "s2": 40, "s3": 30, "s4": 20, "s2_20d_ago": 30}],
          "rotation": [{"symbol": "XLK", "name": "Technology", "ratio": 101.2, "mom": 100.4, "quadrant": "Leading",
                        "tail": [["2026-11-13", 100.5, 99.8], ["2026-11-20", 101.2, 100.4]], "vs_spy20": 2.1}],
          "weekly": {"asof_week": "2026-11-20", "mix": {"dates": [f"2026-{m:02d}-{d:02d}" for m in range(1, 12) for d in (6, 13, 20, 27)],
                                                       "s1": [20.0] * 44, "s2": [30.0] * 44, "s3": [25.0] * 44, "s4": [25.0] * 44},
                     "new2": [{"symbol": "BBB", "sector": "Health", "rs": 3.1}], "new4": [],
                     "counts": {"new2": 2, "new2_strong": 1, "new4": 0}},
          "industries": [{"name": "Semiconductors", "sector": "Technology", "n": 19, "s2": 0.0, "s4": 84.2, "net": -84.2,
                          "net_20d_ago": -42.1}]}
    for name, obj in (("risktab.json", _risk()), ("zonecards.json", _zones()), ("stagetab.json", st)):
        (tmp_path / name).write_text(json.dumps(obj), encoding="utf-8")
    rp.write(tmp_path)
    risk = (tmp_path / "risk.html").read_text(encoding="utf-8")
    assert "Where stocks are in their cycle" not in risk and "How many stocks are joining in?" not in risk
    page = (tmp_path / "breadth.html").read_text(encoding="utf-8")         # 2026-12-03: breadth cards moved
    assert "How many stocks are joining in?" in page and "Chance the S&amp;P 500 falls" not in page
    for want in ("Where stocks are in their cycle", "Stocks in a rising stage", "Broke out into a rising stage: 1 stocks",
                 "The long-term picture (weekly)", "Started a long-term uptrend and beating the market: 1 stocks"):
        assert want in page
    for want in ("Which sectors are leading", "Sectors by stage", "Industry groups: strongest and weakest",
                 "Semiconductors"):                                       # appetite group stays on the Risk page
        assert want in risk
    assert page.count("<script") == 1


def _flow_inputs():
    from datetime import date, timedelta
    d0 = date(2026, 10, 1)
    dates = [d0 + timedelta(days=i) for i in range(45)]
    closes = [7000 * (1.03 if i == 40 else 1.0) ** 1 + i for i in range(45)]
    path = [{"session": i + 1, "date": f"2026-12-{i + 2:02d}", "rv21": 30 - i, "exposure": 0.3, "flow_usd": i * 2.5e9}
            for i in range(21)]
    vc = {"vol_control_read": {"as_of": "2026-12-01", "rv21": 31.45, "rv21_pctile": 94.4, "exposure_now": 0.318,
                               "calm_month": {"end_flow_usd": 51.3e9, "first_meaningful_buy": "2026-12-07", "path": path},
                               "one_shock_day": {"flow_usd": -7.8e9},
                               "big_days": [{"date": "2026-11-05", "move_pct": -4.36, "leaves_1m": "2026-12-07",
                                             "leaves_3m": "2027-02-08"}]}}
    cta = {"last": 7404.2, "score_100": 4.9, "regime": "flat / mixed",
           "flips": [{"window": "1m", "flip": 7541.4, "now": "short"}, {"window": "12m", "flip": 6812.6, "now": "long"}],
           "key_moves": [{"move_pct": 2.0, "flow_usd": 3.9e9}, {"move_pct": -2.0, "flow_usd": -2.7e9}]}
    lines = {"date": "2026-12-01", "lines": [{"expiry": "2026-12-31", "strike": 7250.0, "cp": "P", "oi": 30431,
                                              "customer_position": 10367.6, "player": "year-end-put-whale"}]}
    vix = [(date(2026, 1, 1), 15.0, 14.0, 17.0, 2.0)] * 300 + [(date(2026, 12, 2), 18.38, 17.77, 20.25, -13.85)]
    return vc, cta, lines, vix, dates, closes


def test_flow_card(tmp_path):
    import risk_page_flow as rf
    fl = rf.assemble(*_flow_inputs())
    assert fl["calm"]["gap"] == round(18.38 - 31.45, 1) and fl["calm"]["rank"] < 0.01
    assert fl["range"]["n2"] == 2 and fl["vc"]["big_days"][0]["leaves_1m"] == "2026-12-07"
    body = rf.flow_body(fl)
    for want in ("Calm gate", "Range gate", "7,541", "7,250", "6,813", "year-end-put-whale", "12/7"):
        assert want in body
    assert rf.flow_body({}) == ""
    for name, obj in (("risktab.json", _risk()), ("zonecards.json", _zones()), ("flowtab.json", fl)):
        (tmp_path / name).write_text(json.dumps(obj, default=str), encoding="utf-8")
    rp.write(tmp_path)
    page = (tmp_path / "risk.html").read_text(encoding="utf-8")
    # 2026-12-11: story layout (risk_page_story.py) - 5 steps; the funds card sits in step 4 "What drives it?"
    assert "Forced buyers and sellers" in page and "Systematic funds" in page and page.count("<script") == 1
    assert (page.index('id="step1"') < page.index('id="step2"') < page.index('id="step3"') < page.index('id="step4"')
            < page.index("Forced buyers and sellers") < page.index('id="step5"'))
