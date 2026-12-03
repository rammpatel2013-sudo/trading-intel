"""ES futures-option gamma map (2026-12-03): Schwab quotes -> data/es_map.json (+ es_map.html copy).

Steps: ES futures quote -> find which ES option expiries exist (one probe symbol per root x month) -> ask for the strike
ladder of each -> solve IV from the mark -> dollar gamma by strike, call / put wall, flip. Read-only (GET /quotes).
Run: run_job.sh es_map (DSM every ~10 min in market hours). Needs the weekly Schwab login; without it, keeps the last file.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from trading_intel.market import es_options as eo

ROOT = Path(__file__).resolve().parents[3]
COCKPIT_DATA = ROOT / "scripts" / "cvxmap" / "data"
PAGE_SRC = ROOT / "scripts" / "cvxmap" / "es_map.html"


def build(get_rows, now: datetime | None = None) -> dict:
    """get_rows(list[str]) -> ({sym: row}, login_ok). Returns the JSON object (or {'error': ...})."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(eo.ET).date()
    futs = eo.future_symbols(today, 3)
    rows, ok = get_rows([s for s, _ in futs])
    if not ok:
        return {"error": "no_login"}
    fut_px: dict[str, float] = {}
    for s, _ in futs:
        r = rows.get(s)
        px = (r or {}).get("last") or (r or {}).get("mark")
        if px:
            fut_px[s] = float(px)
    if not fut_px:
        return {"error": "no_future_quote"}
    front_sym = next(s for s, _ in futs if s in fut_px)
    spot = fut_px[front_sym]
    # which expiries exist
    found, _ = get_rows(eo.discovery_symbols(today, spot))
    exps: dict[str, dict] = {}  # root+month -> info
    for sym, r in found.items():
        if r.get("kind") != "FUTURE_OPTION" or not r.get("exp_ms"):
            continue
        d = eo.expiry_date(r["exp_ms"])
        dte = (d - today).days
        root = sym[2:].rsplit("C", 1)[0]  # E1AZ26
        is_q = root.startswith("ES")
        if dte < 0 or dte > (eo.MAX_QUARTER_DAYS if is_q else eo.MAX_WEEKLY_DAYS):
            continue
        exps[root] = {"root": root, "date": d, "dte": dte}
    # strike ladder per expiry
    want: list[str] = []
    for root, info in exps.items():
        for k in eo.ladder(spot, info["dte"]):
            want.append(f"./{root}C{k}")
            want.append(f"./{root}P{k}")
    quotes, _ = get_rows(want)
    parsed = []
    for sym, r in quotes.items():
        body = sym[2:]
        cp_i = max(body.rfind("C"), body.rfind("P"))
        root, cp = body[:cp_i], body[cp_i]
        info = exps.get(root)
        if not info or r.get("strike") is None:
            continue
        parsed.append({"exp": info["date"], "strike": r["strike"], "cp": cp, "bid": r["bid"], "ask": r["ask"], "mark": r["mark"],
                       "last": r["last"], "oi": r["oi"], "vol": r["vol"], "root": root})
    # underlying future for each expiry: first quarterly whose expiry >= option expiry
    fut_for: dict[date, float] = {}
    for info in exps.values():
        for s, fexp in futs:
            if fexp >= info["date"] and s in fut_px:
                fut_for[info["date"]] = fut_px[s]
                break
    book = eo.build_book(parsed, fut_for, now)
    cs = book["contracts"]
    books = {
        "0dte": eo.summarize([c for c in cs if (c["exp"] - today).days == 0], spot),
        "week": eo.summarize([c for c in cs if (c["exp"] - today).days <= 7], spot),
        "all": eo.summarize(cs, spot),
    }
    table = []
    for root, info in sorted(exps.items(), key=lambda kv: kv[1]["date"]):
        mine = [c for c in cs if c["exp"] == info["date"]]
        atm = [c for c in mine if abs(c["k"] - fut_for.get(info["date"], spot)) <= 15]
        table.append({
            "root": root, "date": info["date"].isoformat(), "dte": info["dte"], "contracts": len(mine),
            "oi": round(sum(c["oi"] for c in mine)), "atm_iv": round(sum(c["iv"] for c in atm) / len(atm) * 100, 1) if atm else None,
        })
    return {
        "asof": now.astimezone(eo.ET).isoformat(timespec="seconds"), "contract": front_sym.lstrip("/"), "es": spot,
        "futures": {s.lstrip("/"): p for s, p in fut_px.items()}, "expiries": table, "books": books,
        "skipped_no_iv": book["skipped"], "quotes": len(parsed),
    }


def run(out_dir: Path | None = None, get_rows=None) -> dict:
    if get_rows is None:
        from trading_intel.clients.schwab_fop import get_rows as _g

        get_rows = _g
    folder = out_dir or COCKPIT_DATA
    folder.mkdir(parents=True, exist_ok=True)
    obj = build(get_rows)
    if obj.get("error"):
        return obj
    tmp = folder / "es_map.tmp"
    tmp.write_text(json.dumps(obj, separators=(",", ":"), default=str), encoding="utf-8")
    tmp.replace(folder / "es_map.json")
    if PAGE_SRC.exists():
        shutil.copyfile(PAGE_SRC, folder / "es_map.html")
    a = obj["books"]["all"]
    return {"es": obj["es"], "expiries": len(obj["expiries"]), "quotes": obj["quotes"], "flip": a["flip"], "call_wall": a["call_wall"], "put_wall": a["put_wall"]}


def main() -> int:
    print(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
