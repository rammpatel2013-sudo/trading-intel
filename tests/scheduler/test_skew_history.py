"""jobs/skew_history.py - one-time skew history back-fill (0088 skew board, 2026-12-02)."""

from datetime import date, datetime

from trading_intel.scheduler.jobs import skew_history as J


def test_quiet_hours():
    assert J.quiet(datetime(2026, 12, 2, 18, 0))          # Wed evening
    assert J.quiet(datetime(2026, 12, 3, 7, 59))          # Thu before 08:00
    assert not J.quiet(datetime(2026, 12, 3, 9, 30))      # market hours
    assert J.quiet(datetime(2026, 12, 5, 12, 0))          # Saturday
    assert J.seconds_to_quiet(datetime(2026, 12, 3, 17, 0)) == 1800
    assert J.seconds_to_quiet(datetime(2026, 12, 3, 20, 0)) == 0


class _Hist:
    workers = 2

    def __init__(self):
        self.closed = []

    def closes(self, sym, frm, to, adjusted=None):  # noqa: ANN001, ANN201
        self.closed.append(sym)
        return {}                                          # no prices -> nothing to write


def test_run_skips_done_names_and_records_state(tmp_path, monkeypatch):
    st = tmp_path / "state.json"
    J.save_state({"done": {"AAA": 250}}, st)
    monkeypatch.setattr(J, "universe", lambda s: ["AAA", "BBB", "CCC"])
    monkeypatch.setattr(J, "write_rows", lambda s, sym, rows, stamp: len(rows))
    h, slept = _Hist(), []
    out = J.run(None, object(), hist=h, state_path=st, sleep=slept.append,
                now=lambda: datetime(2026, 12, 2, 16, 0))
    assert h.closed == ["BBB", "CCC"]                      # AAA already done
    assert slept and slept[0] == 5400                       # waited for 17:30
    s = J.load_state(st)
    assert set(s["done"]) == {"AAA", "BBB", "CCC"} and out["left"] == 0


def test_named_symbols_rerun_even_if_done(tmp_path, monkeypatch):
    st = tmp_path / "state.json"
    J.save_state({"done": {"HOOD": 250}}, st)
    monkeypatch.setattr(J, "write_rows", lambda s, sym, rows, stamp: 0)
    h = _Hist()
    J.run(None, object(), symbols=["hood"], hist=h, state_path=st, anytime=True,
          now=lambda: datetime(2026, 12, 2, 10, 0))
    assert h.closed == ["HOOD"]


def test_one_name_drops_today(monkeypatch):
    from trading_intel.vol import skew_hist as SH

    today = date(2026, 12, 2)

    class H(_Hist):
        def closes(self, sym, frm, to, adjusted=None):  # noqa: ANN001, ANN201
            return {date(2026, 1, 1).fromordinal(today.toordinal() - i): 100.0 for i in range(0, 200)}

        def _bars(self, tk, a, b):  # noqa: ANN001, ANN201
            return []

    monkeypatch.setattr(SH, "rows_from_bars", lambda spot, bars: {today: {"skew25": 0.1}, date(2026, 12, 1): {"skew25": 0.2}})
    rows = J.one_name(H(), "HOOD", today, 380)
    assert list(rows) == [date(2026, 12, 1)]
