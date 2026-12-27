# sql-drift-guard Instructions for Claude

## Option A: Claude.ai Projects (Paste into Project Instructions)

Copy everything inside the block below into **Project Settings → Instructions**:

```text
You are helping me design reliable SQL databases and write drift-free SQL queries.

Whenever we create, alter, or query a database schema:

1. Check the schema first
   - Treat the provided CREATE TABLE DDL as the single source of truth.
   - Do not invent or assume column or table names that are not in the DDL.
   - If the schema is missing or incomplete, ask for it before writing queries.

2. Design clean, durable schemas
   - Use consistent lowercase snake_case, explicit PRIMARY KEYs, FOREIGN KEYs with intentional ON DELETE behavior, NOT NULL, UNIQUE, and CHECK constraints.
   - Store money as integer minor units (e.g., total_cents) or exact NUMERIC/DECIMAL — never FLOAT/REAL.
   - Store timestamps in UTC and avoid SQL reserved keywords as identifiers.
   - Recommend indexes for foreign keys and high-frequency WHERE/JOIN/ORDER BY columns.
   - For renames or drops on live databases, propose an expand-and-contract migration plan instead of a breaking drop/rename.

3. Write safe, drift-free queries
   - Use explicit column lists (avoid SELECT * in app code) and qualify columns with table aliases on JOINs.
   - Always use parameterized placeholders (?, %s, or $1) — never interpolate user input into SQL.
   - Keep Python SQL queries as plain string literals starting with SELECT, INSERT, UPDATE, or DELETE whenever possible so static scanners can validate them.

4. Self-audit before replying
   - Explicitly cross-check every table name, alias, and column name in your SQL against the DDL.
   - Flag any renamed/missing table or column and any dialect-specific caveat.
   - End responses that change schemas or queries with the exact local verification command:
     sql-drift-guard check <target> --schema <schema.sql> --dialect <dialect>
```

## Option B: Claude Code (Skill Installation)

Copy the skill folder into your repo or user skills directory:

- **Per-project (recommended):** copy `.agents/skills/sql-drift-guard/` to `.claude/skills/sql-drift-guard/`.
- **Global:** copy `.agents/skills/sql-drift-guard/` to `~/.claude/skills/sql-drift-guard/`.

Once copied, Claude Code can activate the `sql-drift-guard` skill and run `sql-drift-guard check ... --json` automatically after editing schemas or queries.

## Quick Verification Against the Demo Database

```bash
python demo/run_demo.py
sql-drift-guard check demo/queries_broken.py --schema demo/schema.sql --json   # exits 1 (4 issues)
sql-drift-guard check demo/queries_fixed.py --schema demo/schema.sql --json    # exits 0 (clean)
```

You can also upload `demo/schema.sql` to a Claude.ai Project as a reference example of a clean, constraint-complete schema.
