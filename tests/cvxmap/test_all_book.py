"""all_book.py (2026-12-21): every listed expiry on open interest for the test cockpit's All book."""
import json
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))

import all_book as A  # noqa: E402


def frame(rows):
    return pd.DataFrame(rows, columns=["strike", "cp", "iv", "oi", "expiry", "am", "fwd", "rate"])


def test_blocks_keep_am_and_pm_apart_and_drop_far_strikes():
    e = date(2027, 1, 15)
    ex = A.exps_from_legs(frame([
        (7000.0, "C", 0.15, 10, e, True, 7030.5, 0.04), (7000.0, "P", 0.15, 20, e, True, 7030.5, 0.04),
        (7000.0, "C", 0.16, 1, e, False, 7031.0, 0.04), (3000.0, "P", 0.9, 500, e, True, 7030.5, 0.04)]), 7000.0)
    assert set(ex) == {("2027-01-15", "AM"), ("2027-01-15", "PM")}
    b = ex[("2027-01-15", "AM")]
    assert (b["k"], b["c"], b["p"], b["iv"], b["fb"]) == ([7000.0], [10], [20], [0.15], 30.5)


def test_newest_chain_wins_and_the_full_chain_fills_the_rest():
    new, full = {("2026-12-22", "PM"): {"x": "new"}}, {("2026-12-22", "PM"): {"x": "old"}, ("2028-12-15", "AM"): {"x": "far"}}
    assert [b["x"] for b in A.merge(new, full)] == ["new", "far"]


class Ref:
    def __init__(self, at):
        self.priced_at = at


def test_rewritten_only_when_a_newer_chain_is_stored(tmp_path, monkeypatch):
    at, calls = [datetime(2026, 12, 21, 16)], []
    monkeypatch.setattr(A, "refs", lambda s, sym: [Ref(at[0])])
    monkeypatch.setattr(A, "block", lambda s, sym, rs: calls.append(sym) or {"spot": 1, "src": "", "exps": []})
    out = tmp_path / "all_book.json"
    assert A.write(None, out)["written"] and json.loads(out.read_text())["ts"] == "2026-12-21T16:00:00"
    assert not A.write(None, out)["written"] and len(calls) == 3
    at[0] = datetime(2026, 12, 22, 8, 35)
    assert A.write(None, out)["written"] and len(calls) == 6


def test_a_missing_symbol_is_tried_again(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "refs", lambda s, sym: [Ref(datetime(2026, 12, 21, 16))])
    monkeypatch.setattr(A, "block", lambda s, sym, rs: None if sym == "QQQ" else {"spot": 1, "src": "", "exps": []})
    out = tmp_path / "all_book.json"
    assert A.write(None, out)["written"] and A.write(None, out)["written"]


@pytest.mark.parametrize("mins,running,want", [(10, False, False), (31, False, True), (31, True, False)])
def test_checked_every_half_hour_in_the_background(monkeypatch, mins, running, want):
    class P:
        def __init__(self, *a, **k):
            pass

        def poll(self):
            return None if running else 0

    monkeypatch.setattr(A.subprocess, "Popen", P)
    st = {}
    assert A.maybe_start(datetime(2026, 12, 22, 10, 0), st) is True
    assert A.maybe_start(datetime(2026, 12, 22, 10 + mins // 60, mins % 60), st) is want
