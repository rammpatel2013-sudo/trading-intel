"""Where every post goes + what the NAS runs (0117, 2026-12-20, Mithil "one area we switch and its applied everywhere").

``post_channels``  one destination: a Discord channel or the Telegram chat. The secret itself stays in .env.
``post_routes``    THE list of everything we send. ``send_to`` + ``enabled`` are the switch, read at every send.
``dsm_tasks``      a copy of the NAS Task Scheduler, taken from the NAS itself (the scheduler stays the truth).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from trading_intel.memory.models import Base


class PostChannel(Base):
    __tablename__ = "post_channels"

    name: Mapped[str] = mapped_column(String(32), primary_key=True)     # 'map', 'signal', 'telegram' ...
    kind: Mapped[str] = mapped_column(String(12))                       # discord | telegram | bot
    secret_name: Mapped[str] = mapped_column(String(64))                # the .env line that holds the address
    note: Mapped[str | None] = mapped_column(Text)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class PostRoute(Base):
    __tablename__ = "post_routes"

    post: Mapped[str] = mapped_column(String(64), primary_key=True)     # 'story', 'fear_cards', 'oi_am' ...
    title: Mapped[str] = mapped_column(String(80))
    what: Mapped[str | None] = mapped_column(Text)
    send_to: Mapped[str] = mapped_column(String(160))                   # channel names, comma separated
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    code: Mapped[str | None] = mapped_column(String(160))               # file that builds and sends it
    runs_in: Mapped[str | None] = mapped_column(String(200))            # job names to look for in dsm_tasks.command
    fixed: Mapped[bool] = mapped_column(Boolean, default=False)         # listed only: this table does not steer it
    changed_at: Mapped[datetime | None] = mapped_column(DateTime)       # last switch (ET)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime)     # last try (ET)
    last_sent_to: Mapped[str | None] = mapped_column(String(160))
    last_ok: Mapped[bool | None] = mapped_column(Boolean)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)


class DsmTask(Base):
    __tablename__ = "dsm_tasks"

    task_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)    # Synology's own id
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool | None] = mapped_column(Boolean)
    owner: Mapped[str | None] = mapped_column(String(32))
    kind: Mapped[str | None] = mapped_column(String(40))                # daily / weekly / bootup ...
    days: Mapped[str | None] = mapped_column(String(80))
    run_time: Mapped[str | None] = mapped_column(String(16))            # HH:MM, NAS clock (ET)
    command: Mapped[str | None] = mapped_column(Text)
    last_run: Mapped[str | None] = mapped_column(String(40))
    last_status: Mapped[str | None] = mapped_column(String(80))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime)       # no longer on the NAS
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime)
