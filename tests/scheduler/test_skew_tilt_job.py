

def test_holiday_file_skipped_and_post_close_dropped_20261201(tmp_path):
    import json as _j

    from trading_intel.scheduler.jobs import skew_tilt as job

    for ymd in ("20261126", "20261127", "20261130"):
        (tmp_path / f"flow_{ymd}.ndjson").write_text("", encoding="utf-8")
    assert job.flow_days(tmp_path) == ["20261127", "20261130"]       # Thanksgiving 11/26 left out
    rows = [{"s": "SPX", "t": "12:59"}, {"s": "SPX", "t": "13:00"}, {"s": "SPX", "t": "13:01"}]
    (tmp_path / "flow_20261127.ndjson").write_text("\n".join(_j.dumps(r) for r in rows), encoding="utf-8")
    assert [r["t"] for r in job.read_day(tmp_path, "20261127")["SPX"]] == ["12:59", "13:00"]   # 13:00 half day
