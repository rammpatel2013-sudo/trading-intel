"""Scheduled job: CNBC "Markets in Turmoil" special -> ``documents`` (2026-11-22, monday1 #6).

The bottom checklist's CNBC item was manual. CNBC airs "Markets in Turmoil" only on violent sell-offs, and
the press / CNBC pages about it are indexed by Google News. We read the public Google News RSS search
(news.google.com/rss/search, a feed meant for automated readers) for the exact phrase, keep items whose
title contains "Markets in Turmoil" and mentions CNBC, and bank each as one ``documents`` row
(source ``cnbc_turmoil``, type ``headline``, kind ``research``, path = article link, sha256 = hash of the link,
ingested_at = the item's publish time). No chunks are written, so knowledge search never sees them.
Read in synthesis/brief_tape.py ("aired in the last 10 sessions").

DSM: chained on the 18:xx "breadth" task (no new task). Manual: python -m trading_intel.scheduler.jobs.news_flags
Descriptive only (rule 4).
"""
from __future__ import annotations

import hashlib
import re
import urllib.request
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trading_intel.config import Settings, get_settings
from trading_intel.memory.models import Document

log = structlog.get_logger(__name__)
FEED = ("https://news.google.com/rss/search?q=%22Markets+in+Turmoil%22+CNBC+when:30d"
        "&hl=en-US&gl=US&ceid=US:en")
SOURCE = "cnbc_turmoil"


def parse(xml: str) -> list[dict]:
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        title = unescape(re.sub(r"<[^>]+>", "", (re.search(r"<title>(.*?)</title>", item, re.S) or [None, ""])[1]))
        link = (re.search(r"<link>(.*?)</link>", item, re.S) or [None, ""])[1].strip()
        pub = (re.search(r"<pubDate>(.*?)</pubDate>", item, re.S) or [None, ""])[1].strip()
        if "markets in turmoil" not in title.lower() or "cnbc" not in title.lower() or not link:
            continue
        try:
            when = parsedate_to_datetime(pub).astimezone(timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        out.append({"title": title[:500], "link": link[:512], "when": when})
    return out


def run(session: Session, settings: Settings | None = None, *, xml: str | None = None) -> dict:
    bound = log.bind(correlation_id=uuid.uuid4().hex, job="news_flags")
    if xml is None:
        req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0 (trading-intel news_flags)"})
        xml = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    items = parse(xml)
    for it in items:
        values = {"path": it["link"], "source": SOURCE, "type": "headline", "kind": "research",
                  "ingested_at": it["when"], "sha256": hashlib.sha256(it["link"].encode()).hexdigest()}
        session.execute(pg_insert(Document).values(values).on_conflict_do_nothing(index_elements=["sha256"]))
    session.commit()
    bound.info("news_flags.done", found=len(items), newest=max((str(i["when"]) for i in items), default=None))
    return {"found": len(items)}


def main() -> None:
    from trading_intel.memory.db import make_session_factory

    settings = get_settings()
    with make_session_factory(settings)() as session:
        print(run(session, settings))


if __name__ == "__main__":
    main()
