"""get_auction_read (2026-12-05): the job's build, returned slim, world tape skipped by default."""

from tests.scheduler.test_auction_read_job import CV, NOW, App, Cboe, fake_world  # noqa: F401 - fixture

from trading_intel.mcp import auction_tools as at
from trading_intel.scheduler.jobs import auction_read as ar


def test_auction_read_slim_and_world_skipped(fake_world, monkeypatch):  # noqa: F811
    real = ar.build
    monkeypatch.setattr(ar, "build", lambda s, cv, cboe, app, bank=True: real(s, cv, Cboe(), App(), now=NOW, bank=False))
    out = at.auction_read(None, CV(), market="ES")
    assert set(out["markets"]) == {"ES"} and out["world"].startswith("skipped")
    m = out["markets"]["ES"]
    assert "bars" not in m and m["scenarios"]["line"]["lo"] < m["last"]
    assert at.auction_read.__module__ == "trading_intel.mcp.auction_tools"
