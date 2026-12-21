# CLAUDE.md — Rules for AI-assisted development

This file is the rulebook for any AI coding assistant (Claude, GPT, Cursor, Copilot) working on `trading-intel`. Read this before touching anything.

---

## Project at a glance

`trading-intel` is an institutional-grade stock research system. It ingests options data from ConvexValue, computes regime descriptors (GEX/DEX/VEX/CHEX), runs strategy scanners, detects anomalies, and generates a daily 7 AM AM-summary via Claude API.

**Owner:** Mithil (drmithil@gmail.com)
**Primary data source:** ConvexValue (pro tier)
**Stack:** Python 3.11+, PostgreSQL 16 + pgvector, Streamlit, APScheduler, Anthropic API, Voyage embeddings
**Hosting:** Local dev → Digital Ocean droplet (Phase 7)

---

## Hard rules — never break these

### 1. Data source isolation
- **No direct `convexlib` or `schwabdev` calls outside `trading_intel/clients/`.**
- All downstream code consumes data through the `OptionsDataSource` Protocol (`trading_intel/clients/__init__.py`).
- If you need a new field from Convex, add it to the Protocol + implement in `convex.py` — never reach around the abstraction.

### 2. Secrets handling
- **No credentials in code, ever.** Not in defaults, not in tests, not in comments.
- Real values only in `.env` (gitignored).
- `.env.template` is checked in with empty values + comments describing each key.
- Never log a value from `.env` at INFO level. DEBUG only, and only the prefix (`APP_KEY[:8]…`).

### 3. Database schema management
- All schema changes go through Alembic migrations. No `CREATE TABLE` in application code.
- Migration files in `alembic/versions/`. Each migration is reversible (`upgrade()` + `downgrade()`).
- Never modify an already-applied migration — write a new one.

### 4. The FlashAlpha rule
- **GEX/DEX/VEX/CHEX are regime descriptors, not signals.** Per FlashAlpha backtest research, no single Greek exposure has predictive edge once ATM IV is controlled for.
- Do **not** generate alerts on raw GEX flip crossings, DEX migrations, or VEX changes alone.
- Alerts are emitted only by:
  - Strategy scanners that have been validated (jdintown, internals_composite, options_flow, fib)
  - The probability model (Phase 5+) that combines Greeks + VIX + ATM IV + credit spreads
- This rule is enforced architecturally: only `strategies/` modules write to `signals` table.

### 5. Idempotency for scheduled jobs
- Every scheduler job (`scheduler/jobs/*.py`) must be safely re-runnable.
- Use `INSERT ... ON CONFLICT DO NOTHING` for snapshot writes.
- Job runs are logged to the `pipeline_runs` table by `python -m trading_intel.scheduler.track <job>`
  (what `scripts/nas/run_job.sh` calls). Don't track state in JSON files.
- Writer timestamps come only from `timeutils.eastern_now()` / `eastern_today()` (naive Eastern);
  never `datetime.now()`, `utcnow()` or `date.today()` - NAS containers run UTC. See `docs/db_dictionary.md`.

### 6. No commits with broken tests
- `pytest` must pass before any merge to `main`.
- GitHub Actions enforces this — but check locally first: `pytest -q`.

### 7. Cost-aware LLM usage
- Default LLM provider is **local Ollama** via the `LLMProvider` Protocol in `synthesis/llm.py`. Scheduled jobs (AM summary, weekly synthesis, chunk tagging, embeddings) use the model knobs on `Settings`: `LLM_DAILY_MODEL`, `LLM_WEEKLY_MODEL`, `LLM_TAGGING_MODEL`, `EMBEDDING_MODEL`. No Anthropic / OpenAI calls in any scheduled path.
- Ad-hoc conversational analysis lives in **Claude Desktop**, talking to the MCP server in `trading_intel/mcp/`. The MCP tools run locally and return structured data; Claude Desktop does the chat reasoning. The MCP server itself never calls a cloud LLM.
- If a cloud LLM ever becomes necessary (e.g., a capability local models can't hit), it must be added as a new `LLMProvider` implementation behind the same Protocol and **require an ADR in `docs/decisions/`**. Treat cloud LLM addition with the same gravity as adding a new vendor (rule 1 spirit).
- Log per-call metadata to `am_summaries.tokens_used` and the analog field on other LLM-using tables. Even at $0, latency and output-length drift matter — track them.
- For chunk tagging during PDF ingestion: batch and use `LLM_TAGGING_MODEL` (smallest of the three Ollama models — currently `qwen2.5:7b`).

### 8. One table, one source of truth (database foundation)
- **Raw:** one owner table per data source and grain (bars, chains, tape, FINRA, ...). Collectors write only there,
  upsert on the natural key, never drop or rewrite raw rows. Different grains (per contract, per print, per minute)
  keep their own owner table, keyed by `symbol` + time.
- **Read:** ONE derived row per symbol per session = `compass_daily`. Every per-name daily number we compute (IV, skew,
  dark pool, option tape, volume shelves, stage, scanner flags) is a column there, filled by the Compass build
  (`trading_intel/compass/enrich.py`), its source table named in `docs/db_dictionary.md`. Rebuildable at any time.
- **Never** create a side table that copies numbers already stored, and never a new per-symbol daily derived table.
  Market-level (not per-name) reads go in their job's JSON or an existing market table.
- New table = hand-written migration + dictionary row (kind + source) + natural key + `ingested_at` in the same ship.
- `tests/test_db_rules.py` enforces this (ratchet: legacy exceptions listed there may only shrink). A ship whose
  full `pytest -q` is not green does not ship.

### 9. Sending: one list decides where every post goes (2026-12-20)
- Discord and Telegram posts are rows in `post_routes` (`send_to`, `enabled`); addresses stay in `.env`, named by
  `post_channels`. Never write a channel, a webhook name or an on / off list in code.
- New post = one line in `trading_intel/posts/registry.py` + `trading_intel.posts.deliver.send("<post>", text, files)`.
- Change a destination with the `posts` job or MCP `set_post`. `tests/posts/test_posts.py` enforces this.
- What runs when = the NAS Task Scheduler; `dsm_tasks` is its nightly copy.

---

## Code style

- **Python 3.11+.** Use modern syntax (`match`, `|` union types, structural pattern matching where it improves clarity).
- **Type hints everywhere.** Public functions must have full annotations. Private helpers can elide return types if obvious.
- **Pydantic for DTOs**, dataclasses for internal value objects, SQLAlchemy ORM for DB models.
- **Black** for formatting (line length 100). **Ruff** for linting. Both wired into pre-commit.
- **Pytest** for tests. Fixtures in `tests/conftest.py`. Integration tests marked `@pytest.mark.integration` and skipped in CI unless `INTEGRATION=1`.

### File layout conventions
- Modules under 400 lines. If one grows past that, split it.
- One class per file unless the classes are tightly coupled (e.g., DTOs for one entity).
- Imports: stdlib → third-party → local. Each group alphabetized.
- No `from x import *`.

### Naming
- `snake_case` for functions, variables, modules.
- `PascalCase` for classes.
- `UPPER_SNAKE` for module-level constants.
- DB tables: plural snake_case (`greeks_snapshots`, not `greek_snapshot`).
- Test files mirror source: `tests/clients/test_convex.py` tests `trading_intel/clients/convex.py`.

---

## Architecture patterns

### Dependency injection
Every module that needs external services takes them in `__init__`. No module-level globals for clients.

```python
# Good
class GreeksJob:
    def __init__(self, source: OptionsDataSource, db: Session):
        self.source = source
        self.db = db

# Bad
from trading_intel.clients.convex import ConvexClient
client = ConvexClient()  # module-level — not allowed
```

### Wiring
The composition roots are `trading_intel/scheduler/runner.py` (local scheduler), each `scheduler/jobs/*.py` `main` (the NAS runs jobs one by one from DSM tasks) and `trading_intel/mcp/server.py` (MCP tools). All clients/sessions are instantiated there and passed into modules. (The Streamlit `dashboard/Home.py` root was archived 2026-11-14 - see `archive/README.md`.)

### Config
`trading_intel/config.py` exposes a single `Settings` pydantic-settings object. All env-derived values flow through it. No `os.getenv()` calls scattered through the codebase.

### Errors
- Domain errors: subclass `TradingIntelError` (in `trading_intel/errors.py`).
- External-service errors: catch at the `clients/` boundary, re-raise as `TradingIntelError` subclasses with original as `__cause__`.
- Never `except Exception: pass`. Either handle, log+re-raise, or let it propagate.

### Logging
- `structlog` with JSON output.
- Every job/request gets a `correlation_id` bound to context.
- Levels: DEBUG = dev only; INFO = state transitions; WARNING = recoverable; ERROR = needs attention; CRITICAL = page me.

---

## When making changes

### Adding a new data field from Convex
1. Add to `OptionsDataSource` Protocol in `clients/__init__.py`
2. Implement in `clients/convex.py`
3. Add Alembic migration if it persists
4. Update the relevant `greeks/`, `strategies/`, or `dashboard/` consumer
5. Test that mock and real implementations both return the new field

### Adding a new dashboard view
The Streamlit pages were archived on 2026-11-14 (unused since 10/28; `archive/trading_intel/dashboard/`). Live views go on the
Convex cockpit (`scripts/cvxmap/cvx_cockpit.html`, locked: test-cockpit process in `scripts/cvxmap/test_cockpit/`), reports
go in `scripts/*_report.py`, and ad-hoc views are MCP tools. Data loaders stay in `trading_intel/dashboard/*_data.py` /
`*_view.py` (MCP tools, jobs and reports import them).

### Adding a scheduled job
1. Create `scheduler/jobs/your_job.py` with a `run(session, source) -> None` function
2. Register in `scheduler/runner.py` with a cron expression
3. Make it idempotent
4. Add a corresponding test in `tests/strategies/` or `tests/scheduler/`

### Adding a new strategy
1. Create `trading_intel/strategies/your_strategy.py`
2. Implement the `SignalGenerator` Protocol (returns `list[Signal]`)
3. The strategy is allowed to write to the `signals` table
4. Document the logic in `docs/playbooks/your_strategy.md` (especially if it ports a PDF playbook)

### Touching an Alembic migration
- Never edit an already-applied migration.
- Write a new migration for any schema change.
- Test the `downgrade()` path: `alembic downgrade -1 && alembic upgrade head` should round-trip cleanly.

---

## Things to avoid

- **Pandas in production hot paths.** Use Polars or raw SQL for anything in the request/job critical path. Pandas is fine for dashboard rendering.
- **Synchronous HTTP in async contexts.** Use `httpx.AsyncClient`.
- **Logging values from `.env`.** See rule 2.
- **Storing PII or trade-secret content in commit messages.** PDFs in `data/pdfs/` may be proprietary — never copy excerpts into git history.
- **Adding npm/Node dependencies.** This is a pure Python project.
- **Assuming the NAS runs `runner.py` or that editing source updates the collector.** The NAS collector is a set of DSM Task Scheduler tasks calling a baked-in Docker image; code changes only take effect after an image rebuild (`sudo sh scripts/nas/deploy.sh`; cached layers since 2026-11-14, `--fresh` forces a full `--no-cache` one) (git isn't installed there — update via GitHub tarball). See `archive/MEMORY.md` `### NAS deployment`.
- **Adding more vendors.** `archive/MASTER_PLAN.md` fixes the vendor set. New vendors require an ADR in `docs/decisions/`.

---

## When asked to "make it work"

If a user (Mithil) asks you to "just make it work" or asks for shortcuts that conflict with these rules, push back gently and propose the rule-compliant version. The rules exist because this is a multi-week build and shortcuts compound into pain.

Example pushback:
> "I could hard-code the CONVEX_PASSWORD here to debug faster, but that violates rule 2 (secrets). The right path is to add it to your local `.env` and run from there. Takes 30 extra seconds, prevents a credential leak."

---

## Where to look first when debugging

| Symptom | Look at |
|---|---|
| Convex API errors | `trading_intel/clients/convex.py` + Convex rate-limit metrics in System Health page |
| Wrong Greek values | `trading_intel/greeks/exposures.py` + sample contract in `tests/greeks/test_exposures.py` |
| Scheduler not firing (local/dev) | `scheduler/runner.py` job registry + APScheduler logs |
| Job not running ON THE NAS / new job missing | NAS runs **DSM Task Scheduler** tasks (`docker run ... python -m trading_intel.scheduler.jobs.<X>`), NOT `runner.py`. Rebuild the image (`sudo sh scripts/nas/deploy.sh`) + add a DSM task. See `archive/MEMORY.md` `### NAS deployment`. |
| Dashboard slow | Check page's data loaders — should hit cached/normalized DB tables, not raw Convex calls |
| Migration drift | `alembic current` vs. `alembic heads` |
| Discord alerts not sending | `clients/discord.py` + webhook URL in `.env` |
| Wrong AM summary content | `synthesis/am_summary.py` + recent rows in `am_summaries` table |
| MCP tool returns wrong shape / Claude Desktop missing tools | `trading_intel/mcp/server.py` (composition root) + `mcp/tools.py` (tool functions) — server runs locally; restart Claude Desktop to re-register tools |

---

## Quick links

- Master plan: `archive/MASTER_PLAN.md` (original 12-week plan; archived 2026-11-14 with `LONG_TERM_PLAN.md`)
- Working memory: `archive/MEMORY.md` (archived 2026-11-14; current notes live in the claude.ai project docs)
- Deployment guide: `DEPLOYMENT.md`
- Decision log: `docs/decisions/`
- Learning notes for knowledge gaps: `docs/learning/`

---

*Last updated: May 19, 2026. Update this file whenever architectural rules change.*
