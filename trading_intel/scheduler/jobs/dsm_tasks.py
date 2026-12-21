"""dsm_tasks - created 2026-12-20. Task Scheduler list (stdin) -> ``dsm_tasks``, then the post list page.

Started by scripts/nas/dsm_sync.sh, which pipes ``synoschedtask --get`` in. Also refreshes the descriptions in
``post_routes`` (new posts are added; a switch is never changed) and rewrites scripts/cvxmap/data/posts.html.
"""
from __future__ import annotations

import sys


def main() -> int:
    from trading_intel.config import get_settings
    from trading_intel.memory.db import make_session_factory
    from trading_intel.posts import dsm, page, store
    from trading_intel.scheduler import track

    text = sys.stdin.read()
    tasks = dsm.parse(text)
    if not tasks:
        print(f"dsm_tasks: nothing understood in {len(text)} characters. First lines:")
        print("\n".join(text.splitlines()[:14]))
        return 1
    with make_session_factory(get_settings())() as s:
        res = dsm.store(s, tasks)
        syn = store.sync(s)
        s.commit()
        path = page.write(s)
    print(f"dsm_tasks: {res['tasks']} tasks copied, {res['gone']} gone; {syn['posts']} posts listed, {syn['new']} new; {path}")
    track.report(rows_attempted=len(tasks), rows_written=res["tasks"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
