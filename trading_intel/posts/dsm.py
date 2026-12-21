"""Read ``synoschedtask --get`` (the Synology Task Scheduler's own list) into ``dsm_tasks`` (2026-12-20).

The NAS scheduler is the truth for what runs when; the table is a copy so the list page and Claude can read it.
Lines look like ``Name: [TI compass]``; a command may run over several lines.
"""
from __future__ import annotations

import re
from typing import Any

KEYS = ("user", "id", "name", "state", "owner", "type", "start date", "days of week", "week of month", "run time",
        "run on the following date", "repeat", "repeat every", "last run time", "last run at", "command", "app", "app name",
        "app args", "status", "setting", "can edit from ui", "can delete from ui", "can edit name", "edit dialog", "edit form",
        "simple edit form", "monthly week", "continue running", "action", "duration", "event", "pre task", "last work hour",
        "first run time")
LINE = re.compile(r"^\s*([A-Za-z][A-Za-z ]{1,30}?)\s*:\s?(.*)$")


def _bare(v: str) -> str:
    v = v.strip()
    return v[1:-1].strip() if v.startswith("[") and v.endswith("]") and v.count("[") == v.count("]") == 1 else v


def parse(text: str) -> list[dict[str, str]]:
    """One dict per task, keys in small letters."""
    out: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    last = first = ""
    for raw in text.replace("\r", "").split("\n"):
        m = LINE.match(raw)
        key = m[1].strip().lower() if m else ""
        if key in KEYS:
            if cur and (key == first or (key == "id" and "id" in cur)):
                out.append(cur)
                cur, first = {}, ""
            first = first or key
            cur[key], last = m[2], key                           # type: ignore[index]
        elif cur and last and raw.strip(" -=\t"):
            cur[last] += "\n" + raw.strip()                      # a command that runs over several lines
    if cur:
        out.append(cur)
    return [{k: _join(v) for k, v in t.items()} for t in out if t.get("id")]


def _join(v: str) -> str:
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        v = v[1:-1]
    return v.strip()


def clock(v: str | None) -> str | None:
    """'[9]:[5]' / '9:5' -> '09:05'."""
    n = re.findall(r"\d+", v or "")
    return f"{int(n[0]):02d}:{int(n[1]):02d}" if len(n) >= 2 else None


def row(t: dict[str, str]) -> dict[str, Any]:
    cut = lambda v, n: (v or None) and v[:n]  # noqa: E731
    return {"task_id": int(re.findall(r"\d+", t["id"])[0]), "name": (_bare(t.get("name", "")) or "?")[:120],
            "enabled": (t.get("state", "").lower().startswith("enabled")) if t.get("state") else None,
            "owner": cut(t.get("owner", ""), 32), "kind": cut(t.get("type", ""), 40), "days": cut(t.get("days of week", ""), 80),
            "run_time": clock(t.get("run time")), "command": t.get("command") or None,
            "last_run": cut(t.get("last run time") or t.get("last run at") or "", 40), "last_status": cut(t.get("status", ""), 80)}


def store(session: Any, tasks: list[dict[str, str]]) -> dict[str, int]:  # noqa: ANN401
    """Upsert every task; a task that is no longer on the NAS keeps its row with ``removed_at``."""
    from sqlalchemy import select

    from trading_intel.memory.models_posts import DsmTask
    from trading_intel.timeutils import eastern_now

    now = eastern_now().replace(tzinfo=None, microsecond=0)
    seen = set()
    for t in map(row, tasks):
        seen.add(t["task_id"])
        r = session.get(DsmTask, t["task_id"])
        if r is None:
            r = DsmTask(task_id=t["task_id"])
            session.add(r)
        for k, v in t.items():
            setattr(r, k, v)
        r.removed_at, r.ingested_at = None, now
    gone = 0
    for r in session.execute(select(DsmTask).where(DsmTask.removed_at.is_(None))).scalars():
        if r.task_id not in seen:
            r.removed_at, gone = now, gone + 1
    session.flush()
    return {"tasks": len(seen), "gone": gone}
