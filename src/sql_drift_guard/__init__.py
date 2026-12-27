"""sql-drift-guard: detect SQL schema drift in .sql and .py files."""

from sql_drift_guard.scanner import QueryLocation, scan_target
from sql_drift_guard.schema import load_schema, parse_schema_sql
from sql_drift_guard.validator import ValidationIssue, validate_queries, validate_query

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "QueryLocation",
    "ValidationIssue",
    "load_schema",
    "parse_schema_sql",
    "scan_target",
    "validate_queries",
    "validate_query",
]
