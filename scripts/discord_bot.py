#!/usr/bin/env python3
"""discord_bot.py - created 2026-12-20. Type a ticker in Discord, get the Stock page "Today and tomorrow" image.

Mithil 12/20: "any way its possible that i type in discord name of stock and u send me this photo or image" ->
"yes". Webhooks can only post, so this is a real bot (Discord Developer Portal token in .env as
DISCORD_BOT_TOKEN, "Message Content Intent" on). It stays connected on the NAS (container ti-bot, run_bot.sh).

What it answers:
  * in the channel named DISCORD_BOT_CHANNEL (default "stocks"): a message that is just a ticker in capitals
    ("NOW", "BRK.B") or "$now" / "!s now" / "stock now";
  * in any other channel it can read: only "$now" / "!s now" / "stock now".
  * DISCORD_BOT_USER_IDS (comma list) set = only those people; empty = anyone who can post there.

How it answers (about 10-20 s): uses tonight's file data/stock/day/<SYM>.json when it is from the newest session,
else builds that one stock now (stock_day.build: one DB read + one FMP price call). Then opens the Stock page in the
image's own Chromium (http://cvxmap-serve:8899/stock.html#stock-<SYM>, phone width, 2x) and replies with two
pictures (ticker strip + chart with the levels + premium lines; plan + gamma heatmap) and 2-3 plain lines, saying
which parts we have no data for.
2026-12-21 (Mithil "vwap ... on daily and 4 hr to find stock for swing trade ... for all stock, just like stock NOW"):   swing NOW  (any
case, either order) = the live VWAP tile for that stock: daily + 4-hour bars pulled from FMP, current price
(scripts/stock_vwap.py). The word  swing  alone lists last night's VWAP swing names.
2026-12-22: the word  stages  = the three stage cards (strength, direction, boxes) from last night's stage scan.
Never posts anything unless asked. No Convex calls, no DB writes, no new table.
"""
# ruff: noqa: E501, ANN401

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for p in (str(REPO), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

DATA = Path(os.environ.get("STOCK_FEED_DIR") or HERE / "cvxmap" / "data" / "stock")
OUT = REPO / "reports" / "discord_bot"
PAGE = os.environ.get("STOCK_PAGE_BASE", "http://cvxmap-serve:8899").rstrip("/")
PLAIN = re.compile(r"^([A-Z]{1,5}(?:\.[A-Z])?)$")
STAGES = re.compile(r"^(?:\$|!s\s+)?stages$", re.I)
SWING = re.compile(r"^(?:\$|!s\s+)?swing$", re.I)
_T = r"\$?([A-Za-z]{1,5}(?:[.\-][A-Za-z])?)"
SWING_ONE = re.compile(rf"^(\$|!s\s+)?(?:swing\s+{_T}|{_T}\s+swing)$", re.I)
ASKED = re.compile(r"^(?:\$|!s\s+|stock\s+)([A-Za-z]{1,5}(?:\.[A-Za-z])?)$", re.I)


# ---------------------------------------------------------------- pure pieces
def ids(raw: str) -> set[int]:
    return {int(x) for x in re.split(r"[,\s]+", raw or "") if x.strip().isdigit()}


def parse_request(text: str, channel_name: str, home: str = "stocks") -> tuple[str | None, bool]:
    """(ticker or None, asked_explicitly). Plain capital tickers only count in the home channel."""
    t = (text or "").strip()
    m = ASKED.match(t)
    if m:
        return m.group(1).upper(), True
    if (channel_name or "").lower() == home.lower():
        m = PLAIN.match(t)
        if m:
            return m.group(1), False
    return None, False


def swing_ticker(text: str, channel_name: str, home: str = "stocks") -> str | None:
    """"swing NOW" / "now swing" in the home channel, "$swing NOW" anywhere -> NOW."""
    t = (text or "").strip()
    m = SWING_ONE.match(t)
    if not m or not (t[:1] in "$!" or (channel_name or "").lower() == home.lower()):
        return None
    sym = (m.group(2) or m.group(3)).upper().replace("-", ".")
    return None if sym == "SWING" else sym


def wants_list(text: str, channel_name: str, home: str = "stocks") -> bool:
    """"swing" in the home channel, or "$swing" anywhere = tonight's VWAP swing list."""
    t = (text or "").strip()
    return bool(SWING.match(t)) and (t[:1] in "$!" or (channel_name or "").lower() == home.lower())


def wants_stages(text: str, channel_name: str, home: str = "stocks") -> bool:
    """"stages" in the home channel, or "$stages" anywhere = the three stage cards (2026-12-22)."""
    t = (text or "").strip()
    return bool(STAGES.match(t)) and (t[:1] in "$!" or (channel_name or "").lower() == home.lower())


def missing_parts(d: dict[str, Any]) -> list[str]:
    out = []
    if not d.get("heat"):
        out.append("no saved option chain (no heatmap, walls may be missing)")
    if not (d.get("levels") or {}).get("flip"):
        out.append("no gamma flip")
    if not d.get("prem"):
        out.append("no $25K+ option trades today (no premium lines)")
    if d.get("bars_src") == "tape":
        out.append("price from our option tape (no 5-min bars)")
    return out


def card_text(d: dict[str, Any]) -> str:
    """2-3 plain lines under the picture."""
    p, t = d.get("plan") or {}, d.get("totals") or {}
    nxt = d.get("next", "")[5:].replace("-", "/")
    lines = [f"**{d['s']}** {d.get('close')} · plan for {nxt}: {p.get('say', '')}"]
    if any(t.get(k) for k in ("call_buy", "call_sell", "put_buy", "put_sell")):
        lines.append(
            f"Today: calls bought ${t.get('call_buy', 0):.1f}M / sold ${t.get('call_sell', 0):.1f}M · "
            f"puts bought ${t.get('put_buy', 0):.1f}M / sold ${t.get('put_sell', 0):.1f}M."
        )
    miss = missing_parts(d)
    if miss:
        lines.append("Not in our data: " + "; ".join(miss) + ".")
    lines.append("_Levels plan = a reading of the levels, not a tested rule._")
    return "\n".join(lines)[:1900]


def fresh(d: dict[str, Any] | None, newest_day: str | None) -> bool:
    return bool(d) and bool(newest_day) and d.get("day") == newest_day


# ---------------------------------------------------------------- files / build / picture
def newest_day() -> str | None:
    try:
        return json.loads((DATA / "index.json").read_text(encoding="utf-8")).get("asof")
    except Exception:
        return None


def have(sym: str) -> bool:
    return (DATA / f"{sym}.json").exists()


def day_file(sym: str) -> dict[str, Any] | None:
    try:
        return json.loads((DATA / "day" / f"{sym}.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def build_one(sym: str) -> dict[str, Any] | None:
    import stock_day

    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory

    st = get_settings()
    stock_day.build(make_session_factory(st), symbols=[sym], settings=st)
    return day_file(sym)


def picture(sym: str) -> list[Path]:
    """Two pictures from the served Stock page, phone width at 2x: (1) ticker strip + price chart with the levels +
    premium lines, (2) the plan + gamma heatmap. One tall picture would be unreadable on a phone."""
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    out: list[Path] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--no-sandbox"])
        try:
            pg = b.new_page(viewport={"width": 600, "height": 1200}, device_scale_factor=2)
            pg.goto(f"{PAGE}/stock.html#stock-{sym}", wait_until="networkidle", timeout=30000)
            pg.wait_for_selector("#pDay", state="visible", timeout=20000)
            pg.add_style_tag(content=".strip{position:static!important}.xp{display:none!important}")
            pg.wait_for_timeout(700)
            a = pg.locator("#strip").bounding_box()
            pr = pg.locator("#fPrem").bounding_box()
            pl = pg.locator("#planBox").bounding_box()
            z = pg.locator("#pDay").bounding_box()
            if not (a and pr and pl and z):
                return out
            for name, y0, y1 in (
                ("chart", a["y"], pr["y"] + pr["height"] + 10),
                ("plan", pl["y"] - 10, z["y"] + z["height"] + 6),
            ):
                png = OUT / f"{sym}_{stamp}_{name}.png"
                pg.screenshot(
                    path=str(png),
                    full_page=True,
                    clip={"x": 0, "y": y0, "width": 600, "height": y1 - y0},
                )
                out.append(png)
        finally:
            b.close()
    return out


def swing_card(sym: str) -> dict[str, Any]:
    """"swing NOW": the live VWAP tile (daily + 4-hour bars from FMP, current price). Blocking - run it in a thread."""
    try:
        import stock_vwap

        from trading_intel.config import get_settings

        return stock_vwap.card(get_settings(), sym)
    except Exception as exc:
        print(f"bot.swing_card_failed {sym} {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        return {"text": f"{sym}: FMP did not answer just now. Try again in a minute.", "pngs": []}


def swing_text() -> str:
    try:
        import stock_vwap

        from trading_intel.config import get_settings
        from trading_intel.memory.db import make_session_factory

        with make_session_factory(get_settings())() as s:
            return stock_vwap.listing(s)[:1900]
    except Exception as exc:
        print(f"bot.swing_failed {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        return "Could not read the swing list right now."


def stage_answer() -> dict[str, Any]:
    """The strength, direction and boxes cards from last night's stage scan. Blocking - run it in a thread."""
    try:
        from trading_intel.scheduler.jobs.stage_cards import with_db

        r = with_db(post=False, explain=True)
    except Exception as exc:  # noqa: BLE001 - the bot must stay up
        print(f"bot.stages_failed {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        r = {}
    return {"text": r.get("text") or "The stage scan is missing or old right now.", "pngs": r.get("pngs") or []}


def make_card(sym: str) -> dict[str, Any]:
    """The options part of a reply: {'text', 'pngs' (list of Path)}. Blocking - run it in a thread."""
    t0 = time.time()
    if not have(sym):
        return {"text": f"{sym}: no options data in our files.", "pngs": []}
    d = day_file(sym)
    if not fresh(d, newest_day()):
        try:
            d = build_one(sym)
        except Exception as exc:
            return {"text": f"{sym}: could not build it now ({type(exc).__name__}).", "pngs": []}
    if not d or not d.get("bars"):
        return {"text": f"{sym}: no price bars for the session.", "pngs": []}
    try:
        pngs = picture(sym)
    except Exception as exc:
        print(f"bot.picture_failed {sym} {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        pngs = []
    print(f"bot.card {sym} pngs={len(pngs)} s={time.time() - t0:.1f}", flush=True)
    return {"text": card_text(d), "pngs": pngs}


# ---------------------------------------------------------------- bot
def main() -> int:
    import discord

    from trading_intel.clients.discord import webhook
    from trading_intel.config import get_settings

    st = get_settings()
    token = webhook(st, "DISCORD_BOT_TOKEN")
    if (
        not token
    ):  # the container restarts itself: wait an hour so a missing token is not a fast restart loop
        print(
            "bot: DISCORD_BOT_TOKEN is not set in .env - nothing to do (sleeping 1 h)", flush=True
        )
        time.sleep(3600)
        return 1
    home = (getattr(st, "DISCORD_BOT_CHANNEL", "") or "stocks").strip()
    users = ids(getattr(st, "DISCORD_BOT_USER_IDS", ""))
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)
    busy = asyncio.Semaphore(2)  # at most 2 pictures at once (NAS CPU)

    @client.event
    async def on_ready() -> None:
        print(f"bot.ready as {client.user} home=#{home} users={len(users) or 'any'}", flush=True)

    @client.event
    async def on_message(msg: Any) -> None:
        if msg.author.bot:
            return
        if wants_list(msg.content, getattr(msg.channel, "name", ""), home):
            if not users or msg.author.id in users:
                await msg.reply(await asyncio.to_thread(swing_text), mention_author=False)
            return
        if wants_stages(msg.content, getattr(msg.channel, "name", ""), home):
            if not users or msg.author.id in users:
                async with busy, msg.channel.typing():
                    res = await asyncio.to_thread(stage_answer)
                await msg.reply(res["text"][:1900], files=[discord.File(str(x)) for x in res["pngs"]], mention_author=False)
            return
        live = swing_ticker(msg.content, getattr(msg.channel, "name", ""), home)
        if live:
            if users and msg.author.id not in users:
                return
            print(f"bot.swing {live} by {msg.author} ({msg.author.id})", flush=True)
            async with busy, msg.channel.typing():
                res = await asyncio.to_thread(swing_card, live)
            await msg.reply(res["text"][:1900], files=[discord.File(str(x)) for x in res["pngs"]], mention_author=False)
            return
        sym, asked = parse_request(msg.content, getattr(msg.channel, "name", ""), home)
        if not sym or (users and msg.author.id not in users):
            return
        if not asked and not have(sym):  # a capital word that is not a ticker: stay quiet
            return
        print(
            f"bot.ask {sym} by {msg.author} ({msg.author.id}) in #{getattr(msg.channel, 'name', '?')}",
            flush=True,
        )
        async with busy, msg.channel.typing():
            res = await asyncio.to_thread(make_card, sym)
        files = [discord.File(str(x)) for x in res["pngs"]]
        await msg.reply(res["text"], files=files, mention_author=False)

    client.run(token, log_handler=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
