"""ETF walls getting stronger / weaker (2026-12-22): slices, the rule, the news filter, the look-back, card and job."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_intel.greeks import wall_strength as w
from trading_intel.greeks.wall_def import Raw
from trading_intel.memory.models import GreeksSnapshot, OiChainEod, QuoteDaily
from trading_intel.report_pages import wall_strength_card as card
from trading_intel.scheduler.jobs import wall_strength as job

END = date(2026, 12, 22)
OUTS = (20, 45, 75, 120)      # one expiry per slice, days after END


def sessions(n, end=END):
    out = []
    while len(out) < n:
        if end.weekday() < 5:
            out.append(end)
        end -= timedelta(days=1)
    return out[::-1]


def book(calls, puts, spot=100.0, oi=2000, g=(400.0, 40.0, 30.0, 20.0)):
    """One wall pair per slice; near options carry most of the gamma, as in real books."""
    rows = []
    for days, c, p, x in zip(OUTS, calls, puts, g, strict=True):
        rows += [Raw(END + timedelta(days=days), c, "C", x, oi), Raw(END + timedelta(days=days), p, "P", x, oi)]
    return w.Book(spot, rows)


def hist(shifts, spots=None):
    return {d: book([110 + s] * 4, [90 + s] * 4, (spots or [100.0] * len(shifts))[i])
            for i, (d, s) in enumerate(zip(sessions(len(shifts)), shifts, strict=True))}


def test_each_slice_has_its_own_walls():
    r = w.read({END: book([102, 105, 110, 120], [99, 95, 90, 80])})
    got = [(r["slices"][s]["call"], r["slices"][s]["put"]) for s in w.SLICES]
    assert got == [(102, 99), (105, 95), (110, 90), (120, 80)]
    assert (r["slices"][w.ALL]["call"], r["slices"][w.ALL]["put"]) == (102, 99)     # "all" repeats the near slice


def test_both_walls_up_is_stronger_and_down_is_weaker():
    r = w.read(hist([0] * 5 + [1], [100] * 5 + [99]))
    assert (r["state"], r["score"]) == (w.STRONG, 8) and r["chg"] == pytest.approx(-0.01)
    assert w.read(hist([0] * 5 + [-1]))["state"] == w.WEAK
    assert (w.read(hist([0] * 6))["state"], w.read(hist([0] * 6))["score"]) == (w.FLAT, 0)


def test_one_wall_alone_is_not_enough():
    h = {d: book([110] * 4, [90] * 4) for d in sessions(6)}
    h[END] = book([111] * 4, [90] * 4)
    assert (w.read(h)["score"], w.read(h)["state"]) == (4, w.FLAT)


def test_an_expiry_sliding_into_the_next_slice_is_not_a_move():
    """Same positions every day; on day one the 91+ expiry sat elsewhere by the calendar."""
    h = {d: book([102, 105, 110, 120], [99, 95, 90, 80]) for d in sessions(6)}
    near = {d: b._replace(rows=[*b.rows, Raw(END + timedelta(days=88), 130, "C", 500.0, 9000)]) for d, b in h.items()}
    assert w.read(near)["score"] == 0 and w.read(near)["slices"][(61, 90)]["call"] == 130


def test_new_name_hole_and_thin_name_get_no_read():
    assert w.read(hist([0] * 5))["state"] == w.NEW and w.read({})["state"] == w.NEW
    h = hist([0] * 5 + [1])
    h[min(h) - timedelta(days=30)] = h.pop(min(h))
    assert w.read(h)["state"] == w.NEW
    thin = {d: book([110] * 4, [90] * 4, oi=10) for d in sessions(6)}
    assert w.read(thin)["state"] == w.THIN and w.read(thin)["slices"][(0, 30)]["call"] is None


def test_news_needs_two_sessions():
    assert w.fresh(hist([0] * 6 + [1])) is None               # day one: wait
    assert w.fresh(hist([0] * 6 + [1] * 2)) == w.STRONG       # day two: news
    assert w.fresh(hist([0] * 6 + [1] * 3)) is None           # day three: already said


def test_look_back_counts_against_spy():
    n = 20
    reads = w.history(hist([i * 0.1 for i in range(n)], [100 * 1.002 ** i for i in range(n)]))
    r = w.score_history({"AAA": reads}, {x["date"]: 100.0 for x in reads})
    assert r["walls stronger"][5] == {"n": n - 10, "avg_pct": pytest.approx(1.0, abs=0.01), "beat_pct": 100}
    assert r["walls weaker"][5]["n"] == 0 and r["walls stronger, price lagged"][5]["n"] == 0


def test_card_words():
    up = {"sym": "RSP", **w.read(hist([0] * 5 + [1], [100] * 5 + [99]))}
    new = {"sym": "MTUM", **w.read(hist([0, 0]))}
    thin = {"sym": "IVE", **w.read({d: book([110] * 4, [90] * 4, oi=10) for d in sessions(6)})}
    html = card.page([new, thin, up], END)
    assert "Walls rose while price did not in RSP" in html and "Value · thin" in html and "31–60" in html  # noqa: RUF001
    assert ">None" not in html
    assert card.text([up], {"RSP": w.STRONG}).startswith("**ETF option walls:** RSP getting stronger.")


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    for t in (OiChainEod, GreeksSnapshot, QuoteDaily):
        t.__table__.create(engine)
    with Session(engine) as s:
        yield s


def test_job_reads_stored_books_with_each_days_own_close(session, monkeypatch, tmp_path):
    monkeypatch.setattr(job, "eastern_now", lambda: datetime(2026, 12, 22, 19))
    for i, d in enumerate(sessions(8)):
        for days in OUTS:
            exp = END + timedelta(days=days)
            for cp, k in (("C", 50 + (i > 5)), ("P", 45 + (i > 5))):
                session.add(OiChainEod(symbol="EEM", ts=datetime.combine(d, datetime.min.time()), expiry=exp, strike=k,
                                       cp=cp, dte=(exp - d).days, oi=1000, oi_change=0, gxoi=10.0, source="convex_eod"))
        close = 48.0 + i * 0.1
        session.add(QuoteDaily(symbol="EEM", date=d, open=close, high=close, low=close, close=close, volume=1))
    session.commit()
    assert [b.spot for b in job.load(session, "EEM").values()] == pytest.approx([48.0 + i * 0.1 for i in range(8)])
    monkeypatch.setattr(job, "OUT", tmp_path)
    sent = []
    monkeypatch.setattr("trading_intel.posts.deliver.send", lambda *a, **k: sent.append(a) or True)
    monkeypatch.setattr(job.fear_kit, "shoot", lambda pages, out: ([], []))
    assert job.nightly(session) is True and sent[0][0] == "etf_strength" and "EEM getting stronger" in sent[0][1]


def test_job_never_raises_without_tables():
    with Session(create_engine("sqlite://")) as s:
        assert job.nightly(s) is False
