"""Discord image post (2026-12-19, bottom watch cards)."""
from __future__ import annotations

import json

from trading_intel.clients import discord


class R:
    def __init__(self, code: int) -> None:
        self.status_code = code


def test_post_files_multipart(tmp_path, monkeypatch):
    png = tmp_path / "a.png"
    png.write_bytes(b"\x89PNG")
    seen = {}

    def fake_post(url, **kw):
        seen.update(kw, url=url)
        return R(200)

    monkeypatch.setattr("httpx.post", fake_post)
    assert discord.post_files("https://x/hook", "hello", [png, tmp_path / "missing.png"], username="u")
    assert json.loads(seen["data"]["payload_json"]) == {"username": "u", "content": "hello"}
    assert [f[0] for f in seen["files"]] == ["files[0]"]


def test_post_files_falls_back_to_text(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("httpx.post", lambda url, **kw: calls.append(kw) or R(204))
    assert discord.post_files("https://x/hook", "only text", [tmp_path / "none.png"])
    assert calls[0]["json"]["content"] == "only text"
    assert not discord.post_files("", "x", [])


def test_post_files_failure(monkeypatch, tmp_path):
    png = tmp_path / "a.png"
    png.write_bytes(b"x")
    monkeypatch.setattr("httpx.post", lambda url, **kw: R(400))
    assert not discord.post_files("https://x/hook", "t", [png])
