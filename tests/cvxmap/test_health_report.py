"""MAP health reports (2026-12-13): lateness log + summary, page levels -> sd_levels rows, backup-map compare."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "cvxmap", "test_cockpit"))
import health_report as H  # noqa: E402


def test_lateness_log_and_summary(tmp_path):
    live = tmp_path / "live.json"
    live.write_text(json.dumps({"ts": "2026-12-14T10:00:30"}))
    out = tmp_path / "h"
    for m, extra in ((1, 0), (2, 0), (3, 200)):
        now = dt.datetime(2026, 12, 14, 10, m, 0) + dt.timedelta(seconds=extra)
        H.log_lateness(live, now, out)
    assert H.log_lateness(live, dt.datetime(2026, 12, 14, 8, 0), out) is None      # before 09:30: not logged
    s = H.lateness_summary("20261214", out)
    assert s["minutes"] == 3 and s["late"] == 1 and s["worst_at"] == "10:06"


def test_level_rows(tmp_path):
    rec = {"slot": "10:15", "spot": 7000.0, "cfgs": {
        "off|P": {"zeros": [{"z": 6990.0}, {"z": 7100.0}], "vzeros": [{"z": 7010.0}], "close": {"pin": {"lvl": 7005.0}}},
        "std|P": {"zeros": [{"z": 6995.0}], "vzeros": [], "close": {"pin": {"lvl": 7004.0}}}}}
    (tmp_path / "readouts_20261214.jsonl").write_text(json.dumps(rec) + "\n" + json.dumps({"slot": "10:30", "stale": True}))
    rows = H.readout_level_rows("20261214", tmp_path)
    by = {r["book"]: r for r in rows}
    assert set(by) == {"pg_orig", "pg_std"}
    assert by["pg_orig"]["gamma_flip"] == 6990.0 and by["pg_orig"]["vanna_zero"] == 7010.0
    assert by["pg_std"]["vanna_zero"] is None and by["pg_std"]["ts"] == dt.datetime(2026, 12, 14, 10, 15)
    assert all(len(b) <= 8 for b in by)


def test_compare_rows():
    t = dt.datetime(2026, 12, 14, 10, 15)
    conv = [{"ts": t, "gamma_flip": 7000.0}, {"ts": t + dt.timedelta(minutes=15), "gamma_flip": 7010.0},
            {"ts": t + dt.timedelta(minutes=30), "gamma_flip": None}]
    od = [{"ts": t + dt.timedelta(seconds=40), "gamma_flip": 7003.0},
          {"ts": t + dt.timedelta(minutes=15), "gamma_flip": 7030.0}]
    c = H.compare_rows(conv, od)
    assert c["compared"] == 2 and c["within_5_pts"] == 1 and c["no_backup_row"] == 1
