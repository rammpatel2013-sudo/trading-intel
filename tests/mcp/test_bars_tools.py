"""bars_tools (2026-12-04): get_bars registers, shapes FMP rows oldest first, guards bad input."""
from __future__ import annotations

from trading_intel.mcp import bars_tools


class _FakeMCP:
    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


class _FakeCV:
    def __init__(self, rows: list) -> None:
        self.rows = rows
        self.calls: list = []

    def fmp(self, endpoint: str, params: dict) -> list:
        self.calls.append((endpoint, params))
        return list(self.rows)


ROWS = [  # FMP returns newest first
    {"date": "2026-12-03 13:30:00", "open": 480.0, "high": 492.77, "low": 478.1, "close": 490.43,
     "volume": 9000000},
    {"date": "2026-12-03 09:30:00", "open": 465.13, "high": 481.0, "low": 464.72, "close": 480.0,
     "volume": 19000000},
]


def test_register_adds_tool():
    m = _FakeMCP()
    bars_tools.register(m, None, None)
    assert "get_bars" in m.tools


def test_bars_oldest_first_with_range():
    cv = _FakeCV(ROWS)
    out = bars_tools.bars(cv, " amd ", "4hour", start="2026-11-01", end="2026-12-03")
    assert cv.calls[0][0] == "historical-chart/4hour"
    assert cv.calls[0][1]["symbol"] == "AMD"
    assert cv.calls[0][1]["from"] == "2026-11-01" and cv.calls[0][1]["to"] == "2026-12-03"
    assert out["n"] == 2 and not out["truncated"]
    assert [b["t"] for b in out["bars"]] == ["2026-12-03 09:30", "2026-12-03 13:30"]
    assert out["bars"][0]["v"] == 19000000
    assert out["range"] == {"high": 492.77, "low": 464.72, "first_open": 465.13, "last_close": 490.43}


def test_days_window():
    cv = _FakeCV(ROWS)
    bars_tools.bars(cv, "AMD", "1hour", days=28, end="2026-12-04")
    assert cv.calls[0][1]["from"] == "2026-11-06"


def test_bad_interval():
    assert "error" in bars_tools.bars(_FakeCV(ROWS), "AMD", "2hour")


def test_no_client():
    assert "error" in bars_tools.bars(None, "AMD")


def test_bad_dates():
    assert "error" in bars_tools.bars(_FakeCV(ROWS), "AMD", start="2026-12-05", end="2026-12-01")
    assert "error" in bars_tools.bars(_FakeCV(ROWS), "AMD", start="12/01/2026")


def test_empty_rows():
    out = bars_tools.bars(_FakeCV([]), "AMD")
    assert out["n"] == 0 and "note" in out and "range" not in out


def test_truncates_keeps_newest(monkeypatch):
    monkeypatch.setattr(bars_tools, "MAX_ROWS", 1)
    out = bars_tools.bars(_FakeCV(ROWS), "AMD", start="2026-12-01", end="2026-12-03")
    assert out["n"] == 1 and out["truncated"] and out["bars"][0]["t"] == "2026-12-03 13:30"
