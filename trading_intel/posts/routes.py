"""Where does this post go? The one lookup every sender uses (2026-12-20).

Order: the ``post_routes`` / ``post_channels`` tables -> the last good copy on disk (scripts/cvxmap/data/posts.json,
so a database hiccup does not move or lose a post) -> the starting values in ``registry.py``. Read again every
minute, so a switch reaches programs that run all day without a restart.
"""
from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from trading_intel.posts import registry

log = structlog.get_logger(__name__)
SAVED = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data" / "posts.json"
FRESH_S = 60.0
_cache: dict[str, Any] = {"at": -1e9, "data": None}


@dataclass(frozen=True)
class Channel:
    name: str
    kind: str                 # discord | telegram | bot
    secret_name: str


@dataclass(frozen=True)
class Route:
    post: str
    on: bool
    to: tuple[Channel, ...]


def job_name() -> str:
    """Name of the running job: ``python -m pkg.jobs.<name>`` or ``python scripts/<name>.py``."""
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    if spec is not None and getattr(spec, "name", None):
        return spec.name.rsplit(".", 1)[-1]
    return Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else ""


def names(send_to: str) -> list[str]:
    return [x.strip().lower() for x in (send_to or "").split(",") if x.strip()]


def seed() -> dict[str, Any]:
    return {"channels": {n: {"kind": k, "secret_name": s} for n, k, s, _ in registry.CHANNELS},
            "posts": {p.post: {"to": names(p.first_to), "on": p.first_on} for p in registry.POSTS}}


def use_db() -> bool:
    return os.environ.get("TI_POSTS_DB", "on") != "off"          # tests: off


def session_factory() -> Any:  # noqa: ANN401
    """Short-lived connections with a 3-second limit: a post must never wait on the database."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import NullPool

    from trading_intel.config import get_settings

    url = get_settings().DATABASE_URL
    args = {"connect_timeout": 3} if url.startswith("postgresql") else {}
    return sessionmaker(bind=create_engine(url, poolclass=NullPool, connect_args=args, future=True), future=True)


def read_db(session: Any) -> dict[str, Any]:  # noqa: ANN401
    from sqlalchemy import select

    from trading_intel.memory.models_posts import PostChannel, PostRoute

    ch = {c.name: {"kind": c.kind, "secret_name": c.secret_name} for c in session.execute(select(PostChannel)).scalars()}
    po = {r.post: {"to": names(r.send_to), "on": bool(r.enabled)} for r in session.execute(select(PostRoute)).scalars()}
    return {"channels": ch, "posts": po}


def save_copy(data: dict[str, Any]) -> bool:
    """Keep the last good list on disk. True when something changed since the last copy."""
    try:
        text = json.dumps(data, indent=1, sort_keys=True)
        if SAVED.parent.is_dir() and (not SAVED.exists() or SAVED.read_text(encoding="utf-8") != text):
            tmp = SAVED.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(text, encoding="utf-8", newline="\n")
            tmp.replace(SAVED)
            return True
    except OSError as exc:
        log.warning("posts.copy_failed", error=type(exc).__name__)
    return False


def load(force: bool = False) -> dict[str, Any]:
    if not force and _cache["data"] is not None and time.monotonic() - _cache["at"] < FRESH_S:
        return _cache["data"]
    data = None
    if use_db():
        try:
            with session_factory()() as s:
                data = read_db(s)
                if not (data["posts"] and data["channels"]):
                    data = None
                elif save_copy(data):                            # switched from another machine: refresh the page here
                    from trading_intel.posts import page

                    page.write(s)
        except Exception as exc:  # noqa: BLE001 - fall through to the saved copy
            log.warning("posts.db_failed", error=type(exc).__name__)
        if not data:
            try:
                data = json.loads(SAVED.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
    base = seed()
    data = data or base
    for part in ("channels", "posts"):                           # a post newer than the table still has a home
        data[part] = {**base[part], **data[part]}
    _cache.update(at=time.monotonic(), data=data)
    return data


def forget() -> None:
    _cache.update(at=-1e9, data=None)


def key_for(post: str | None = None, sender: str = "") -> str:
    """The post's name: given by the caller, else by the Discord sender name, else the running job."""
    return post or registry.BY_SENDER.get(sender, "") or job_name()


def resolve(post: str | None = None, sender: str = "") -> Route | None:
    """The route, or None for a post nobody has listed yet (the caller then does what its code says)."""
    key = key_for(post, sender)
    d = load()
    r = d["posts"].get(key)
    if r is None:
        return None
    to = []
    for n in r["to"]:
        c = d["channels"].get(n)
        if c is None:
            log.warning("posts.unknown_channel", post=key, channel=n)
            continue
        to.append(Channel(n, c["kind"], c["secret_name"]))
    return Route(key, r["on"], tuple(to))


def secret(name: str, settings: Any = None) -> str:  # noqa: ANN401
    """The value of one .env line. A channel added later needs no code change. Never logged (rule 2)."""
    v = getattr(settings, name, None) if settings is not None else None
    if v is None:
        v = os.environ.get(name)
    if v is None:
        try:
            from dotenv import dotenv_values

            from trading_intel.config import _ENV_FILE

            v = dotenv_values(_ENV_FILE).get(name)
        except Exception:  # noqa: BLE001
            v = None
    try:
        v = v.get_secret_value()  # type: ignore[union-attr]
    except AttributeError:
        pass
    return str(v or "").strip()


def record(post: str, to: str, ok: bool) -> None:
    """Last try on the post's row (what the list page shows). Never raises."""
    if not use_db() or not post:
        return
    try:
        from trading_intel.memory.models_posts import PostRoute
        from trading_intel.timeutils import eastern_now

        now = eastern_now().replace(tzinfo=None, microsecond=0)
        with session_factory()() as s:
            r = s.get(PostRoute, post)
            if r is None:                                        # never seen: list it so it cannot hide
                r = PostRoute(post=post[:64], title=f"{post} (not described yet)"[:80], send_to=to or "telegram", enabled=True,
                              code=job_name()[:160], ingested_at=now)
                s.add(r)
            r.last_sent_at, r.last_sent_to, r.last_ok = now, to[:160], ok
            s.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("posts.record_failed", post=post, error=type(exc).__name__)
