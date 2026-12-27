"""Extract SQL queries from .sql and .py files."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

SQL_KEYWORDS: tuple[str, ...] = ("SELECT", "INSERT", "UPDATE", "DELETE")
IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "node_modules",
        "build",
        "dist",
    }
)


@dataclass(frozen=True)
class QueryLocation:
    """A SQL query extracted from a source file along with its location."""

    sql: str
    file_path: Path
    line: int


def _starts_with_sql_keyword(text: str) -> bool:
    """Return True if *text* starts with SELECT, INSERT, UPDATE, or DELETE."""
    stripped = text.lstrip()
    if not stripped:
        return False

    upper = stripped.upper()
    for keyword in SQL_KEYWORDS:
        if upper.startswith(keyword):
            next_idx = len(keyword)
            if next_idx == len(upper):
                return True
            next_char = upper[next_idx]
            if not (next_char.isalnum() or next_char == "_"):
                return True
    return False


def scan_python_file(file_path: str | Path) -> list[QueryLocation]:
    """Extract SQL string literals from a Python file using the ``ast`` module.

    Captures string constants starting with ``SELECT``, ``INSERT``, ``UPDATE``,
    or ``DELETE`` (case-insensitive, word-boundary checked).
    """
    path = Path(file_path)
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))

    candidates: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _starts_with_sql_keyword(node.value):
                candidates.append((node.lineno, node.col_offset, node.value.strip()))

    candidates.sort(key=lambda item: (item[0], item[1]))
    return [QueryLocation(sql=sql, file_path=path, line=line) for line, _, sql in candidates]


def _split_sql_statements(sql_text: str) -> list[tuple[int, str]]:
    """Split SQL text into ``(start_line, statement)`` pairs without regex.

    Handles single-quoted strings, double-quoted identifiers, ``--`` line
    comments, and ``/* ... */`` block comments so semicolons inside literals
    or comments do not break statement boundaries.
    """
    statements: list[tuple[int, str]] = []
    buf: list[str] = []
    line = 1
    stmt_start_line: int | None = None

    i = 0
    length = len(sql_text)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False

    def _flush() -> None:
        nonlocal stmt_start_line
        statement = "".join(buf).strip()
        if statement and stmt_start_line is not None:
            statements.append((stmt_start_line, statement))
        buf.clear()
        stmt_start_line = None

    while i < length:
        ch = sql_text[i]
        nxt = sql_text[i + 1] if i + 1 < length else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                buf.append(ch)
                line += 1
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            if ch == "\n":
                buf.append(ch)
                line += 1
            i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "\n":
                line += 1
            if ch == "'":
                if nxt == "'":
                    buf.append(nxt)
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == "\n":
                line += 1
            if ch == '"':
                if nxt == '"':
                    buf.append(nxt)
                    i += 2
                    continue
                in_double = False
            i += 1
            continue

        # Not inside a quote or comment.
        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue

        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue

        if ch == ";":
            _flush()
            i += 1
            continue

        if stmt_start_line is None and not ch.isspace():
            stmt_start_line = line

        buf.append(ch)
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch == "\n":
            line += 1

        i += 1

    _flush()
    return statements


def scan_sql_file(file_path: str | Path) -> list[QueryLocation]:
    """Extract SQL statements and starting line numbers from a ``.sql`` file."""
    path = Path(file_path)
    sql_text = path.read_text(encoding="utf-8")
    return [
        QueryLocation(sql=stmt, file_path=path, line=line)
        for line, stmt in _split_sql_statements(sql_text)
    ]


def scan_target(target: str | Path, exclude_paths: set[Path] | None = None) -> list[QueryLocation]:
    """Recursively scan a file or directory for ``.sql`` and ``.py`` files."""
    path = Path(target)
    if not path.exists():
        raise FileNotFoundError(f"Target not found: {path}")

    excluded = {p.resolve() for p in (exclude_paths or set())}

    if path.is_file():
        if path.resolve() in excluded:
            return []
        suffix = path.suffix.lower()
        if suffix == ".py":
            return scan_python_file(path)
        if suffix == ".sql":
            return scan_sql_file(path)
        raise ValueError(f"Unsupported file type '{path.suffix}'. Expected .sql or .py.")

    queries: list[QueryLocation] = []
    for candidate in sorted(path.rglob("*")):
        if not candidate.is_file():
            continue
        if any(
            part in IGNORED_DIRS or part.endswith(".egg-info")
            for part in candidate.relative_to(path).parts[:-1]
        ):
            continue
        if candidate.resolve() in excluded:
            continue

        suffix = candidate.suffix.lower()
        if suffix == ".py":
            queries.extend(scan_python_file(candidate))
        elif suffix == ".sql":
            queries.extend(scan_sql_file(candidate))

    return queries
