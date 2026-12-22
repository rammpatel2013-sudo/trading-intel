"""map_compare.py (2026-12-21): main vs test map pictures to Discord - schedule, text, pairing (no browser)."""
import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))

import exposure_snap as E  # noqa: E402
import map_compare as M  # noqa: E402


@pytest.mark.parametrize("hm,want", [((10, 4), None), ((10, 5), "10:05"), ((10, 9), "10:05"), ((10, 10), None),
                                     ((15, 46), "15:45"), ((16, 5), None)])
def test_slots(hm, want):
    assert M.due_slot(dt.datetime(2026, 12, 22, *hm)) == want


def test_never_starts_in_the_same_window_as_the_exposure_snapshot():
    assert not any(E.due_slot(dt.datetime(2026, 12, 22, h, m)) for h, m in M.SLOTS)


def test_a_slot_starts_once_even_after_a_restart(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(M, "DATA", tmp_path)
    monkeypatch.setattr(M.subprocess, "Popen", lambda *a, **k: started.append(a))
    now, st = dt.datetime(2026, 12, 22, 12, 5), {}
    assert M.maybe_start(now, st) == "12:05"
    assert M.maybe_start(now, st) is None and M.maybe_start(now, {}) is None
    assert len(started) == 1


def res(all_loaded=True):
    r = {n: {(k, b): {"flip": 7334.3} for k, b, _ in M.ROWS} for n in ("main", "test")}
    r["test"][("vanna", "all")]["flip"] = None
    r["test"].update(lines=[["0DTE flip", 7334.3], ["Week flip", None]], all_loaded=all_loaded)
    return r


def test_text_has_both_flips_and_fits_one_discord_message():
    t = M.text("15:45", 7343.2, res())
    assert "Gamma flip · Week: main **7,334** · test **7,334**" in t
    assert "Vanna zero · All: main **7,334** · test **none in view**" in t
    assert "Week flip none in view" in t and "⚠" not in t and len(t) < 1900
    assert "⚠" in M.text("15:45", 7343.2, res(all_loaded=False))


def test_pair_puts_main_left_and_test_right(tmp_path):
    from PIL import Image

    for n, c in (("a", (255, 0, 0)), ("b", (0, 0, 255))):
        Image.new("RGB", (60, 40), c).save(tmp_path / (n + ".png"))
    im = Image.open(M.pair(tmp_path / "a.png", tmp_path / "b.png", "t", "MAIN", "TEST", tmp_path / "o.png"))
    assert im.size == (134, 148) and im.getpixel((5, 140)) == (255, 0, 0) and im.getpixel((130, 140)) == (0, 0, 255)


def test_both_pages_still_have_the_hook():
    for p in M.PAGES.values():
        assert p.read_text(encoding="utf-8").count(M.HOOK) == 1
