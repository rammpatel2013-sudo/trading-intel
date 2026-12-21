"""posts - created 2026-12-20. The one switch for everything we send (Discord + Telegram).

Mithil 12/20: "in future I want to change this posting to telegram or different discord channel then its one area we
switch and its applied everywhere". The table is ``post_routes``; every sender reads it at each send (at most a
minute old), so a change needs no code, no ship and no restart.

    posts                                  show the list
    posts story --to telegram              move one post
    posts story --to internal,telegram     send it to both
    posts oi_am --off                      stop it (its job still runs)   --on = start again
    posts --move map signal                everything in one channel goes to another
    posts --channel plan DISCORD_PLAN_WEBHOOK_URL     a new Discord channel (put its address in .env first)
    posts story --test                     send a one-line test where the post goes now
    posts --sync                           add new posts from the code, rewrite the page

NAS: bash scripts/nas/run_job.sh "posts story --to telegram". Page: http://192.168.1.211:8899/posts.html
"""
from __future__ import annotations

import argparse
import sys


def show(d: dict) -> str:
    out = []
    for p in d["posts"]:
        when = "; ".join(f"{t['name']} {t['time'] or ''}".strip() + ("" if t["on"] else " (task off)") for t in p["tasks"])
        out.append(f"{'on ' if p['on'] else 'OFF'} {p['post']:<26} -> {', '.join(p['to']):<22} {p['title']}" + (f"  [{when}]" if when else ""))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.posts import page, routes, store

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("post", nargs="?")
    ap.add_argument("--to", help="channel names, comma separated")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--on", action="store_true")
    g.add_argument("--off", action="store_true")
    ap.add_argument("--move", nargs=2, metavar=("FROM", "TO"))
    ap.add_argument("--channel", nargs=2, metavar=("NAME", "ENV_LINE"))
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--sync", action="store_true")
    a = ap.parse_args(argv)
    if (a.to or a.on or a.off or a.test) and not a.post:
        ap.error("name the post first")
    settings = get_settings()
    with make_session_factory(settings)() as s:
        try:
            if a.sync:
                r = store.sync(s)
                print(f"posts: {r['posts']} listed, {r['new']} new")
            if a.channel:
                store.add_channel(s, *a.channel)
                has = bool(routes.secret(a.channel[1], settings))
                print(f"posts: channel {a.channel[0]} = {a.channel[1]} ({'address found' if has else 'NO ADDRESS in .env here yet'})")
            if a.move:
                print(f"posts: moved {store.move(s, *a.move) or 'nothing'}")
            if a.post and (a.to or a.on or a.off):
                c = store.switch(s, a.post, a.to, True if a.on else False if a.off else None)
                print(f"posts: {c['title']}: {c['before']} -> {c['after']}")
        except ValueError as exc:
            s.rollback()
            print(f"posts: {exc}")
            return 1
        s.commit()
        routes.load(force=True)
        if not (a.post or a.move or a.channel or a.sync):
            print(show(store.listing(s)))
        page.write(s)
    if a.test:
        from trading_intel.posts.deliver import send

        ok = send(a.post, f"**Test:** post `{a.post}` goes here now.", settings=settings)
        print(f"posts: test {'sent' if ok else 'FAILED'}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
