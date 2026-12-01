"""
scripts/am_straddle_backfill.py - 2026-12-01 (batch4, build-queue 0u #2, Mithil 11/30 one-by-one Q&A).

Re-reads the SPX 0DTE AM straddle for past sessions from the raw minute files with the fixed rule in gapread.py
(first idx pull >= 09:31, strike nearest that pull's own parity forward) and rewrites ONLY the AM columns of
reports/replay/history.csv (am_straddle, am_iv, am_on_ratio, iv_chg, used_pct, range_pct). Everything else in each
row is kept as the nightly replay wrote it. The vol_tab job then copies the corrected straddles into
straddle_snapshots (source replay) on its next run - run it right after:

    python scripts/am_straddle_backfill.py --from 2026-10-28 --to 2026-11-27
    python -m trading_intel.scheduler.jobs.vol_tab

Bad rows this fixes (tolerance test 11/30): 11/23 200.75 vs ~79, 11/11 24.1 vs ~32. Days with no raw file are left
as they are and listed. Read-only on the raw files; one pass per day file, no vendor calls.
"""
import argparse
import csv
import datetime
import gzip
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # scripts/
REPO = HERE.parent
CVX = HERE / "cvxmap"
sys.path.insert(0, str(CVX))
import gapread  # noqa: E402

AM_COLS = ("am_straddle", "am_iv", "am_on_ratio", "iv_chg", "used_pct", "range_pct")


def am_for_day(raw_path, day_iso, decode, exp_date):
    """First AM read of the day from one raw file (None if no usable pull)."""
    with gzip.open(raw_path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            head = line[:400]
            if '"pull": "idx"' not in head and '"pull":"idx"' not in head:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            ts = str(rec.get("ts", ""))
            if ts[:10] != day_iso or ts[11:16] < gapread.AM_FROM:
                continue
            if ts[11:16] > "10:30":
                return None
            try:
                am = gapread.am_read(decode(rec), day_iso, ts, exp_date)
            except Exception:
                am = None
            if am:
                return am
    return None


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def patch_row(row, am):
    """Rewrite the AM columns of one history.csv row from a fresh AM read (same maths as gapread.summarize)."""
    g = {"prev_close": _f(row.get("prev_close")), "am": am}
    on_st, on_iv = _f(row.get("on_straddle")), _f(row.get("on_iv"))
    if on_st:
        g["on"] = {"straddle": on_st, "iv": on_iv}
    s = gapread.summarize(g, _f(row.get("open")), _f(row.get("close")), _f(row.get("high")), _f(row.get("low")))
    out = dict(row)
    for k in AM_COLS:
        v = s.get(k)
        out[k] = "" if v is None else v
    return out


def run(hist_path, data_dir, d0, d1, decode, exp_date, dry=False):
    with open(hist_path, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        cols, rows = rd.fieldnames, list(rd)
    changed, missing = [], []
    for i, r in enumerate(rows):
        d = r.get("date", "")
        if not (d0 <= d <= d1):
            continue
        raw = os.path.join(data_dir, "raw_%s.ndjson.gz" % d.replace("-", ""))
        if not os.path.exists(raw):
            missing.append(d)
            continue
        am = am_for_day(raw, d, decode, exp_date)
        if not am:
            missing.append(d)
            continue
        new = patch_row(r, am)
        if str(new.get("am_straddle")) != str(r.get("am_straddle")):
            changed.append((d, r.get("am_straddle"), new.get("am_straddle"), am.get("k"), am.get("t")))
        rows[i] = new
    if not dry:
        tmp = Path(str(hist_path) + ".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, hist_path)
    return changed, missing


def main(argv=None):
    ap = argparse.ArgumentParser(prog="am_straddle_backfill")
    ap.add_argument("--from", dest="d0", default="2026-10-28")
    ap.add_argument("--to", dest="d1", default=datetime.date.today().isoformat())
    ap.add_argument("--data", default=str(CVX / "data"))
    ap.add_argument("--hist", default=str(REPO / "reports" / "replay" / "history.csv"))
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    import cvx_live  # the writer's own decoder (same as cvx_replay)
    changed, missing = run(a.hist, a.data, a.d0, a.d1, cvx_live.decode, cvx_live.exp_date, a.dry)
    for d, old, new, k, t in changed:
        print("%s  am_straddle %s -> %s  (strike %s at %s)" % (d, old or "-", new, k, t))
    print(json.dumps({"changed": len(changed), "no_raw_or_no_read": missing, "dry": a.dry}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
