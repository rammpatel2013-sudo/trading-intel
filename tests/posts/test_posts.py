"""One list for everything we send (2026-12-20): the switch works everywhere, and no sender can bypass the list."""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import trading_intel.clients.discord as dc
import trading_intel.clients.telegram as tg
from trading_intel.memory.models_posts import DsmTask, PostChannel, PostRoute
from trading_intel.posts import deliver, dsm, page, registry, routes, store

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = SimpleNamespace(TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="1", DISCORD_VEX_WEBHOOK_URL="https://d/map",
                           DISCORD_SIGNALS_WEBHOOK_URL="https://d/signal", DISCORD_INTERNALS_WEBHOOK_URL="https://d/internal")


@pytest.fixture
def db():  # noqa: ANN201
    eng = create_engine("sqlite://")
    for m in (PostChannel, PostRoute, DsmTask):
        m.__table__.create(eng)
    with Session(eng) as s:
        store.sync(s)
        yield s


@pytest.fixture
def sent(monkeypatch):  # noqa: ANN001, ANN201
    out: list[tuple] = []
    monkeypatch.setattr(dc, "raw_text", lambda url, text, username="": out.append(("d", url, text, 0)) or True)
    monkeypatch.setattr(dc, "raw_files", lambda url, text, files, username="": out.append(("d", url, text, len(files))) or True)
    monkeypatch.setattr(tg.TelegramClient, "raw_message", lambda self, text, **k: out.append(("t", "", text, 0)) or True)
    monkeypatch.setattr(tg.TelegramClient, "raw_document", lambda self, path, caption="": out.append(("t", "doc", caption, 1)) or True)
    monkeypatch.setattr(tg.TelegramClient, "raw_photo", lambda self, path, caption="": out.append(("t", "photo", caption, 1)) or True)
    monkeypatch.setattr(tg.TelegramClient, "raw_album", lambda self, paths, caption="": out.append(("t", "album", caption, len(paths))) or True)
    return out


def use(monkeypatch, session) -> None:  # noqa: ANN001
    data = routes.read_db(session)
    monkeypatch.setattr(routes, "load", lambda force=False: data)


# ---------------------------------------------------------------- the switch
def test_discord_post_moves_to_telegram(db, sent, monkeypatch, tmp_path):
    use(monkeypatch, db)
    assert deliver.send("story", "**Calm** day", settings=SETTINGS) and sent == [("d", "https://d/internal", "**Calm** day", 0)]
    store.switch(db, "story", "telegram")
    use(monkeypatch, db)
    sent.clear()
    assert deliver.send("story", "**Calm** & quiet", settings=SETTINGS) and sent == [("t", "", "<b>Calm</b> &amp; quiet", 0)]
    store.switch(db, "rolloff_card", "map, telegram")
    use(monkeypatch, db)
    sent.clear()
    pics = [tmp_path / f"{i}.png" for i in range(2)]
    [f.write_bytes(b"x") for f in pics]
    assert deliver.send("rolloff_card", "x", pics, settings=SETTINGS)
    assert [(a, n) for a, _, _, n in sent] == [("d", 2), ("t", 2)]


def test_telegram_post_moves_to_discord(db, sent, monkeypatch, tmp_path):
    monkeypatch.setattr(tg, "job_name", lambda: "oi_am")
    c = tg.TelegramClient(SETTINGS)
    use(monkeypatch, db)
    assert c.send_message("<b>OI</b> up") and sent == [("t", "", "<b>OI</b> up", 0)]
    store.switch(db, "oi_am", "signal")
    use(monkeypatch, db)
    sent.clear()
    f = tmp_path / "a.html"
    f.write_text("x")
    assert c.send_message("<b>OI</b> up &amp; <i>new</i>") and c.send_document(f, caption="page")
    assert sent == [("d", "https://d/signal", "**OI** up & *new*", 0), ("d", "https://d/signal", "page", 1)]


def test_off_means_off_and_the_job_does_not_retry(db, sent, monkeypatch):
    store.switch(db, "story", on=False)
    store.switch(db, "oi_am", on=False)
    use(monkeypatch, db)
    assert deliver.send("story", "x", settings=SETTINGS) is True and sent == []
    assert tg.is_muted("oi_am") and tg.TelegramClient(SETTINGS, "oi_am").send_message("x") is False and sent == []


def test_older_discord_callers_are_steered_too(db, sent, monkeypatch):
    use(monkeypatch, db)
    monkeypatch.setattr("trading_intel.config.get_settings", lambda: SETTINGS)
    dc.post_text("https://d/written-in-code", "x", username="trading-intel story")       # known by its sender name
    dc.post_text("https://d/written-in-code", "y", username="somebody new")              # not listed: as its code says
    assert [u for _, u, _, _ in sent] == ["https://d/internal", "https://d/written-in-code"]


def test_one_channel_failing_is_not_a_reason_to_send_twice(db, sent, monkeypatch):
    store.switch(db, "story", "internal, telegram")
    use(monkeypatch, db)
    monkeypatch.setattr(dc, "raw_text", lambda *a, **k: False)
    seen = []
    monkeypatch.setattr(routes, "record", lambda *a: seen.append(a))
    assert deliver.send("story", "x", settings=SETTINGS) is True and seen == [("story", "internal,telegram", False)]


def test_bad_switches_are_refused(db):
    for post, to in (("story", "nowhere"), ("story", ""), ("stroy", "map"), ("discord_bot", "map"), ("story", "stocks")):
        with pytest.raises(ValueError):
            store.switch(db, post, to)
    with pytest.raises(ValueError):
        store.add_channel(db, "plan", "https://discord.com/api/webhooks/1/secret")


def test_move_a_channel_and_add_one(db):
    moved = store.move(db, "map", "signal")
    assert set(moved) == {"map_pictures", "map_levels", "map_compare", "rolloff_card", "day_plan_card", "vol_rolloff"}
    store.add_channel(db, "#Plan", "DISCORD_PLAN_WEBHOOK_URL")
    assert store.switch(db, "day_plan_card", "plan")["after"]["to"] == "plan"


def test_sync_never_undoes_a_switch(db):
    store.switch(db, "story", "telegram", on=False)
    db.get(PostRoute, "story").title = "old words"
    assert store.sync(db)["new"] == 0
    r = db.get(PostRoute, "story")
    assert (r.send_to, r.enabled, r.title) == ("telegram", False, "Daily story read")


def test_saved_copy_keeps_the_switch_when_the_database_is_down(db, monkeypatch, tmp_path):
    store.switch(db, "story", "telegram")
    monkeypatch.setattr(routes, "SAVED", tmp_path / "posts.json")
    routes.save_copy(routes.read_db(db))
    monkeypatch.setenv("TI_POSTS_DB", "on")

    def down():  # noqa: ANN202
        raise OSError("no database")
    monkeypatch.setattr(routes, "session_factory", down)
    routes.forget()
    assert [c.name for c in routes.resolve("story").to] == ["telegram"]


def test_big_files_and_long_sets(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(dc, "raw_files", lambda url, text, files, username="": calls.append((text, len(files))) or True)
    fs = []
    for i in range(12):
        f = tmp_path / f"{i:02d}.png"
        f.write_bytes(b"x")
        fs.append(f)
    big = tmp_path / "replay.webm"
    with big.open("wb") as fh:
        fh.truncate(20_000_000)
    assert deliver.to_discord("u", "hi", [*fs, big], "n")
    assert [n for _, n in calls] == [10, 2] and "replay.webm is too big" in calls[0][0]


def test_text_translation_round_trip():
    md = "**SPX** up 1.2% & `7,301`\n[page](https://x.y/z) vol_surface_cm 5*3"
    h = deliver.to_html(md)
    assert h == '<b>SPX</b> up 1.2% &amp; <code>7,301</code>\n<a href="https://x.y/z">page</a> vol_surface_cm 5*3'
    assert deliver.to_markdown(h) == md
    assert deliver.to_markdown("<pre>a  b</pre>") == "```\na  b\n```"


# ---------------------------------------------------------------- the NAS scheduler copy
SYNO = """                User: [root]
                  ID: [12]
                Name: [TI sunday edition]
               State: [enabled]
               Owner: [root]
                Type: [weekly]
          Start date: [0]/[0]/[0]
        Days of week: [Sun]
            Run time: [17]:[0]
             Command: [bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh sunday_edition]
       Last Run Time: Sun Dec 20 17:00:01 2026
              Status: [Success]

                User: [root]
                  ID: [31]
                Name: [TI desk brief]
               State: [disabled]
               Owner: [root]
                Type: [weekly]
        Days of week: [Mon Tue Wed Thu Fri]
            Run time: [19]:[5]
             Command: [bash /x/scripts/nas/run_job.sh desk_brief ;
bash /x/scripts/nas/run_job.sh one_read]
              Status: [Not Available]
"""


def test_reads_the_synology_list(db):
    ts = dsm.parse(SYNO)
    assert [t["id"] for t in ts] == ["12", "31"]
    a, b = map(dsm.row, ts)
    assert (a["task_id"], a["name"], a["enabled"], a["run_time"], a["days"]) == (12, "TI sunday edition", True, "17:00", "Sun")
    assert (b["enabled"], b["run_time"]) == (False, "19:05") and b["command"].endswith("one_read") and "desk_brief" in b["command"]
    assert dsm.store(db, ts) == {"tasks": 2, "gone": 0}
    assert dsm.store(db, ts[:1]) == {"tasks": 1, "gone": 1}
    dsm.store(db, ts)
    d = store.listing(db)
    by = {p["post"]: p for p in d["posts"]}
    assert [t["name"] for t in by["story"]["tasks"]] == ["TI desk brief"]
    assert [t["name"] for t in by["fear_cards"]["tasks"]] == ["TI sunday edition"]
    html = page.render(d)
    assert "What we send" in html and "<script" not in html and "https://discord" not in html
    assert dsm.parse("nothing useful here") == []


# ---------------------------------------------------------------- no way around the list
def _code() -> list[Path]:
    return [p for b in ("trading_intel", "scripts") for p in (ROOT / b).rglob("*.py")]


def test_every_sender_is_listed():
    """TelegramClient(...) and send("...") name a post that registry.py describes."""
    skip = {"telegram.py", "deliver.py", "_script_report.py"}
    bad = []
    for p in _code():
        if p.name in skip:
            continue
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"TelegramClient\(\s*\w*(?:\(\))?\s*(?:,\s*(?:post=)?\"(\w+)\")?\s*\)", src):
            if (m[1] or p.stem) not in registry.BY_NAME:
                bad.append(f"{p.relative_to(ROOT)}: {m[1] or p.stem}")
        if "posts.deliver import send" in src:
            bad += [f"{p.relative_to(ROOT)}: {k}" for k in re.findall(r"(?<!def )\bsend\(\s*\"(\w+)\"", src) if k not in registry.BY_NAME]
        if "_script_report import" in src and "push(" in src and p.stem not in registry.BY_NAME:
            bad.append(f"{p.relative_to(ROOT)}: {p.stem}")
    assert not bad, "add one line per post to trading_intel/posts/registry.py:\n" + "\n".join(sorted(set(bad)))


def test_no_channel_is_written_in_code():
    """A webhook name, a Telegram call or a direct Discord post anywhere else would be a second switch."""
    ok = {"trading_intel/clients/discord.py", "trading_intel/clients/telegram.py", "trading_intel/posts/registry.py",
          "trading_intel/posts/deliver.py", "trading_intel/config.py",
          # built the same day in other chats; they go through post_files / the bot token, so the list still sees them
          "scripts/discord_bot.py", "trading_intel/scheduler/jobs/day_loop.py"}
    pat = re.compile(r"clients\.discord import|\"DISCORD_\w*WEBHOOK_URL|api\.telegram\.org|discord(?:app)?\.com/api/webhooks")
    bad = [f"{p.relative_to(ROOT).as_posix()}:{i}" for p in _code() if p.relative_to(ROOT).as_posix() not in ok
           for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pat.search(ln)]
    assert not bad, "use trading_intel.posts.deliver.send(\"<post>\", text, files) - the table decides the channel:\n" + "\n".join(bad)


def test_the_list_is_clean():
    chans = {c[0] for c in registry.CHANNELS}
    assert len(registry.BY_NAME) == len(registry.POSTS)
    for p in registry.POSTS:
        assert set(routes.names(p.first_to)) <= chans and len(p.title) <= 40 and p.what
        if not p.fixed and p.post != "day_loop":                 # day_loop ships on its own (2026-12-20)
            assert (ROOT / p.code).exists(), p.code
