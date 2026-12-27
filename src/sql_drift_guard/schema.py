"""Schema loader powered by sqlglot DDL parsing."""

from __future__ import annotations

from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


def parse_schema_sql(sql_text: str, dialect: str = "sqlite") -> dict[str, set[str]]:
    """Parse CREATE TABLE statements from SQL text into ``{table: {columns}}``.

    All table names and column names are normalized to lowercase.
    """
    try:
        statements = sqlglot.parse(sql_text, read=dialect, error_level=sqlglot.ErrorLevel.RAISE)
    except SqlglotError as exc:
        raise ValueError(f"Failed to parse schema SQL ({dialect}): {exc}") from exc

    schema: dict[str, set[str]] = {}

    for stmt in statements:
        if stmt is None or not isinstance(stmt, exp.Create):
            continue

        if (stmt.args.get("kind") or "").upper() != "TABLE":
            continue

        target = stmt.this
        if not isinstance(target, exp.Schema) or not isinstance(target.this, exp.Table):
            continue

        table_name = target.this.name.lower()
        if not table_name:
            continue

        columns = schema.setdefault(table_name, set())
        for definition in target.expressions:
            if isinstance(definition, exp.ColumnDef) and definition.name:
                columns.add(definition.name.lower())

    return schema


def load_schema(schema_path: str | Path, dialect: str = "sqlite") -> dict[str, set[str]]:
    """Load and parse a ``CREATE TABLE`` schema file from disk."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"Schema file not found: {path}")
    if not path.is_file():
        raise ValueError(f"Schema path is not a file: {path}")

    sql_text = path.read_text(encoding="utf-8")
    return parse_schema_sql(sql_text, dialect=dialect)
