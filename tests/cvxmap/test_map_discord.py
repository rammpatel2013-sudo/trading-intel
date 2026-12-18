"""map_discord (2026-12-17): the Discord map post - levels text, picture join, posting (no network)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "cvxmap"))
import map_discord as md  # noqa: E402


def _card(name, g, z, side, vf, fl):
    return {"name": name, "rows": [["Gamma", g], ["Zero line (to close)", z], ["Price vs zero line", side],
                                   ["Vol flip (vanna 0)", vf], ["Magnet (in reach)", "–"], ["Flow since open", fl]]}


def _shots(tmp_path=None, with_png=False):
    sh = []
    for t, spx in (("10:41", "SPX 6910"), ("16:00", "SPX 6973")):
        s = {"t": t, "gamma": "", "vanna": "",
             "levels": {"cards": [_card(spx, "Long", "6922", "below", "6851", "Selling −$2.1B"),
                                  _card("SPY 689.74", "Long", "691.69 ≈6930", "below", "688.89 ≈6902", "Buying +$19M"),
                                  _card("QQQ 631.99", "Long", "634.54 ≈6938", "below", "629.97 ≈6888", "Selling −$443M")],
                        "am": [{"v": 7100, "label": "GEX m Damper IC CS cons"}, {"v": 6970, "label": "GEX m Damper lid"}],
                        "amSrc": "report"}}
        if with_png:
            from PIL import Image
            for k, col in (("gamma", (0, 0, 200)), ("vanna", (200, 120, 0))):
                fp = tmp_path / ("%s_%s.png" % (k, t.replace(":", "")))
                Image.new("RGB", (300, 200), col).save(fp)
                s[k] = str(fp)
        sh.append(s)
    return sh


def test_card_line_reads_the_page_numbers():
    line = md.card_line(_card("SPX 6910", "Long", "6922", "below", "6851", "Selling −$2.1B"))
    assert line == "SPX 6910 · Gamma **Long** · Zero line 6922 (price below) · Vol flip 6851 · Flow Selling −$2.1B"


def test_levels_text_has_both_times_all_three_and_am_levels():
    msgs = md.levels_text("2026-12-16", _shots(), late_note="Convex data started late today: first minute 10:41 ET")
    txt = "\n".join(msgs)
    assert "Wed 16 Dec 2026" in txt and "__10:41 ET__" in txt and "__16:00 ET__" in txt
    assert txt.count("SPY 689.74") == 2 and "QQQ" in txt
    assert "7,100  GEX m Damper IC CS cons" in txt and "AM levels (SPX, report)" in txt
    assert "started late" in txt
    assert all(len(m) <= 2000 for m in msgs)


def test_levels_text_splits_long_lists():
    sh = _shots()
    sh[-1]["levels"]["am"] = [{"v": 6000 + i, "label": "level %d with a long name to fill the message" % i} for i in range(80)]
    msgs = md.levels_text("2026-12-16", sh)
    assert len(msgs) > 1 and all(len(m) <= md.LIMIT for m in msgs)


def test_combine_puts_gamma_left_vanna_right(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    s = _shots(tmp_path, with_png=True)[0]
    out = md.combine(s["gamma"], s["vanna"], "SPX MAP · test", str(tmp_path / "m.png"))
    im = Image.open(out).convert("RGB")
    assert im.width == 300 + 300 + 16
    assert im.getpixel((50, im.height - 20)) == (0, 0, 200)
    assert im.getpixel((im.width - 50, im.height - 20)) == (200, 120, 0)


def test_send_posts_pictures_then_levels(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    calls = []
    monkeypatch.setattr(md, "post", lambda url, content, files=(): calls.append((content, list(files))) or True)
    ok = md.send("2026-12-16", _shots(tmp_path, with_png=True), tmp_path, url="https://example.invalid/hook")
    assert ok == (True, True)
    assert len(calls[0][1]) == 2 and all(Path(f).name.startswith("map_") for f in calls[0][1])
    assert "Gamma 0DTE (left), Vanna All (right)" in calls[0][0]
    assert all(not f for _, f in calls[1:]) and "lines & levels" in calls[1][0]


def test_send_without_webhook_posts_nothing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(md, "post", lambda *a, **k: calls.append(a) or True)
    assert md.send("2026-12-16", _shots(), tmp_path, url="") == (False, False)
    assert not calls


def test_post_builds_discord_multipart(tmp_path, monkeypatch):
    httpx = pytest.importorskip("httpx")
    fp = tmp_path / "map_1600.png"
    fp.write_bytes(b"\x89PNG fake")
    seen = {}

    class R:
        status_code = 204
        text = ""

    def fake_post(url, **kw):
        seen.update(kw, url=url)
        return R()
    monkeypatch.setattr(httpx, "post", fake_post)
    assert md.post("https://example.invalid/hook", "hello", [str(fp)])
    pj = json.loads(seen["data"]["payload_json"])
    assert pj["content"] == "hello" and pj["attachments"] == [{"id": 0, "filename": "map_1600.png"}]
    assert seen["files"][0][0] == "files[0]"


def test_replay_wires_the_discord_step():
    src = (Path(__file__).resolve().parents[2] / "scripts" / "cvx_replay.py").read_text(encoding="utf-8")
    assert "--no-discord" in src and "def map_shots(" in src and "send_discord(day_iso" in src
    assert "docOn:false" in src and "mapBook:'0dte',mapBookR:'all',mapRight:'vanna',basis:'oiv'" in src
