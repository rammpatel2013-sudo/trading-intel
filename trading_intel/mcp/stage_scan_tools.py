"""MCP tool: the stage scan (2026-12-02) - the stageanalysis.net-style scan on our own data. Reads stages.json from
the cockpit server (same file the Stages page reads; built nightly by jobs/stage_scan.py). No vendor call, no DB.
Page: http://192.168.1.211:8899/stages.html. Descriptor only (rule 4).
"""

from __future__ import annotations

from typing import Any

from trading_intel.mcp.cockpit_live import fetch_json

PAGE = "http://192.168.1.211:8899/stages.html"
G_KEYS = ("rank", "rank_chg", "name", "sector", "n", "close", "chg1", "chgw", "stage", "weeks", "sw", "sw_chg", "sd",
          "sd_chg", "mrs", "mrs_chg", "rating", "pct6", "pct30", "next", "pct_next")
S_KEYS = ("sym", "name", "group", "sector", "close", "chg1", "chgw", "stage", "weeks", "sw", "sw_chg", "sd", "sd_chg",
          "mrs", "mrs_chg", "next", "pct_next", "dv")
SORTS = {"rank": lambda r: (r.get("rank") is None, r.get("rank") or 0),
         "score": lambda r: (-(r.get("sw") if r.get("sw") is not None else -1), -(r.get("mrs") or -1e9)),
         "rs": lambda r: -(r.get("mrs") if r.get("mrs") is not None else -1e9),
         "rs_chg": lambda r: -(r.get("mrs_chg") if r.get("mrs_chg") is not None else -1e9),
         "score_chg": lambda r: -(r.get("sw_chg") if r.get("sw_chg") is not None else -99),
         "day": lambda r: -(r.get("chg1") if r.get("chg1") is not None else -1e9),
         "week": lambda r: -(r.get("chgw") if r.get("chgw") is not None else -1e9)}


def _pick(r: dict, keys: tuple) -> dict:
    return {k: r.get(k) for k in keys}


def scan(o: dict, *, view: str = "groups", name: str = "", n: int = 20, stage: str = "", min_score: int = -1,
         sort: str = "") -> dict[str, Any]:
    """Pure (tested): filter / sort the stages.json tables."""
    out: dict[str, Any] = {"asof": o.get("asof"), "built": o.get("built"), "page": PAGE,
                           "score": "our 0-10 stage score (10 weekly checks); 6-10 strong, 4-5 neutral, 0-3 weak",
                           "checks": o.get("checks")}
    groups, stocks = o.get("groups") or [], o.get("stocks") or []
    q = name.strip().lower()
    if q:
        g = next((x for x in groups if q in (x.get("id"), (x.get("name") or "").lower())), None)
        if g:
            mem = sorted((s for s in stocks if s.get("group") == g["name"]), key=SORTS["score"])
            out.update({"group": {**_pick(g, G_KEYS), "hist": g.get("hist")}, "members": [_pick(s, S_KEYS) for s in mem[:n]],
                        "members_total": len(mem)})
            return out
        s = next((x for x in stocks if (x.get("sym") or "").lower() == q), None)
        if s:
            g = next((x for x in groups if x.get("name") == s.get("group")), None)
            out.update({"stock": {**_pick(s, S_KEYS), "checks_passed": [c for c, ok in zip(o.get("checks") or [],
                                                                                          s.get("checks") or []) if ok]},
                        "group": _pick(g, G_KEYS) if g else None})
            return out
        out["error"] = f"no group or stock named {name!r}"
        return out
    rows = groups if view == "groups" else stocks
    if stage:
        rows = [r for r in rows if (r.get("stage") or "").upper().startswith(stage.upper())]
    if min_score >= 0:
        rows = [r for r in rows if (r.get("sw") or -1) >= min_score]
    rows = sorted(rows, key=SORTS.get(sort or ("rank" if view == "groups" else "score"), SORTS["score"]))
    keys = G_KEYS if view == "groups" else S_KEYS
    out.update({"view": view, "total": len(rows), "rows": [_pick(r, keys) for r in rows[:n]]})
    mk = o.get("market") or {}
    if mk.get("p6"):
        out["market"] = {"week": (mk.get("weeks") or [None])[-1], "pct_score6": mk["p6"][-1],
                         "pct_above_30w": (mk.get("p30") or [None])[-1], "stocks": (mk.get("n") or [None])[-1]}
    out["sectors"] = o.get("sectors")
    return out


def register(mcp: Any, settings: Any, session_factory: Any) -> None:  # noqa: ANN401, ARG001
    @mcp.tool()
    def get_stage_scan(view: str = "groups", name: str = "", n: int = 20, stage: str = "", min_score: int = -1,
                       sort: str = "") -> dict[str, Any]:
        """Stage scan (stageanalysis.net style, our own data): every NYSE + Nasdaq stock (~liquid ones) and every
        industry group with our 0-10 stage score (weekly ``sw`` + daily ``sd``, ten Weinstein checks), stage label
        (2A fresh uptrend / 2 / 2B late / "-" = under its 10-week line / 3 topping / 4A / 4 / 4B downtrend / 1 /
        1/3 base), Mansfield RS vs SPY (``mrs``), the price that changes the stage (``next``), and for groups a
        rank, rating and breadth (``pct6`` = % of members scoring 6+, ``pct30`` = % above their 30-week line).
        ``view`` groups (default) / stocks; ``name`` = a group name or a ticker for its detail; ``stage`` prefix
        filter (e.g. "2", "2A", "4"); ``min_score``; ``sort`` rank / score / rs / rs_chg / score_chg / day / week.
        Also returns market breadth and sector breadth. Built nightly; descriptor only."""
        o, err = fetch_json(settings, "stages.json")
        if o is None:
            return {"error": f"stages.json not reachable ({err})", "page": PAGE}
        return scan(o, view=view, name=name, n=max(1, min(int(n), 300)), stage=stage, min_score=int(min_score),
                    sort=sort)
