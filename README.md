# sql-drift-guard

Catch broken table and column references in raw `.sql` and `.py` files before code hits production.

![sql-drift-guard demo](docs/demo.gif)

<sub>Also available as an HD video: [`docs/demo.mp4`](docs/demo.mp4) (1200×720, H.264 — great for GitHub PRs, LinkedIn, or X).</sub>

## The Problem

When a database column is renamed or a table is dropped, raw SQL strings tucked inside Python files and `.sql` scripts pass linters, type checkers, and often unit tests that mock the database layer. They only blow up in production with `OperationalError: no such column`.

`sql-drift-guard` parses your `CREATE TABLE` schema with [`sqlglot`](https://github.com/tobymao/sqlglot), extracts SQL string literals from Python using the built-in `ast` module (no brittle regexes), and validates every table, alias, column, and query syntax in CI—failing with exit code `1` before bad SQL merges.

## Screenshots & Demo Database

`demo/` contains a complete, runnable SQLite e-commerce database (`users`, `products`, `orders`, `order_items`) built with [`schema-design-checklist.md`](.agents/skills/sql-drift-guard/references/schema-design-checklist.md) — complete with foreign keys, `CHECK` constraints, integer-cent pricing, UTC timestamps, and indexes.

### 1. Catching Drift Before Production (`COLUMN`, `TABLE`, `SYNTAX`)

![sql-drift-guard catching schema drift in demo/queries_broken.py](docs/screenshots/01-drift-report.png)

### 2. Clean Pass After Fixing Queries (`exit 0`)

![sql-drift-guard passing cleanly on demo/queries_fixed.py](docs/screenshots/02-clean-pass.png)

### 3. Live SQLite Demo Database Run

![Running demo/run_demo.py against demo/demo.db](docs/screenshots/03-demo-database.png)

### 4. Machine-Readable JSON for AI Agents & CI (`--json`)

![sql-drift-guard JSON output](docs/screenshots/04-json-output.png)

Run the demo yourself:

```bash
# Build & seed demo/demo.db, run valid queries, and show the runtime crash caught statically
python demo/run_demo.py

# Catch all 4 intentional bugs in demo/queries_broken.py (exits 1)
sql-drift-guard check demo/queries_broken.py --schema demo/schema.sql

# Verify the fixed queries pass cleanly (exits 0)
sql-drift-guard check demo/queries_fixed.py --schema demo/schema.sql
```

## Sample Output

Running against the minimal `examples/` fixture:

```console
$ sql-drift-guard check examples/app_queries.py --schema examples/schema.sql
                            SQL Schema Drift Report
┌────────────────────────────┬────────┬───────────────────┬───────────────────┐
│ Location                   │ Type   │ Message           │ Query             │
├────────────────────────────┼────────┼───────────────────┼───────────────────┤
│ examples/app_queries.py:39 │ COLUMN │ Unknown column    │ SELECT id,        │
│                            │        │ 'user_email' in   │ user_email FROM   │
│                            │        │ table 'users'     │ users WHERE id =  │
│                            │        │                   │ ?                 │
├────────────────────────────┼────────┼───────────────────┼───────────────────┤
│ examples/app_queries.py:45 │ TABLE  │ Unknown table     │ SELECT id,        │
│                            │        │ 'payments'        │ amount_cents FROM │
│                            │        │                   │ payments WHERE    │
│                            │        │                   │ order_id = ?      │
├────────────────────────────┼────────┼───────────────────┼───────────────────┤
│ examples/app_queries.py:51 │ COLUMN │ Unknown column    │ SELECT u.email,   │
│                            │        │ 'total_amount' in │ o.total_amount    │
│                            │        │ table 'orders'    │ FROM users u JOIN │
│                            │        │                   │ orders o ON ...   │
└────────────────────────────┴────────┴───────────────────┴───────────────────┘
✗ Found 3 issues (checked 6 queries in 1 file)
```

Use `--json` for machine-readable output in CI pipelines or PR bots.

## 3-Step Quickstart

1. **Install** (Python 3.11+):
   ```bash
   pip install -e ".[dev]"
   ```

2. **Point it at your code and schema**:
   ```bash
   sql-drift-guard check path/to/src --schema path/to/schema.sql
   ```
   Pass `--dialect postgres` (or any dialect supported by `sqlglot`) to match your database, and `--json` for structured output.

3. **Run the test suite**:
   ```bash
   pytest
   ```

## Use with AI Tools (Agent Skill)

`sql-drift-guard` ships with a cross-tool AI skill that helps agents **design better schemas, plan safe migrations, and automatically verify every query** with `sql-drift-guard check ... --json`.

| AI Tool | How to Use |
| :--- | :--- |
| **Antigravity** | Auto-discovered from [`.agents/skills/sql-drift-guard/SKILL.md`](.agents/skills/sql-drift-guard/SKILL.md). For all projects, copy that folder to `~/.gemini/config/skills/sql-drift-guard/`. |
| **Claude Code** | Copy `.agents/skills/sql-drift-guard/` into `.claude/skills/sql-drift-guard/` (repo) or `~/.claude/skills/sql-drift-guard/` (global). |
| **Claude.ai Projects** | Paste [`integrations/claude-project-instructions.md`](integrations/claude-project-instructions.md) into Project Instructions. |
| **ChatGPT / Custom GPTs** | Paste [`integrations/chatgpt-instructions.md`](integrations/chatgpt-instructions.md) into Instructions and attach your `schema.sql` as a Knowledge file. |
| **Codex / Agent Skills tools** | Reads [`.agents/skills/sql-drift-guard/SKILL.md`](.agents/skills/sql-drift-guard/SKILL.md) directly. |

The skill links progressively to [`schema-design-checklist.md`](.agents/skills/sql-drift-guard/references/schema-design-checklist.md) covering naming, constraints, types, indexing, expand-and-contract migrations, and dialect tips (`sqlite`, `postgres`, `mysql`).

### Example Global Install (PowerShell)

```powershell
# Antigravity (all projects)
Copy-Item -Recurse .agents/skills/sql-drift-guard "$HOME\.gemini\config\skills\sql-drift-guard"

# Claude Code (all projects)
Copy-Item -Recurse .agents/skills/sql-drift-guard "$HOME\.claude\skills\sql-drift-guard"
```

## Roadmap

- **Dialect presets & auto-detection** — first-class configs for PostgreSQL, MySQL, Snowflake, and BigQuery via `pyproject.toml`.
- **f-string & dynamic query support** — safely validate parameterized Python f-strings and string `.format()` templates.
- **Migration replay** — apply sequential `ALTER TABLE` migrations on top of base DDL to compute the effective schema.
- **Pre-commit hook & GitHub PR annotations** — inline diff comments when a schema change breaks an existing query.
