"""Big-day hold (2026-12-24): the S&P up 3%+ while still under its 200-day, and whether the next 3 closes keep it."""
from __future__ import annotations

from typing import Any

import pandas as pd

BIG_DAY, HOLD_DAYS = 3.0, 3


def big_days(c: pd.Series) -> list[dict[str, Any]]:
    """Every +3% close under the 200-day, with how the next three closes did against it. A new big day while one is
    still being judged belongs to that one."""
    ma, ret, out = c.rolling(200).mean(), c.pct_change() * 100, []
    v, i, n = c.to_numpy(), 200, len(c)
    while i < n:
        if not (ret.iloc[i] >= BIG_DAY and v[i] < ma.iloc[i]):
            i += 1
            continue
        nxt = [float(x) for x in v[i + 1:i + 1 + HOLD_DAYS]]
        bad = next((k for k, x in enumerate(nxt) if x < v[i]), None)
        state = "failed" if bad is not None else "held" if len(nxt) == HOLD_DAYS else "watching"
        j = i + 1 + (bad if bad is not None else len(nxt) - 1) if nxt else i
        out.append({"day": c.index[i], "line": float(v[i]), "ret": float(ret.iloc[i]), "closes": nxt, "state": state,
                    "done": c.index[j]})
        i = j + 1
    return out
