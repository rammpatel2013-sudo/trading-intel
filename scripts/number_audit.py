#!/usr/bin/env python
"""number_audit.py - 2026-12-23. In how many places do we store each number, and do they agree? READ-ONLY.

    python scripts/number_audit.py NVDA                 newest finished session
    python scripts/number_audit.py NVDA MU --day 2026-12-22 --only close,sector

Mithil 12/23: "how to audit again for every data we pull like this". For every number in memory/number_owners.py it reads
each table that holds one for that stock and day and prints it beside the owner's value: DIFFERS = a second copy that shows
something else, NOT LISTED = a column nobody has classified yet. Stamps (the price at a pull) may differ; copies may not."""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trading_intel.memory.number_owners import CONTRACT_COLS, NUMBERS, SLICE, Number  # noqa: E402

DAY_COLS = ("date", "trade_date", "day", "as_of", "ts", "ts_et", "minute", "ts_ingested", "week")
KEY_COLS = ("symbol", "root", "underlying")
AGREE = 0.0005
COLUMNS_SQL = ("select table_name, column_name, data_type from information_schema.columns where table_schema = 'public' "
               "order by table_name, ordinal_position")


def schema(query: Callable[[str], list]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for t, c, typ in query(COLUMNS_SQL):
        out.setdefault(t, {})[c] = typ
    return {t: c for t, c in out.items() if "_bak" not in t and not t.endswith("_old")}


def places(cols: dict[str, dict[str, str]], n: Number) -> list[tuple[str, str]]:
    """(table.column, kind) in the real database; kind 'NOT LISTED' = nobody has classified it."""
    rx, out = re.compile(n.pattern), []
    for t, cs in cols.items():
        if any(k in cs for k in KEY_COLS) and not CONTRACT_COLS & set(cs):
            for c in cs:
                if rx.search(c):
                    key = f"{t}.{c}"
                    out.append((key, "owner" if key == n.owner else n.others.get(key, "NOT LISTED")))
    order = ("owner", "copy", "mirror", "NOT LISTED", "view", "raw", "stamp", "other", "old")
    return sorted(out, key=lambda x: (order.index(x[1]), x[0]))


def newest(query: Callable[[str], list], cols: dict[str, str], table: str, column: str, sym: str, day: date) -> Any:  # noqa: ANN401
    """The last value of that day (a table without a day: its one row)."""
    key = next(k for k in KEY_COLS if k in cols)
    d = next((x for x in DAY_COLS if x in cols and cols[x].startswith(("date", "timestamp"))), None)
    where = f"\"{key}\" = '{sym}' and \"{column}\" is not null"
    if table in SLICE:
        where += f" and {SLICE[table]}"
    if d and table != "equity_profiles":
        where += f" and \"{d}\" >= '{day}' and \"{d}\" < date '{day}' + 1"
    got = query(f'select "{column}" from "{table}" where {where}' + (f' order by "{d}" desc' if d else "") + " limit 1")  # noqa: S608
    return got[0][0] if got else None


def verdict(kind: str, v: Any, own: Any) -> str:  # noqa: ANN401
    if kind == "owner":
        return "THE OWNER"
    if v is None or own is None:
        return kind
    try:
        a, b = float(v), float(own)
        same = math.isclose(a, b, rel_tol=AGREE, abs_tol=1e-9)
    except (TypeError, ValueError):
        same = str(v) == str(own)
    return f"{kind}, same" if same else f"{kind}, DIFFERS"


# 2026-12-23: an index has one flip and one gamma PER BOOK (today, week, month, all expiries). Comparing them across books
# says nothing, so SPX / SPY / QQQ list the house levels by book instead.
INDEX3 = ("SPX", "SPY", "QQQ")
BY_BOOK = {"net gamma": "gex_at_spot_bn", "gamma flip": "gamma_flip"}


def by_book(query: Callable[[str], list], n: Number, sym: str, day: date) -> dict:
    col = BY_BOOK[n.label]
    got = query(f"select distinct on (book) book, \"{col}\" from sd_levels where symbol = '{sym}' and ts >= '{day}' "  # noqa: S608
                f"and ts < date '{day}' + 1 and \"{col}\" is not null order by book, ts desc")
    return {"number": f"{n.label}, by book", "rows": [(f"sd_levels.{col} [{b}]", v, "THE OWNER of this book") for b, v in got]}


def audit(query: Callable[[str], list], sym: str, day: date, only: set[str] | None = None) -> list[dict]:
    if not re.fullmatch(r"[A-Z0-9.\-]{1,12}", sym):
        raise ValueError(f"not a ticker: {sym!r}")
    cols, out = schema(query), []
    for n in NUMBERS:
        if only and n.label not in only:
            continue
        if sym in INDEX3 and n.label in BY_BOOK:
            out.append(by_book(query, n, sym, day))
            continue
        rows = [(k, kind, newest(query, cols[k.split(".")[0]], *k.split("."), sym, day)) for k, kind in places(cols, n)]
        own = next((v for _, kind, v in rows if kind == "owner"), None)
        out.append({"number": n.label, "rows": [(k, v, verdict(kind, v, own)) for k, kind, v in rows]})
    return out


def show(res: list[dict]) -> str:
    out, bad = [], 0
    for r in res:
        held = [x for x in r["rows"] if x[1] is not None]
        off = [x for x in held if x[2] in ("copy, DIFFERS", "mirror, DIFFERS", "NOT LISTED, DIFFERS")]
        bad += len(off)
        out.append(f"\n{r['number'].upper()}: stored in {len(held)} places" + (f", {len(off)} second copies disagree" if off else ""))
        out += [f"  {k:42} {v if not isinstance(v, float) else round(v, 4)!s:>18}   {w}" for k, v, w in held]
        out += [f"  {k:42} {'(empty)':>18}   {w}" for k, v, w in r["rows"] if v is None and (w == "THE OWNER" or w[:3] == "NOT")]
    return "\n".join([*out, f"\n{bad} second copies disagree with their owner."])


def main() -> int:
    from sqlalchemy import text

    from trading_intel.config import get_settings
    from trading_intel.market.prices import finished_session
    from trading_intel.memory.db import make_session_factory

    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--day", type=lambda x: datetime.strptime(x, "%Y-%m-%d").date())
    ap.add_argument("--only", help="comma list of number names")
    a = ap.parse_args()
    with make_session_factory(get_settings())() as s:
        s.execute(text("set transaction read only"))
        for sym in a.symbols:
            print(f"=== {sym.upper()} {a.day or finished_session()}")
            print(show(audit(lambda q: list(s.execute(text(q)).all()), sym.upper(), a.day or finished_session(),
                             set(a.only.split(",")) if a.only else None)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
