"""posts.html: what we send, where it goes, when it runs (2026-12-20). Phone first, no scripts, no addresses."""
# ruff: noqa: E501  (inline HTML templates)
from __future__ import annotations

from html import escape as e
from pathlib import Path
from typing import Any

from trading_intel.posts import store
from trading_intel.timeutils import eastern_now

OUT = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "data" / "posts.html"
CSS = """*{box-sizing:border-box;margin:0}body{background:#101820;color:#F2F6FA;font:17px/1.4 Inter,system-ui,Helvetica,Arial,sans-serif;padding:16px;max-width:1500px;margin:auto}
h1{font-size:28px}h2{font-size:21px;margin:24px 0 10px}.sub{color:#B4C0CC;margin:4px 0 12px}nav a{color:#5CC2FF;margin-right:16px}
.g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}.c{background:#14303F;border-left:6px solid #5CC2FF;padding:10px 14px}
.c.off{background:#1C2935;border-color:#5A6875}.c.bad{border-color:#FF7B7B}.t{font-weight:700;font-size:18px}.w{color:#F2F6FA}.m{color:#B4C0CC;font-size:15px;overflow-wrap:anywhere}
.p{display:inline-block;background:#FFD166;color:#101820;font-weight:700;font-size:14px;padding:1px 9px;border-radius:12px;margin-left:6px}.off .p{background:#5A6875;color:#F2F6FA}code{color:#F2F6FA;font-size:14px}"""


def when(t: dict[str, Any]) -> str:
    d = (t.get("days") or "").strip()
    return " ".join(x for x in (t.get("time") or "", d) if x)


def render(d: dict[str, Any]) -> str:
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in d["posts"]:
        groups.setdefault("Switched off" if not p["on"] else ", ".join(p["to"]), []).append(p)
    kinds = {c["name"]: c["kind"] for c in d["channels"]}
    rank = lambda k: (k == "Switched off", kinds.get(k.split(",")[0]) == "telegram", k)  # noqa: E731
    body = []
    for k in sorted(groups, key=rank):
        first = k.split(",")[0]
        app = "" if k == "Switched off" else "Telegram" if kinds.get(first) == "telegram" else f"Discord #{k}"
        cards = "".join(_card(p) for p in groups[k])
        body.append(f'<h2>{e(app or k)} <span class="m">({len(groups[k])})</span></h2><div class="g">{cards}</div>')
    tasks = "".join(
        f'<div class="c{"" if t["on"] else " off"}"><div class="t">{e(t["name"])}<span class="p">{e(when(t) or t["kind"] or "")}</span></div>'
        + (f'<div class="w">Sends: {e(", ".join(t["posts"]))}</div>' if t["posts"] else "")
        + f'<div class="m">{e(jobs(t["command"]))}</div></div>' for t in d["tasks"])
    copied = f'Copied from the NAS {d["tasks_copied"]:%b %d %H:%M}.' if d["tasks_copied"] else "Not copied from the NAS yet."
    chans = "".join(f'<div class="c"><div class="t">{e(c["name"])}</div><div class="w">{e(c["note"] or "")}</div><div class="m">.env line: {e(c["env_line"])}</div></div>' for c in d["channels"])
    on = sum(p["on"] for p in d["posts"])
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>What we send</title><style>{CSS}</style></head><body>'
            f'<h1>What we send, and where</h1><p class="sub">{len(d["posts"])} posts, {on} on. To change one, ask Claude ("send the story to Telegram") or run the <code>posts</code> job. It applies within a minute. Page made {eastern_now():%b %d %H:%M} ET.</p>'
            f'<nav><a href="#t">NAS tasks</a><a href="#c">Channels</a></nav>{"".join(body)}'
            f'<h2 id="t">NAS tasks <span class="m">({len(d["tasks"])})</span></h2><p class="sub">{copied} To change a time, use the NAS Task Scheduler. This is a copy.</p><div class="g">{tasks}</div>'
            f'<h2 id="c">Channels</h2><div class="g">{chans}</div></body></html>')


def _card(p: dict[str, Any]) -> str:
    bad = p["on"] and p["last_ok"] is False
    t = "; ".join(f'{x["name"]} {when(x)}'.strip() + ("" if x["on"] is not False else " (task off)") for x in p["tasks"])
    last = f'Last sent {p["last_sent"][5:]}' + (" and FAILED" if p["last_ok"] is False else "") if p["last_sent"] else "Not sent since the list started"
    return (f'<div class="c{"" if p["on"] else " off"}{" bad" if bad else ""}"><div class="t">{e(p["title"])}<span class="p">{e(", ".join(p["to"]) if p["on"] else "off")}</span></div>'
            f'<div class="w">{e(p["what"] or "")}</div><div class="m">{e(t) if t else "Runs in: " + e(p["runs_in"] or "")}</div>'
            f'<div class="m">{last}{" · listed only" if p["fixed"] else ""}</div><div class="m">{e(p["post"])} · {e(p["code"] or "")}</div></div>')


def jobs(command: str | None) -> str:
    """The job names in a task's command, without the long NAS paths."""
    import re

    c = re.sub(r"\S*/scripts/nas/", "", command or "")
    return re.sub(r"\b(sudo|bash|run_job\.sh|run_script\.sh)\s+", "", c).strip()[:300]


def write(session: Any, out: Path | None = None) -> str:  # noqa: ANN401
    out = out or OUT
    if not out.parent.is_dir():
        return "page not written (no cockpit folder here)"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(render(store.listing(session)), encoding="utf-8", newline="\n")
    tmp.replace(out)
    return str(out)

