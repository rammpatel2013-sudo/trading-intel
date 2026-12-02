"""grader_tools (2026-12-02): both MCP tools register."""
from __future__ import annotations

from trading_intel.mcp import grader_tools


class _FakeMCP:
    def __init__(self) -> None:
        self.tools: dict = {}

    def tool(self):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


def test_register_adds_both_tools():
    m = _FakeMCP()
    grader_tools.register(m, None, None)
    assert {"grade_trade", "find_trades"} <= set(m.tools)
