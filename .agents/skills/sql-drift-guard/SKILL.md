---
name: sql-drift-guard
description: >-
  Guides AI agents to design clean, durable SQL schemas, make safe migrations,
  and verify raw .sql and .py queries against CREATE TABLE DDL using the
  sql-drift-guard CLI. Activate whenever creating or modifying database schemas,
  renaming or dropping tables/columns, writing or editing SQL queries in .sql or
  .py files, or debugging missing table/column errors.
---

# sql-drift-guard

Use this skill to design better database schemas and prevent SQL schema drift
before changes are committed.

## 1. Check CLI Availability

Verify `sql-drift-guard` is installed before running checks:

```bash
sql-drift-guard --version
```

If missing, install it from this repo (or PyPI once published):

```bash
pip install -e .
```

## 2. When Designing or Updating a Database Schema

1. **Read existing DDL and queries first.** Never invent column or table names
   without reading the schema file (e.g., `schema.sql`) and any files querying it.
2. **Apply [schema-design-checklist.md](./references/schema-design-checklist.md)**
   for naming consistency, constraints, foreign keys, data types, indexes, and
   dialect rules.
3. **Evolve schemas safely (expand-and-contract):**
   - For renames or drops in production systems, prefer adding the new column,
     dual-writing/backfilling, updating all queries, and only then dropping the
     old column.
   - If editing a greenfield or single-commit schema, update every affected query
     in `.sql` and `.py` files in the same change.
4. **Match the project's SQL dialect** (`sqlite`, `postgres`, `mysql`, etc.) and
   pass the matching `--dialect` flag during verification.

## 3. When Writing or Modifying Queries

1. **Verify every identifier against the schema** before writing SQL—check exact
   table names, column names, and join keys.
2. **Use explicit column lists** in application queries instead of `SELECT *` so
   drift is caught immediately and payloads stay predictable.
3. **Use consistent, clear table aliases** (e.g., `users u`, `orders o`) on joins
   and qualify columns in multi-table queries to prevent ambiguity.
4. **Always parameterize values** (`?` for SQLite, `%s` or `$1` for Postgres).
   Never build SQL with string interpolation or unescaped concatenation.
5. **Keep query strings statically scannable** as literal strings starting with
   `SELECT`, `INSERT`, `UPDATE`, or `DELETE` whenever practical so
   `sql-drift-guard` can validate them via Python's `ast`.

## 4. Verification Loop (Required)

After any schema or query change, run `sql-drift-guard` in JSON mode:

```bash
sql-drift-guard check <target> --schema <schema.sql> --dialect <dialect> --json
```

Omit `--dialect` if the project uses SQLite (the default).

Interpret each item in `issues`:

- **`syntax_error`**: Fix malformed SQL or keyword typos before re-running.
- **`unknown_table`**: Either the table name is misspelled/missing from
  `schema.sql`, or a table rename was not propagated to the query.
- **`unknown_column`**: Either the column name/alias is wrong, a column rename
  was not propagated, or a query references a column on the wrong joined table.

Fix every reported issue and **re-run the command until exit code is `0` and
`"issue_count"` is `0`**.

## 5. Manual Checks Beyond Current Static Scope

`sql-drift-guard` currently parses `CREATE TABLE` DDL and validates static
`.sql` statements and Python string literals starting with `SELECT`, `INSERT`,
`UPDATE`, or `DELETE`. Manually double-check:

- Dynamically assembled queries (f-strings, `.format()`, query builders).
- `ALTER TABLE` migrations not yet reflected in the base `CREATE TABLE` schema.
- Data type compatibility, index coverage, and `ON DELETE` behavior.

## 6. Reference Demo

If working in this repository or modeling a new project layout, inspect the
end-to-end SQLite demo in `demo/`:

- `demo/schema.sql` — reference schema with PK/FK, `ON DELETE`, `CHECK`,
  `UNIQUE`, integer-cent pricing, UTC timestamps, and indexes.
- `demo/queries_broken.py` — examples of `unknown_column`, `unknown_table`,
  and `syntax_error` findings (`exit 1`).
- `demo/queries_fixed.py` — drift-free equivalents (`exit 0`).
- `demo/run_demo.py` — seeds `demo/demo.db`, runs the valid queries, and
  demonstrates the runtime `OperationalError` caught statically by the CLI.
