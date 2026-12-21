"""fear_cards job (2026-12-20): what is due when, no double posts, the hook never breaks its host."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from trading_intel.clients.cboe import CboeClient
from trading_intel.scheduler.jobs import fear_cards as job

FX = Path(__file__).resolve().parents[1] / "fixtures" / "fear_cards_20261218.json"


def _due(ts: str, posted: set[str] | None = None) -> list[tuple[str, str]]:
    return [(k, d.isoformat()) for k, d, _ in job.due(datetime.fromisoformat(ts), posted or set())]


def test_calendar():
    assert _due("2026-12-20T17:01") == [("full", "2026-12-18")]
    assert _due("2026-12-21T22:40") == [("full", "2026-12-18"), ("alert", "2026-12-21")]                 # retry
    assert _due("2026-12-21T22:40", {"full_2026-W51.done"}) == [("alert", "2026-12-21")]
    assert _due("2026-12-23T22:40") == [("short", "2026-12-23"), ("alert", "2026-12-23")]
    assert _due("2026-12-24T22:40", {"short_2026-W52.done"}) == [("alert", "2026-12-24")]
    assert _due("2026-12-25T22:40") == []                                                               # market closed
    assert _due("2026-12-27T17:01") == [("full", "2026-12-24")]                                         # short week
    assert _due("2026-12-23T10:00") == []


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = json.loads(FX.read_text())
    days = [date.fromisoformat(x) for x in d["days"]]
    hist = {k: [(a, v) for a, v in zip(days, d[k], strict=True) if v is not None]
            for k in d if k not in ("days", "futures")}
    sent: list[tuple[str, int]] = []
    state = {"ok": True}

    def send(post, text, files=(), settings=None):  # noqa: ANN001, ANN202
        assert post == "fear_cards"
        sent.append((text, len(files)))
        return state["ok"]
    monkeypatch.setattr(job, "load_history", lambda client=None: hist)
    monkeypatch.setattr(job, "load_skew", lambda s, a, b: (None, None))
    monkeypatch.setattr("trading_intel.clients.cboe.CboeClient.vx_settlements", lambda self, day: [])
    monkeypatch.setattr("trading_intel.posts.deliver.send", send)
    monkeypatch.setattr("trading_intel.report_pages.fear_kit.shoot",
                        lambda pages, out: ([out / f"{n}.png" for n, _ in pages], []))
    monkeypatch.setattr("trading_intel.memory.db.make_session_factory", lambda s: None)
    return tmp_path, sent, state


def test_sunday_posts_once_in_two_messages(world):
    out, sent, _ = world
    now = datetime(2026, 12, 20, 17, 1)
    assert job.run(now=now, out=out) == 1
    assert [n for _, n in sent] == [6, 4] and sent[0][0].startswith("**Weekly fear read, week to Fri Dec 18**")
    assert job.run(now=now, out=out) == 0 and len(sent) == 2


def test_failed_post_is_retried(world):
    out, sent, state = world
    state["ok"] = False
    job.run(now=datetime(2026, 12, 20, 17, 1), out=out)
    assert len(sent) == 1 and not list(out.glob("*.done"))
    state["ok"] = True
    job.run(now=datetime(2026, 12, 21, 22, 40), out=out)
    assert (out / "full_2026-W51.done").exists()


def test_waits_for_cboe_and_alerts_once(world, capsys):
    out, sent, _ = world
    assert job.run(now=datetime(2026, 12, 23, 22, 40), out=out) == 0 and "no full 2026-12-23 row yet" in capsys.readouterr().out
    assert job.run(now=datetime(2026, 11, 5, 22, 40), out=out) == 2                    # Thursday: midweek retry + alert
    assert [n for _, n in sent] == [3, 1] and sent[1][0].startswith("**Stress alert, Thu Nov 5 close: score 4 of 5**")
    assert job.run(now=datetime(2026, 11, 5, 23, 40), out=out) == 0


def test_hook_never_raises(monkeypatch):
    def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("x")
    monkeypatch.setattr(job, "run", boom)
    job.hook()


def test_vx_settlements_monthlies_only(monkeypatch):
    csv = ("Product,Symbol,Expiration Date,Price\nVX,VX51/Z6,2026-12-23,19.6\nVX,VX/G7,2027-02-17,20.4094\n"
           "VX,VX/F7,2027-01-20,19.6035\nVXM,VXM/F7,2027-01-20,19.6\nVX,VX/H7,bad,1\n")
    monkeypatch.setattr(CboeClient, "_get_text", lambda self, url: csv)
    assert CboeClient().vx_settlements(date(2026, 12, 18)) == [(date(2027, 1, 20), 19.6035), (date(2027, 2, 17), 20.4094)]
    monkeypatch.setattr(CboeClient, "_get_text", lambda self, url: None)
    assert CboeClient().vx_settlements(date(2026, 12, 18)) == []
