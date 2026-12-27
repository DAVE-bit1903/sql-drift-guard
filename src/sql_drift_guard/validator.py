"""Validate extracted SQL queries against a parsed table/column schema."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, build_scope

from sql_drift_guard.scanner import QueryLocation

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean_parse_error(exc: Exception) -> str:
    """Strip embedded ANSI escape codes from sqlglot parse errors."""
    return _ANSI_ESCAPE_RE.sub("", str(exc)).strip()

# DDL / session statements that are not validated for table/column drift.
_DML_SKIP_STATEMENTS = (
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Pragma,
    exp.Use,
    exp.Set,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
)


@dataclass(frozen=True)
class ValidationIssue:
    """A single schema drift or SQL syntax issue."""

    file_path: Path
    line: int
    issue_type: str
    message: str
    query: str

    def to_dict(self) -> dict[str, object]:
        return {
            "file": self.file_path.as_posix(),
            "line": self.line,
            "type": self.issue_type,
            "message": self.message,
            "query": _compact_query(self.query),
        }


def _compact_query(query: str, max_len: int = 120) -> str:
    collapsed = " ".join(query.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3] + "..."


def _set_op_scopes(scope: Scope) -> list[Scope]:
    """Return child scopes for UNION/INTERSECT/EXCEPT across sqlglot versions."""
    return list(
        getattr(scope, "set_operation_scopes", None)
        or getattr(scope, "union_scopes", None)
        or ()
    )


def _derive_scope_columns(
    scope: Scope,
    schema: dict[str, set[str]],
    memo: dict[int, set[str] | None],
) -> set[str] | None:
    """Infer the lowercase output column names exposed by a query scope.

    Returns ``None`` if the output column set cannot be determined completely
    (for example, ``SELECT *`` from an unknown table).
    """
    scope_id = id(scope)
    if scope_id in memo:
        return memo[scope_id]

    expr = scope.expression
    if isinstance(expr, exp.SetOperation):
        branches = _set_op_scopes(scope)
        result = _derive_scope_columns(branches[0], schema, memo) if branches else None
        memo[scope_id] = result
        return result

    if not isinstance(expr, exp.Select):
        memo[scope_id] = None
        return None

    output: set[str] = set()
    for projection in expr.expressions:
        if isinstance(projection, exp.Star):
            for _, source in scope.selected_sources.values():
                if isinstance(source, exp.Table):
                    table_cols = schema.get(source.name.lower())
                    if table_cols is None:
                        memo[scope_id] = None
                        return None
                    output.update(table_cols)
                elif isinstance(source, Scope):
                    sub_cols = _derive_scope_columns(source, schema, memo)
                    if sub_cols is None:
                        memo[scope_id] = None
                        return None
                    output.update(sub_cols)
        elif isinstance(projection, exp.Column) and projection.is_star:
            qualifier = projection.table.lower()
            entry = scope.selected_sources.get(qualifier) or (None, scope.sources.get(qualifier))
            source = entry[1]
            if isinstance(source, exp.Table):
                table_cols = schema.get(source.name.lower())
                if table_cols is None:
                    memo[scope_id] = None
                    return None
                output.update(table_cols)
            elif isinstance(source, Scope):
                sub_cols = _derive_scope_columns(source, schema, memo)
                if sub_cols is None:
                    memo[scope_id] = None
                    return None
                output.update(sub_cols)
            else:
                memo[scope_id] = None
                return None
        elif isinstance(projection, exp.Alias) and projection.alias:
            output.add(projection.alias.lower())
        elif isinstance(projection, exp.Column) and projection.name:
            output.add(projection.name.lower())

    memo[scope_id] = output
    return output


def _select_output_aliases(expr: exp.Expression) -> set[str]:
    """Return explicit SELECT aliases (valid in GROUP BY / ORDER BY / HAVING)."""
    if not isinstance(expr, exp.Select):
        return set()
    return {
        proj.alias.lower()
        for proj in expr.expressions
        if isinstance(proj, exp.Alias) and proj.alias
    }


def _in_clause(node: exp.Expression, clause_types: tuple[type[exp.Expression], ...]) -> bool:
    parent = node.parent
    while parent is not None:
        if isinstance(parent, clause_types):
            return True
        if isinstance(parent, (exp.Select, exp.Subquery, exp.Union)):
            break
        parent = parent.parent
    return False


def _validate_scope_tree(
    root_scope: Scope,
    query: QueryLocation,
    schema: dict[str, set[str]],
    issues: list[ValidationIssue],
    outer_sources: dict[str, tuple[str, set[str] | None]] | None = None,
) -> None:
    """Validate all tables and columns across a sqlglot ``Scope`` tree."""
    memo: dict[int, set[str] | None] = {}

    def _visit(
        scope: Scope,
        inherited_sources: dict[str, tuple[str, set[str] | None]],
    ) -> None:
        # Resolve child scopes (CTEs, derived tables, subqueries) first so
        # CTE / derived-table output columns are available if needed.
        cte_names = {name.lower() for name in scope.cte_sources}
        local_sources: dict[str, tuple[str, set[str] | None]] = {}
        unknown_tables_seen: set[str] = set()
        has_unresolvable_source = False

        for alias, (_, source) in scope.selected_sources.items():
            alias_key = alias.lower()
            if isinstance(source, exp.Table):
                table_name = source.name.lower()
                if not table_name:
                    continue
                if table_name not in schema:
                    has_unresolvable_source = True
                    local_sources[alias_key] = (table_name, None)
                    if table_name not in unknown_tables_seen and table_name not in cte_names:
                        unknown_tables_seen.add(table_name)
                        issues.append(
                            ValidationIssue(
                                file_path=query.file_path,
                                line=query.line,
                                issue_type="unknown_table",
                                message=f"Unknown table '{table_name}'",
                                query=query.sql,
                            )
                        )
                else:
                    local_sources[alias_key] = (table_name, schema[table_name])
            elif isinstance(source, Scope):
                cols = _derive_scope_columns(source, schema, memo)
                if cols is None:
                    has_unresolvable_source = True
                local_sources[alias_key] = (alias_key, cols)

        visible_sources = {**inherited_sources, **local_sources}
        output_aliases = _select_output_aliases(scope.expression)

        # Validate columns belonging directly to this scope (excluding columns
        # nested inside child subqueries, which are validated in their own scope).
        for col in scope.columns:
            if col.is_star or not col.name:
                continue
            if _belongs_to_nested_query(col, scope.expression):
                continue

            col_name = col.name.lower()
            qualifier = col.table.lower() if col.table else ""

            if qualifier:
                resolved = visible_sources.get(qualifier)
                if resolved is None:
                    issues.append(
                        ValidationIssue(
                            file_path=query.file_path,
                            line=query.line,
                            issue_type="unknown_column",
                            message=f"Unknown table or alias '{qualifier}' for column '{qualifier}.{col_name}'",
                            query=query.sql,
                        )
                    )
                    continue

                source_label, source_cols = resolved
                # Skip column check when the referenced table itself was already flagged as unknown
                # or when a derived table uses SELECT * over an unknown table.
                if source_cols is None:
                    continue

                if col_name not in source_cols:
                    issues.append(
                        ValidationIssue(
                            file_path=query.file_path,
                            line=query.line,
                            issue_type="unknown_column",
                            message=f"Unknown column '{col_name}' in table '{source_label}'",
                            query=query.sql,
                        )
                    )
            else:
                # Unqualified column reference.
                if col_name in output_aliases and _in_clause(
                    col, (exp.Group, exp.Order, exp.Having)
                ):
                    continue

                if not local_sources and not inherited_sources:
                    continue

                # Check local sources first, then correlated outer sources.
                candidate_sources = list(local_sources.values())
                found = any(
                    cols is not None and col_name in cols for _, cols in candidate_sources
                )
                if not found:
                    found = any(
                        cols is not None and col_name in cols
                        for _, cols in inherited_sources.values()
                    )

                if found:
                    continue

                # Avoid false positives when one of the active sources has unknown columns.
                if has_unresolvable_source:
                    continue

                if len(local_sources) == 1:
                    only_label = next(iter(local_sources.values()))[0]
                    message = f"Unknown column '{col_name}' in table '{only_label}'"
                elif local_sources:
                    table_labels = ", ".join(
                        sorted({label for label, _ in local_sources.values()})
                    )
                    message = f"Unknown column '{col_name}' in tables ({table_labels})"
                else:
                    message = f"Unknown column '{col_name}'"

                issues.append(
                    ValidationIssue(
                        file_path=query.file_path,
                        line=query.line,
                        issue_type="unknown_column",
                        message=message,
                        query=query.sql,
                    )
                )

        # Recurse into CTEs, derived tables, and subqueries.
        for cte_scope in scope.cte_scopes:
            _visit(cte_scope, {})
        for derived_scope in scope.derived_table_scopes:
            _visit(derived_scope, {})
        for subquery_scope in scope.subquery_scopes:
            _visit(subquery_scope, visible_sources)
        for set_op_scope in _set_op_scopes(scope):
            _visit(set_op_scope, inherited_sources)

    _visit(root_scope, outer_sources or {})


def _collect_dml_sources(
    expr: exp.Expression,
    query: QueryLocation,
    schema: dict[str, set[str]],
    issues: list[ValidationIssue],
) -> tuple[str | None, dict[str, tuple[str, set[str] | None]], bool]:
    """Collect target/FROM/JOIN table aliases for UPDATE or DELETE statements."""
    sources: dict[str, tuple[str, set[str] | None]] = {}
    has_unknown = False
    target_table_name: str | None = None

    def _register_table(table: exp.Table, is_target: bool = False) -> None:
        nonlocal has_unknown, target_table_name
        table_name = table.name.lower()
        if not table_name:
            return
        if is_target:
            target_table_name = table_name
        alias_key = (table.alias or table.name).lower()
        if table_name not in schema:
            has_unknown = True
            sources[alias_key] = (table_name, None)
            issues.append(
                ValidationIssue(
                    file_path=query.file_path,
                    line=query.line,
                    issue_type="unknown_table",
                    message=f"Unknown table '{table_name}'",
                    query=query.sql,
                )
            )
        else:
            sources[alias_key] = (table_name, schema[table_name])

    if isinstance(expr.this, exp.Table):
        _register_table(expr.this, is_target=True)

    from_clause = expr.args.get("from_") or expr.args.get("from")
    if isinstance(from_clause, exp.Expression):
        for table in from_clause.find_all(exp.Table):
            if _belongs_to_nested_query(table, expr):
                continue
            _register_table(table)

    for join in expr.args.get("joins") or []:
        if isinstance(join.this, exp.Table):
            _register_table(join.this)
        elif isinstance(join.this, (exp.Subquery, exp.Select)):
            sub_scope = build_scope(join.this)
            if sub_scope is not None:
                _validate_scope_tree(sub_scope, query, schema, issues)
                alias = join.this.alias.lower() if join.this.alias else ""
                if alias:
                    cols = _derive_scope_columns(sub_scope, schema, {})
                    if cols is None:
                        has_unknown = True
                    sources[alias] = (alias, cols)

    for table in expr.args.get("tables") or []:
        if isinstance(table, exp.Table):
            _register_table(table)

    using_clause = expr.args.get("using")
    if isinstance(using_clause, exp.Expression):
        for table in using_clause.find_all(exp.Table):
            if _belongs_to_nested_query(table, expr):
                continue
            _register_table(table)

    return target_table_name, sources, has_unknown


def _belongs_to_nested_query(node: exp.Expression, root: exp.Expression) -> bool:
    parent = node.parent
    while parent is not None and parent is not root:
        if isinstance(parent, (exp.Select, exp.Subquery, exp.SetOperation)):
            return True
        parent = parent.parent
    return False


def _validate_dml_columns(
    expr: exp.Expression,
    query: QueryLocation,
    schema: dict[str, set[str]],
    issues: list[ValidationIssue],
    target_table_name: str | None,
    sources: dict[str, tuple[str, set[str] | None]],
    has_unknown: bool,
) -> None:
    """Validate columns in UPDATE / DELETE expressions and nested subqueries."""
    # Validate any nested SELECT / Subquery with outer sources visible.
    for sub in expr.find_all(exp.Select):
        if _belongs_to_nested_query(sub, expr):
            continue
        scope = build_scope(sub)
        if scope is not None:
            _validate_scope_tree(scope, query, schema, issues, outer_sources=sources)

    # Validate non-subquery columns belonging directly to the UPDATE / DELETE.
    for col in expr.find_all(exp.Column):
        if col.is_star or not col.name:
            continue
        if _belongs_to_nested_query(col, expr):
            continue

        col_name = col.name.lower()
        qualifier = col.table.lower() if col.table else ""

        # LHS of SET col = val in UPDATE must belong to the target table.
        is_set_lhs = (
            isinstance(expr, exp.Update)
            and isinstance(col.parent, exp.EQ)
            and col.parent.this is col
            and col.parent in expr.expressions
        )
        if is_set_lhs and target_table_name is not None:
            target_cols = schema.get(target_table_name)
            if target_cols is not None and col_name not in target_cols:
                issues.append(
                    ValidationIssue(
                        file_path=query.file_path,
                        line=query.line,
                        issue_type="unknown_column",
                        message=f"Unknown column '{col_name}' in table '{target_table_name}'",
                        query=query.sql,
                    )
                )
            continue

        if qualifier:
            resolved = sources.get(qualifier)
            if resolved is None:
                issues.append(
                    ValidationIssue(
                        file_path=query.file_path,
                        line=query.line,
                        issue_type="unknown_column",
                        message=f"Unknown table or alias '{qualifier}' for column '{qualifier}.{col_name}'",
                        query=query.sql,
                    )
                )
                continue
            label, cols = resolved
            if cols is not None and col_name not in cols:
                issues.append(
                    ValidationIssue(
                        file_path=query.file_path,
                        line=query.line,
                        issue_type="unknown_column",
                        message=f"Unknown column '{col_name}' in table '{label}'",
                        query=query.sql,
                    )
                )
        else:
            if not sources:
                continue
            if any(cols is not None and col_name in cols for _, cols in sources.values()):
                continue
            if has_unknown:
                continue
            if len(sources) == 1:
                only_label = next(iter(sources.values()))[0]
                message = f"Unknown column '{col_name}' in table '{only_label}'"
            else:
                table_labels = ", ".join(sorted({label for label, _ in sources.values()}))
                message = f"Unknown column '{col_name}' in tables ({table_labels})"
            issues.append(
                ValidationIssue(
                    file_path=query.file_path,
                    line=query.line,
                    issue_type="unknown_column",
                    message=message,
                    query=query.sql,
                )
            )


def _validate_insert(
    expr: exp.Insert,
    query: QueryLocation,
    schema: dict[str, set[str]],
    issues: list[ValidationIssue],
) -> None:
    target = expr.this
    table_name: str | None = None
    explicit_columns: list[str] = []

    if isinstance(target, exp.Schema) and isinstance(target.this, exp.Table):
        table_name = target.this.name.lower()
        explicit_columns = [
            col.name.lower() for col in target.expressions if col.name
        ]
    elif isinstance(target, exp.Table):
        table_name = target.name.lower()

    if table_name:
        if table_name not in schema:
            issues.append(
                ValidationIssue(
                    file_path=query.file_path,
                    line=query.line,
                    issue_type="unknown_table",
                    message=f"Unknown table '{table_name}'",
                    query=query.sql,
                )
            )
        else:
            table_cols = schema[table_name]
            for col_name in explicit_columns:
                if col_name not in table_cols:
                    issues.append(
                        ValidationIssue(
                            file_path=query.file_path,
                            line=query.line,
                            issue_type="unknown_column",
                            message=f"Unknown column '{col_name}' in table '{table_name}'",
                            query=query.sql,
                        )
                    )

    if isinstance(expr.expression, (exp.Select, exp.Union, exp.Subquery)):
        scope = build_scope(expr.expression)
        if scope is not None:
            _validate_scope_tree(scope, query, schema, issues)


def _deduplicate(issues: list[ValidationIssue]) -> list[ValidationIssue]:
    seen: set[tuple[Path, int, str, str]] = set()
    result: list[ValidationIssue] = []
    for issue in issues:
        key = (issue.file_path, issue.line, issue.issue_type, issue.message)
        if key not in seen:
            seen.add(key)
            result.append(issue)
    return result


def validate_query(
    query: QueryLocation,
    schema: dict[str, set[str]],
    dialect: str = "sqlite",
) -> list[ValidationIssue]:
    """Parse and validate a single extracted SQL query against *schema*."""
    try:
        expression = sqlglot.parse_one(
            query.sql,
            read=dialect,
            error_level=sqlglot.ErrorLevel.RAISE,
        )
    except SqlglotError as exc:
        return [
            ValidationIssue(
                file_path=query.file_path,
                line=query.line,
                issue_type="syntax_error",
                message=f"SQL parse error: {_clean_parse_error(exc)}",
                query=query.sql,
            )
        ]

    if isinstance(expression, exp.Command):
        return [
            ValidationIssue(
                file_path=query.file_path,
                line=query.line,
                issue_type="syntax_error",
                message="SQL parse error: unrecognized or malformed SQL statement",
                query=query.sql,
            )
        ]

    if isinstance(expression, _DML_SKIP_STATEMENTS):
        return []

    issues: list[ValidationIssue] = []

    if isinstance(expression, exp.Insert):
        _validate_insert(expression, query, schema, issues)
    elif isinstance(expression, (exp.Update, exp.Delete)):
        target_name, sources, has_unknown = _collect_dml_sources(
            expression, query, schema, issues
        )
        _validate_dml_columns(
            expression, query, schema, issues, target_name, sources, has_unknown
        )
    else:
        scope = build_scope(expression)
        if scope is not None:
            _validate_scope_tree(scope, query, schema, issues)

    return _deduplicate(issues)


def validate_queries(
    queries: Sequence[QueryLocation],
    schema: dict[str, set[str]],
    dialect: str = "sqlite",
) -> list[ValidationIssue]:
    """Validate a sequence of extracted queries against *schema*."""
    all_issues: list[ValidationIssue] = []
    for query in queries:
        all_issues.extend(validate_query(query, schema, dialect=dialect))
    return all_issues
