"""chain_snapshot is retired (2026-12-23): the DSM task still names it, so it must end cleanly and write nothing."""
from trading_intel.scheduler.jobs import chain_snapshot


def test_it_ends_at_once(capsys):
    assert chain_snapshot.main() is None and "retired" in capsys.readouterr().out
    assert not hasattr(chain_snapshot, "run")
