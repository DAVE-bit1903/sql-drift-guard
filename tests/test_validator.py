"""Unit and integration tests for sql-drift-guard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sql_drift_guard.cli import main
from sql_drift_guard.scanner import QueryLocation, scan_python_file, scan_sql_file, scan_target
from sql_drift_guard.schema import load_schema, parse_schema_sql
from sql_drift_guard.validator import validate_queries, validate_query

SCHEMA_SQL = """
CREATE TABLE Users (
    ID INTEGER PRIMARY KEY,
    Email TEXT NOT NULL UNIQUE,
    Full_Name TEXT NOT NULL,
    Role TEXT NOT NULL DEFAULT 'member',
    Created_At TEXT NOT NULL
);

CREATE TABLE Orders (
    ID INTEGER PRIMARY KEY,
    User_ID INTEGER NOT NULL,
    Status TEXT NOT NULL DEFAULT 'pending',
    Total_Cents INTEGER NOT NULL,
    Created_At TEXT NOT NULL,
    FOREIGN KEY (User_ID) REFERENCES Users (ID)
);
"""


@pytest.fixture()
def schema() -> dict[str, set[str]]:
    return parse_schema_sql(SCHEMA_SQL, dialect="sqlite")


def _loc(sql: str, file_name: str = "query.py", line: int = 10) -> QueryLocation:
    return QueryLocation(sql=sql, file_path=Path(file_name), line=line)


# ---------------------------------------------------------------------------
# Schema parsing tests
# ---------------------------------------------------------------------------


def test_parse_schema_normalizes_case_and_ignores_constraints(schema: dict[str, set[str]]) -> None:
    assert set(schema.keys()) == {"users", "orders"}
    assert schema["users"] == {"id", "email", "full_name", "role", "created_at"}
    assert schema["orders"] == {"id", "user_id", "status", "total_cents", "created_at"}


def test_parse_schema_postgres_dialect() -> None:
    pg_ddl = """
    CREATE TABLE public.accounts (
        id BIGSERIAL PRIMARY KEY,
        handle VARCHAR(64) NOT NULL
    );
    """
    parsed = parse_schema_sql(pg_ddl, dialect="postgres")
    assert parsed == {"accounts": {"id", "handle"}}


def test_load_schema_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_schema(tmp_path / "does_not_exist.sql")


def test_parse_schema_invalid_sql_raises() -> None:
    with pytest.raises(ValueError, match="Failed to parse schema SQL"):
        parse_schema_sql("CREATE TABLE (broken syntax", dialect="sqlite")


# ---------------------------------------------------------------------------
# Scanner tests
# ---------------------------------------------------------------------------


def test_scan_python_file_uses_ast_and_preserves_lines(tmp_path: Path) -> None:
    py_file = tmp_path / "queries.py"
    py_file.write_text(
        '''"""Selected options module docstring."""

def helpers():
    not_sql = "Updated at noon"
    also_not_sql = "Deleted successfully"
    q1 = "SELECT id, email FROM users"
    q2 = (
        "INSERT INTO orders (user_id, total_cents) "
        "VALUES (?, ?)"
    )
    return not_sql, also_not_sql, q1, q2
''',
        encoding="utf-8",
    )

    queries = scan_python_file(py_file)
    assert len(queries) == 2
    assert queries[0].sql == "SELECT id, email FROM users"
    assert queries[0].line == 6
    assert queries[0].file_path == py_file
    assert queries[1].sql == "INSERT INTO orders (user_id, total_cents) VALUES (?, ?)"
    assert queries[1].line == 8


def test_scan_sql_file_handles_comments_and_quoted_semicolons(tmp_path: Path) -> None:
    sql_file = tmp_path / "queries.sql"
    sql_file.write_text(
        """-- Leading comment
SELECT id, email
FROM users
WHERE email = 'a;b@example.com';

/* Block comment
   spanning lines */
DELETE FROM orders
WHERE status = 'cancelled';
""",
        encoding="utf-8",
    )

    queries = scan_sql_file(sql_file)
    assert len(queries) == 2
    assert queries[0].line == 2
    assert "a;b@example.com" in queries[0].sql
    assert queries[1].line == 8
    assert queries[1].sql.startswith("DELETE FROM orders")


def test_scan_target_recursive_directory(tmp_path: Path) -> None:
    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "repo.py").write_text('Q = "SELECT id FROM users"\n', encoding="utf-8")
    (sub / "report.sql").write_text("SELECT id FROM orders;\n", encoding="utf-8")
    (sub / "notes.txt").write_text("SELECT id FROM fake;\n", encoding="utf-8")

    pycache = tmp_path / "__pycache__"
    pycache.mkdir()
    (pycache / "ignored.py").write_text('Q = "SELECT bad FROM ghost"\n', encoding="utf-8")

    queries = scan_target(tmp_path)
    assert len(queries) == 2
    assert {q.file_path.name for q in queries} == {"repo.py", "report.sql"}


# ---------------------------------------------------------------------------
# Validator tests — valid queries
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id, email FROM users WHERE role = 'admin'",
        "SELECT * FROM users",
        "SELECT u.* FROM users u",
        "SELECT id, email FROM Users WHERE Email = ?",
        "SELECT u.email, o.total_cents FROM users u JOIN orders o ON u.id = o.user_id",
        "SELECT u.email, o.total_cents FROM users AS u INNER JOIN orders AS o ON u.id = o.user_id",
        "SELECT id, email, total_cents FROM users JOIN orders ON users.id = orders.user_id",
        "SELECT COUNT(*) AS order_count FROM orders GROUP BY user_id HAVING order_count > 1 ORDER BY order_count DESC",
        "WITH recent AS (SELECT user_id, total_cents FROM orders) SELECT u.email, r.total_cents FROM users u JOIN recent r ON u.id = r.user_id",
        "SELECT email FROM users WHERE id IN (SELECT user_id FROM orders WHERE status = 'paid')",
        "SELECT email FROM users u WHERE EXISTS (SELECT 1 FROM orders o WHERE o.user_id = u.id)",
        "INSERT INTO users (email, full_name, created_at) VALUES ('a@b.com', 'Alice', '2026-01-01')",
        "INSERT INTO orders (user_id, total_cents, created_at) SELECT id, 1000, created_at FROM users",
        "UPDATE users SET email = 'new@b.com', role = 'admin' WHERE id = 1",
        "DELETE FROM orders WHERE status = 'cancelled' AND user_id = 42",
        "CREATE TABLE audit_log (id INTEGER PRIMARY KEY, note TEXT)",
    ],
)
def test_valid_queries_pass(schema: dict[str, set[str]], sql: str) -> None:
    issues = validate_query(_loc(sql), schema)
    assert issues == []


# ---------------------------------------------------------------------------
# Validator tests — unknown tables
# ---------------------------------------------------------------------------


def test_unknown_table_in_select(schema: dict[str, set[str]]) -> None:
    issues = validate_query(_loc("SELECT p.id, p.amount FROM payments p"), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_table"
    assert "payments" in issues[0].message


def test_unknown_table_in_join_does_not_spam_unqualified_columns(schema: dict[str, set[str]]) -> None:
    sql = "SELECT u.email, p.amount FROM users u JOIN payments p ON u.id = p.user_id"
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_table"
    assert "payments" in issues[0].message


def test_unknown_table_in_insert_update_delete(schema: dict[str, set[str]]) -> None:
    for sql in [
        "INSERT INTO invoices (id) VALUES (1)",
        "UPDATE invoices SET total = 10 WHERE id = 1",
        "DELETE FROM invoices WHERE id = 1",
    ]:
        issues = validate_query(_loc(sql), schema)
        assert len(issues) == 1
        assert issues[0].issue_type == "unknown_table"
        assert "invoices" in issues[0].message


# ---------------------------------------------------------------------------
# Validator tests — unknown columns
# ---------------------------------------------------------------------------


def test_unknown_column_simple_select(schema: dict[str, set[str]]) -> None:
    issues = validate_query(_loc("SELECT id, user_email FROM users"), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "user_email" in issues[0].message
    assert "users" in issues[0].message


def test_unknown_column_aliased_join(schema: dict[str, set[str]]) -> None:
    sql = """
        SELECT u.email, o.total_amount
        FROM users u
        JOIN orders o ON u.id = o.user_id
        WHERE u.is_active = 1
    """
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 2
    assert all(i.issue_type == "unknown_column" for i in issues)
    messages = " ".join(i.message for i in issues)
    assert "total_amount" in messages
    assert "orders" in messages
    assert "is_active" in messages
    assert "users" in messages


def test_unknown_unqualified_column_across_join(schema: dict[str, set[str]]) -> None:
    sql = "SELECT email, nonexistent_col FROM users JOIN orders ON users.id = orders.user_id"
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "nonexistent_col" in issues[0].message


def test_unknown_alias_qualifier(schema: dict[str, set[str]]) -> None:
    sql = "SELECT x.email FROM users u"
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "x" in issues[0].message


def test_unknown_column_in_cte_reference(schema: dict[str, set[str]]) -> None:
    sql = """
        WITH user_emails AS (SELECT id, email FROM users)
        SELECT id, full_name FROM user_emails
    """
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "full_name" in issues[0].message


def test_unknown_column_in_subquery_reported_once(schema: dict[str, set[str]]) -> None:
    sql = "SELECT email FROM users WHERE id IN (SELECT bad_col FROM orders WHERE status = 'paid')"
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "bad_col" in issues[0].message
    assert "orders" in issues[0].message


def test_unknown_column_in_union_branch(schema: dict[str, set[str]]) -> None:
    sql = "SELECT id FROM users UNION SELECT bad_col FROM orders"
    issues = validate_query(_loc(sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "unknown_column"
    assert "bad_col" in issues[0].message
    assert "orders" in issues[0].message


def test_unknown_column_in_insert_update_delete(schema: dict[str, set[str]]) -> None:
    insert_issues = validate_query(
        _loc("INSERT INTO users (email, user_name) VALUES ('a@b.com', 'a')"), schema
    )
    assert len(insert_issues) == 1
    assert insert_issues[0].issue_type == "unknown_column"
    assert "user_name" in insert_issues[0].message

    update_issues = validate_query(
        _loc("UPDATE users SET user_email = 'x@y.com' WHERE deleted_at IS NULL"), schema
    )
    assert len(update_issues) == 2
    assert all(i.issue_type == "unknown_column" for i in update_issues)

    delete_issues = validate_query(
        _loc("DELETE FROM orders WHERE archived = 1"), schema
    )
    assert len(delete_issues) == 1
    assert delete_issues[0].issue_type == "unknown_column"
    assert "archived" in delete_issues[0].message


# ---------------------------------------------------------------------------
# Validator tests — syntax / parse errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_sql",
    [
        "SELECT id FROM",
        "SELECT FROM users WHERE",
        "SELEC id FROM users",
        "SELECT id FROM users WHERE (id = 1",
    ],
)
def test_syntax_errors_are_flagged(schema: dict[str, set[str]], bad_sql: str) -> None:
    issues = validate_query(_loc(bad_sql), schema)
    assert len(issues) == 1
    assert issues[0].issue_type == "syntax_error"
    assert "\x1b" not in issues[0].message


# ---------------------------------------------------------------------------
# CLI end-to-end tests
# ---------------------------------------------------------------------------


def test_cli_returns_zero_on_clean_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    schema_file = tmp_path / "schema.sql"
    schema_file.write_text(SCHEMA_SQL, encoding="utf-8")
    queries_file = tmp_path / "clean.py"
    queries_file.write_text(
        'Q = "SELECT u.email, o.total_cents FROM users u JOIN orders o ON u.id = o.user_id"\n',
        encoding="utf-8",
    )

    exit_code = main(["check", str(queries_file), "--schema", str(schema_file), "--json"])
    assert exit_code == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["issue_count"] == 0
    assert payload["queries_checked"] == 1


def test_cli_returns_one_and_json_on_buggy_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schema_file = tmp_path / "schema.sql"
    schema_file.write_text(SCHEMA_SQL, encoding="utf-8")
    queries_file = tmp_path / "buggy.py"
    queries_file.write_text(
        'Q1 = "SELECT user_email FROM users"\nQ2 = "SELECT id FROM ghost"\n',
        encoding="utf-8",
    )

    exit_code = main(["check", str(queries_file), "--schema", str(schema_file), "--json"])
    assert exit_code == 1

    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["issue_count"] == 2
    assert {issue["type"] for issue in payload["issues"]} == {"unknown_column", "unknown_table"}


def test_validate_queries_aggregates_multiple(schema: dict[str, set[str]]) -> None:
    queries = [
        _loc("SELECT id FROM users", line=1),
        _loc("SELECT bad_col FROM users", line=5),
        _loc("SELECT id FROM missing_tbl", line=9),
    ]
    issues = validate_queries(queries, schema)
    assert [i.line for i in issues] == [5, 9]
