"""Command-line interface for sql-drift-guard."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich import box
from rich.console import Console
from rich.table import Table

from sql_drift_guard import __version__
from sql_drift_guard.scanner import scan_target
from sql_drift_guard.schema import load_schema
from sql_drift_guard.validator import ValidationIssue, validate_queries

_TYPE_STYLES = {
    "syntax_error": ("SYNTAX", "bold red"),
    "unknown_table": ("TABLE", "bold magenta"),
    "unknown_column": ("COLUMN", "bold yellow"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sql-drift-guard",
        description="Detect SQL schema drift in .sql and .py files before code hits production.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check",
        help="Validate SQL queries in a file or directory against a schema file.",
    )
    check_parser.add_argument(
        "target",
        help="Path to a .sql file, .py file, or directory to scan recursively.",
    )
    check_parser.add_argument(
        "--schema",
        required=True,
        help="Path to a .sql file containing CREATE TABLE DDL statements.",
    )
    check_parser.add_argument(
        "--dialect",
        default="sqlite",
        help="SQL dialect for sqlglot parsing (default: sqlite).",
    )
    check_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output results as JSON.",
    )

    return parser


def _render_rich_report(
    console: Console,
    issues: list[ValidationIssue],
    queries_checked: int,
    files_checked: int,
    schema_tables: int,
) -> None:
    if not issues:
        file_word = "file" if files_checked == 1 else "files"
        query_word = "query" if queries_checked == 1 else "queries"
        table_word = "table" if schema_tables == 1 else "tables"
        console.print(
            f"[bold green]✓ No schema drift detected[/bold green] "
            f"[dim](checked {queries_checked} {query_word} in {files_checked} {file_word} "
            f"against {schema_tables} schema {table_word})[/dim]"
        )
        return

    table = Table(
        title="SQL Schema Drift Report",
        box=box.ROUNDED,
        header_style="bold cyan",
        show_lines=True,
    )
    table.add_column("Location", style="bold white", no_wrap=True)
    table.add_column("Type", no_wrap=True)
    table.add_column("Message")
    table.add_column("Query", style="dim")

    for issue in issues:
        label, style = _TYPE_STYLES.get(issue.issue_type, (issue.issue_type.upper(), "bold red"))
        location = f"{issue.file_path.as_posix()}:{issue.line}"
        snippet = " ".join(issue.query.split())
        if len(snippet) > 64:
            snippet = snippet[:61] + "..."
        table.add_row(location, f"[{style}]{label}[/{style}]", issue.message, snippet)

    console.print(table)

    issue_word = "issue" if len(issues) == 1 else "issues"
    file_word = "file" if files_checked == 1 else "files"
    query_word = "query" if queries_checked == 1 else "queries"
    console.print(
        f"[bold red]✗ Found {len(issues)} {issue_word}[/bold red] "
        f"[dim](checked {queries_checked} {query_word} in {files_checked} {file_word})[/dim]"
    )


def _handle_check(args: argparse.Namespace) -> int:
    console = Console()
    err_console = Console(stderr=True)
    schema_path = Path(args.schema)
    target_path = Path(args.target)

    try:
        schema = load_schema(schema_path, dialect=args.dialect)
        # Exclude the schema file itself when scanning a directory that contains it.
        exclude = {schema_path} if target_path.is_dir() else set()
        queries = scan_target(target_path, exclude_paths=exclude)
    except (FileNotFoundError, ValueError, SyntaxError) as exc:
        if args.as_json:
            print(json.dumps({"ok": False, "error": str(exc), "issues": []}, indent=2))
        else:
            err_console.print(f"[bold red]Error:[/bold red] {exc}")
        return 1

    issues = validate_queries(queries, schema, dialect=args.dialect)
    files_checked = len({q.file_path for q in queries})

    if args.as_json:
        payload = {
            "ok": len(issues) == 0,
            "target": target_path.as_posix(),
            "schema": schema_path.as_posix(),
            "dialect": args.dialect,
            "tables_loaded": len(schema),
            "queries_checked": len(queries),
            "issue_count": len(issues),
            "issues": [issue.to_dict() for issue in issues],
        }
        print(json.dumps(payload, indent=2))
    else:
        _render_rich_report(
            console=console,
            issues=issues,
            queries_checked=len(queries),
            files_checked=files_checked,
            schema_tables=len(schema),
        )

    return 0 if not issues else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "check":
        return _handle_check(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
