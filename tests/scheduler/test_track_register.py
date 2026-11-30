"""track (2026-11-25 fix): a job's ``track.report`` reaches the running wrapper even when it runs as __main__."""

import importlib.util
import sys
from pathlib import Path

import trading_intel.scheduler as pkg


def test_report_reaches_main_copy(monkeypatch):
    path = Path(pkg.__file__).parent / "track.py"
    spec = importlib.util.spec_from_file_location("track_as_main", path)
    main_copy = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "track_as_main", main_copy)
    spec.loader.exec_module(main_copy)
    monkeypatch.delitem(sys.modules, "trading_intel.scheduler.track", raising=False)
    monkeypatch.delattr(pkg, "track", raising=False)
    main_copy._register_self()
    from trading_intel.scheduler import track as seen_by_job

    seen_by_job.report(rows_attempted=3, rows_written=2)
    assert seen_by_job is main_copy
    assert main_copy._REPORT == {"rows_attempted": 3, "rows_written": 2}
