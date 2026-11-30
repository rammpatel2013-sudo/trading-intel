"""DB foundation guard (2026-11-22). Mithil: "one table, one source of truth ... all data we collect follow rules
of this database creation" (CLAUDE.md hard rule 8, docs/db_dictionary.md rules 1-12).

Ratchet: today's legacy exceptions are listed by name below. A NEW table can never join them; a list may only
shrink (when a fix ships, remove the name - the test then fails if the fix is undone). Each name points at its
fix in the DB plan (project doc claude/db-foundation-audit-20261122.md).
"""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path

import trading_intel.memory as memory_pkg
from trading_intel.memory.models import Base

ROOT = Path(__file__).resolve().parents[1]
DICT = ROOT / "docs" / "db_dictionary.md"
KINDS = ("raw", "raw†", "derived", "view", "llm", "report", "retired", "manual")
PER_NAME_READ = "compass_daily"          # THE one derived row per symbol per day

# rule 2 - tables without a natural key (PK other than id, or UNIQUE). Fix: step 5 / D18.
NO_KEY_LEGACY = {"pipeline_runs", "signals", "theme_observations"}
# rule 1 - derived per-symbol-per-day tables other than compass_daily. Fix: fold into compass_daily (audit F1).
PER_NAME_DERIVED_LEGACY = {"equity_stages",
                           "gex_transition_daily", "map_daily", "oi_chain_daily", "straddle_snapshots",
                           "desk_gamma_daily", "equity_call_iv", "swing_features", "sector_snapshots"}
AUDIT_COLS = {"ingested_at", "created_at", "computed_at", "updated_at", "fetched_at", "captured_at", "run_at",
              "started_at", "built_at", "ts_ingested"}


def _tables() -> dict:
    for m in pkgutil.iter_modules(memory_pkg.__path__):
        if m.name.startswith("models"):
            importlib.import_module(f"trading_intel.memory.{m.name}")
    return dict(Base.metadata.tables)


def _dict_rows() -> dict[str, list[str]]:
    out = {}
    for line in DICT.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\| `([a-z0-9_]+)` \|", line)
        if m:
            out[m.group(1)] = [c.strip() for c in line.strip().strip("|").split("|")]
    return out


def _has_natural_key(t) -> bool:  # noqa: ANN001
    pk = [c.name for c in t.primary_key.columns]
    if pk and pk != ["id"]:
        return True
    if any(type(c).__name__ == "UniqueConstraint" for c in t.constraints):
        return True
    return any(i.unique for i in t.indexes)


def test_every_table_has_a_natural_key() -> None:
    bad = sorted(n for n, t in _tables().items() if not _has_natural_key(t) and n not in NO_KEY_LEGACY)
    assert not bad, f"rule 2: give these a PK or UNIQUE natural key: {bad}"
    fixed = sorted(n for n in NO_KEY_LEGACY if n in _tables() and _has_natural_key(_tables()[n]))
    assert not fixed, f"fixed - remove from NO_KEY_LEGACY: {fixed}"


def test_dictionary_kind_and_source_are_filled() -> None:
    rows = _dict_rows()
    bad = []
    for name, cells in rows.items():
        kind = cells[-1].lower()
        if not kind.startswith(KINDS):
            bad.append(f"{name}: kind '{cells[-1]}'")
        if cells[-2] in ("", "—", "-"):
            bad.append(f"{name}: Source column empty (say the vendor, or which tables it is built from)")
    assert not bad, "docs/db_dictionary.md:\n" + "\n".join(bad)


def _key_cols(t) -> set[str]:  # noqa: ANN001
    pk = [c.name for c in t.primary_key.columns]
    ks = set(pk) if pk != ["id"] else set()
    for c in t.constraints:
        if type(c).__name__ == "UniqueConstraint":
            ks |= {x.name for x in c.columns}
    for i in t.indexes:
        if i.unique:
            ks |= {x.name for x in i.columns}
    return ks


DAY_KEYS = {"date", "ts", "as_of", "trade_date"}


def _per_name_daily_derived() -> set[str]:
    rows, out = _dict_rows(), set()
    for name, t in _tables().items():
        k = _key_cols(t)
        day = k & DAY_KEYS
        if "symbol" not in k or not day or not k <= {"symbol", "source", *DAY_KEYS}:
            continue
        if any(str(t.c[d].type) != "DATE" for d in day):        # intraday snapshots are a different grain
            continue
        if (rows.get(name) or [""])[-1].lower().startswith(("derived", "raw†")):
            out.add(name)
    return out


def test_one_derived_row_per_symbol_per_day() -> None:
    """Rule 1 + hard rule 8: per-name daily numbers we compute go into compass_daily as columns."""
    found = _per_name_daily_derived() - {PER_NAME_READ}
    new = sorted(found - PER_NAME_DERIVED_LEGACY)
    assert not new, ("hard rule 8: a new per-symbol daily DERIVED table - add these as compass_daily columns "
                     f"(compass/enrich.py) instead: {new}")
    gone = sorted(PER_NAME_DERIVED_LEGACY - found)
    assert not gone, f"folded / dropped - remove from PER_NAME_DERIVED_LEGACY: {gone}"


def test_new_tables_have_an_audit_time() -> None:
    """Rule 6 for tables created from migration 0075 on (the legacy ones are listed in the audit doc)."""
    vers = ROOT / "alembic" / "versions"
    newer = set()
    for p in vers.glob("*.py"):
        m = re.match(r"(\d{4})_", p.name)
        if m and int(m.group(1)) >= 75:
            newer |= set(re.findall(r'create_table\(\s*"([a-z0-9_]+)"', p.read_text(encoding="utf-8")))
    tables = _tables()
    bad = sorted(n for n in newer if n in tables and not (set(tables[n].c.keys()) & AUDIT_COLS))
    assert not bad, f"rule 6: add ingested_at (eastern_now()) to: {bad}"


def test_alembic_chain_is_linear_with_downgrades() -> None:
    """Rule 12: one head, unique revision ids, every migration can be undone."""
    revs, downs, no_down = {}, set(), []
    for p in (ROOT / "alembic" / "versions").glob("*.py"):
        src = p.read_text(encoding="utf-8")
        r = re.search(r'^revision(?:: str)?\s*=\s*["\']([^"\']+)', src, re.M)
        d = re.search(r'^down_revision(?:: [^=]+)?\s*=\s*(.+)$', src, re.M)
        if not r:
            continue
        assert r.group(1) not in revs, f"duplicate revision id {r.group(1)}: {p.name} and {revs[r.group(1)]}"
        revs[r.group(1)] = p.name
        downs |= set(re.findall(r'["\']([^"\']+)["\']', d.group(1))) if d else set()
        body = src.split("def downgrade", 1)
        if len(body) < 2 or re.fullmatch(r"\s*\(\)\s*(->\s*None)?\s*:\s*(pass|\.\.\.)?\s*", body[1].split("\ndef ", 1)[0]):
            no_down.append(p.name)
    heads = sorted(set(revs) - downs)
    assert len(heads) == 1, f"alembic must have ONE head, found {heads}"
    assert not no_down, f"rule 12: give these a working downgrade(): {sorted(no_down)}"


def test_no_create_table_outside_alembic() -> None:
    bad = []
    for base in ("trading_intel", "scripts"):
        for p in (ROOT / base).rglob("*.py"):
            if "alembic" in p.parts:
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                code = line.split("#", 1)[0]
                if re.search(r"\bCREATE\s+TABLE\b", code, re.I) and "TEMP" not in code.upper():
                    bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert not bad, "schema changes go through alembic only:\n" + "\n".join(bad)
