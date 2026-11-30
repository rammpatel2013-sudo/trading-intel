"""brief_prefill (2026-11-24): refill the last session's SPX bar / VIX row before the brief."""
from datetime import date

from trading_intel.scheduler.jobs import brief_prefill as bp
from trading_intel.scheduler.jobs import quotes_daily, vix_snapshot


class _S:
    def rollback(self):
        pass


def _state(monkeypatch, spx, vix):
    st = {"spx": spx, "vix": vix, "q": [], "v": []}
    monkeypatch.setattr(bp, "spx_bar_date", lambda s: st["spx"])
    monkeypatch.setattr(bp, "vix_date", lambda s: st["vix"])

    def q(session, prices, **kw):
        st["q"].append(kw)
        st["spx"] = date(2026, 11, 23)

    def v(session, fred, cboe, **kw):
        st["v"].append(kw)
        st["vix"] = date(2026, 11, 23)

    monkeypatch.setattr(quotes_daily, "run", q)
    monkeypatch.setattr(vix_snapshot, "run", v)
    return st


def test_last_session_skips_weekend():
    assert bp.last_session(date(2026, 11, 24)) == date(2026, 11, 23)
    assert bp.last_session(date(2026, 11, 23)) == date(2026, 11, 20)


def test_refills_both_when_stale(monkeypatch):
    st = _state(monkeypatch, date(2026, 11, 20), date(2026, 11, 20))
    out = bp.run(_S(), None, today=date(2026, 11, 24), prices=object(), feeds=(1, 2, 3, 4))
    assert st["q"][0]["symbols"] == ["SPX"] and st["q"][0]["period"] == "5d"
    assert st["v"][0]["as_of"] == date(2026, 11, 23) and st["v"][0]["live"] is False
    assert out["complete"] and out["spx_before"] == "2026-11-20" and out["vix_after"] == "2026-11-23"


def test_noop_when_fresh(monkeypatch):
    st = _state(monkeypatch, date(2026, 11, 23), date(2026, 11, 23))
    out = bp.run(_S(), None, today=date(2026, 11, 24), prices=object(), feeds=(1, 2, 3, 4))
    assert st["q"] == [] and st["v"] == [] and out["complete"]


def test_failure_is_best_effort(monkeypatch):
    st = _state(monkeypatch, date(2026, 11, 20), date(2026, 11, 23))

    def boom(*a, **k):
        raise RuntimeError("fmp down")

    monkeypatch.setattr(quotes_daily, "run", boom)
    out = bp.run(_S(), None, today=date(2026, 11, 24), prices=object(), feeds=(1, 2, 3, 4))
    assert out["complete"] is False and out["spx_after"] == "2026-11-20" and st["v"] == []
