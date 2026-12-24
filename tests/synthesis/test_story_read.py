"""Story read (2026-12-18) - plain words from fixed rules. Golden case = the 12/18 close Mithil approved."""
from __future__ import annotations

from trading_intel.clients.discord import chunks
from trading_intel.synthesis import one_read_html as oh
from trading_intel.synthesis import story_read as sr

# 12/18 real numbers: SPX 6,974 open 12/17 -> 7,193.92 -> 7,304.71; 0DTE flow from live.json; VIX 23.77 -> 20.38 -> 17.39
VIX_HIST = [18.38, 18.46, 21.67, 23.26, 21.83, 20.73, 26.23, 23.25, 24.61, 25.40, 23.77,
            19.26, 19.30, 22.91, 25.46, 24.56, 28.44, 35.89, 21.96, 23.77, 20.38]
D1218 = {
    "day": "2026-12-18", "close": 7304.71, "prev_close": 7193.92, "prev2_close": 6974.08,
    "vix": 17.39, "vix_prev": 20.38, "vix_hist": VIX_HIST,
    "flow": {"calls_bought": 1223450, "calls_sold": 1296174, "puts_bought": 633225, "puts_sold": 743081},
    "rv20": 28.0, "iv1m": 17.1, "beta_now": -7.9, "beta_then": -11.4,
    "line": {"strike": 7250.0, "cp": "P", "expiry": "2026-12-31", "customer_position": 32352},
    "flip": 7181.9,
}


def test_1218_is_hedge_unwind():
    st = sr.compose(D1218)
    assert st["case"] == "hedge_unwind"
    assert st["title"].startswith("Rally on hedges coming off")
    t = st["text"]
    assert "4.7% in two days" in t and "6,974" in t and "7,305" in t
    assert "1.30M vs 1.22M" in t and "743k vs 633k" in t
    assert "broke below its recent lows" in t
    assert "options are cheap" in t
    assert "Key line: 7,250" in t and "support into Dec 31" in t


def test_watch_list_and_flip():
    st = sr.compose(D1218)
    assert st["watch"][0].startswith("VIX near 17")
    assert any(w.startswith("7,250") and "selling" in w for w in st["watch"])
    assert any("Call buying on up days" in w for w in st["watch"])
    assert any("over the gamma flip" in p["text"] for p in st["parts"])


def test_drop_cases():
    base = dict(D1218, close=7100.0, prev_close=7200.0, prev2_close=7250.0)
    fear = sr.compose(dict(base, flow={"calls_bought": 1e6, "calls_sold": 1e6, "puts_bought": 9e5, "puts_sold": 6e5}))
    assert fear["case"] == "fear" and "Fear is real" in fear["text"]
    calm = sr.compose(dict(base, flow={"calls_bought": 1e6, "calls_sold": 1e6, "puts_bought": 5e5, "puts_sold": 8e5}))
    assert calm["case"] == "calm_drop" and "near a turn" in calm["text"]
    # put strike above the close -> dealers sell more into expiry
    assert "headwind" in calm["text"]


def test_quiet_and_missing():
    q = sr.compose(dict(D1218, close=7300.0, prev_close=7295.0))
    assert q["case"] == "quiet"
    none = sr.compose(dict(D1218, flow={}))
    assert none["case"] == "none" and "isn't in" in none["text"]
    assert sr.compose({"day": "x"})["parts"] == []


def test_real_demand():
    st = sr.compose(dict(D1218, flow={"calls_bought": 1.5e6, "calls_sold": 1.0e6, "puts_bought": 6e5, "puts_sold": 6e5}))
    assert st["case"] == "real_demand" and "Real buyers" in st["text"]


def test_vix_floor_rising():
    hist = [14.8] * 7 + [16.6] * 7 + [18.4] * 7
    st = sr.compose(dict(D1218, vix=19.5, vix_prev=19.0, vix_hist=hist, close=7200, prev_close=7210))
    assert "lows keep rising" in st["text"]


def test_key_line_prefers_near_price():
    big = {"lines": [{"strike": 6100.0, "dealer_gamma_usd_1pct": -9e8},
                     {"strike": 7250.0, "dealer_gamma_usd_1pct": -5e8},
                     {"strike": 7300.0, "dealer_gamma_usd_1pct": -3e8}]}
    assert sr.key_line(big, 7304.7)["strike"] == 7250.0
    assert sr.key_line(big, None)["strike"] == 6100.0
    assert sr.key_line({}, 7000) is None


def test_discord_size_and_split():
    t = sr.compose(D1218)["text"]
    assert len(t) < 1990  # one message on a normal day
    parts = chunks("a" * 1500 + "\n\n" + "b" * 1500)
    assert len(parts) == 2 and all(len(p) <= 1990 for p in parts)


def test_page_shows_story():
    st = sr.compose(D1218)
    page = oh.render({"story": st, "bottom": {"title": "x", "text": "y"}, "chips": [], "panels": []})
    assert "The story: Rally on hedges coming off" in page and "Watch next" in page
    assert "The story" not in oh.render({"bottom": {}, "chips": [], "panels": []})


def test_bottom_watch_line():
    st = sr.compose(dict(D1218, bottom_watch="In trade, day 1: +1.5%. Bought 12/17 at 7,197."))
    assert any(p["k"] == "Bottom watch" and "In trade" in p["text"] for p in st["parts"])
    assert "**Bottom watch:** In trade" in st["text"]
    assert not any(p["k"] == "Bottom watch" for p in sr.compose(D1218)["parts"])


def test_bottom_watch_of_an_older_day_says_so(monkeypatch):
    from datetime import date, datetime

    class Row:
        payload = {"headline": "In trade, day 2: +2.1%.", "status": "now 7,349."}
        ts = datetime(2026, 12, 21, 18)

    class S:
        def execute(self, *a, **k):
            return type("R", (), {"scalar_one_or_none": lambda self: Row()})()

    assert "as of the 12/21 close" in sr.bottom_watch_line(S(), date(2026, 12, 22))
    assert "as of" not in sr.bottom_watch_line(S(), date(2026, 12, 21))
