"""vs_reads book-read step end to end on a scratch SQLite DB (2026-12-07): pos_book backfill -> book read files."""

import json
from datetime import date

from tests.scheduler.test_pos_book_job import _book, s  # noqa: F401 - fixture
from trading_intel.scheduler.jobs import pos_book, vs_reads


def test_book_read_step_writes_files(s, tmp_path):  # noqa: F811
    _book(s)
    pos_book.run(s, backfill=True, telegram=False)
    res = vs_reads.book_read_step(s, tmp_path, date(2026, 10, 14), tmp_path / "cvx")
    assert res["found"] is True and res["line"] == "2026-12-31 7250P"
    feed = json.loads((tmp_path / "cvx" / "test" / "book_reads.json").read_text(encoding="utf-8"))
    assert feed["read"]["line"]["gamma_bn"] < 0 and feed["read"]["curve"]
    assert (tmp_path / "flip_score.json").exists() and (tmp_path / "calm_score.json").exists()
