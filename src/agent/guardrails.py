"""Decide whether a piece of SQL is safe to run, using its parsed tree rather than its text."""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from agent.catalog import load_catalog

MAX_ROWS = 1000
WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Into,
    exp.Command,
    exp.Pragma,
    exp.Set,
)


@dataclass(frozen=True)
class Policy:
    allowed_tables: frozenset[str]
    blocked_columns: frozenset[str]
    pii_tables: frozenset[str]  # tables that contain at least one blocked column
    max_rows: int = MAX_ROWS


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reason: str = ""
    sql: str = ""  # the rewritten SQL to run; empty when rejected


def default_policy() -> Policy:
    catalog = load_catalog()
    blocked = frozenset(name.lower() for name in catalog["blocked_columns"])
    tables = catalog["tables"]
    return Policy(
        allowed_tables=frozenset(name.lower() for name in tables),
        blocked_columns=blocked,
        pii_tables=frozenset(
            name.lower() for name, info in tables.items() if blocked & set(info["columns"])
        ),
    )


def validate(sql: str, policy: Policy | None = None, dialect: str = "duckdb") -> ValidationResult:
    """Run every rule; return the first reason for rejection, or the SQL with a row cap."""
    policy = policy or default_policy()
    try:
        statements = [
            node
            for node in sqlglot.parse(sql, read=dialect)
            if node is not None and not isinstance(node, exp.Semicolon)
        ]
    except SqlglotError as error:
        return ValidationResult(False, f"SQL could not be parsed: {error}")

    if len(statements) != 1:
        return ValidationResult(False, "Exactly one statement is allowed")
    query = statements[0]
    if not isinstance(query, exp.Query) or query.find(*WRITE_NODES):
        return ValidationResult(False, "Only SELECT queries are allowed")

    reason = _check_sources(query, policy) or _check_blocked(query, policy)
    if reason:
        return ValidationResult(False, reason)
    return ValidationResult(True, sql=_cap_rows(query, policy.max_rows).sql(dialect=dialect))


def _check_sources(query: exp.Query, policy: Policy) -> str:
    """Only allowed gold tables, the query's own CTEs and subqueries may be read."""
    if any(with_.args.get("recursive") for with_ in query.find_all(exp.With)):
        return "Recursive queries are not allowed"
    if query.find(exp.Lateral, exp.Unnest):
        return "LATERAL and UNNEST are not allowed"
    for clause in query.find_all(exp.From, exp.Join):
        if not isinstance(clause.this, exp.Table | exp.Subquery):
            return "Only tables and subqueries can be queried"
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            return "Table functions are not allowed"
        if not table.db and _is_cte_name(table):
            continue
        if table.catalog or f"{table.db}.{table.name}".lower() not in policy.allowed_tables:
            allowed = ", ".join(sorted(policy.allowed_tables))
            return f"Table '{table.sql()}' is not allowed. Use: {allowed}"
    return ""


def _is_cte_name(table: exp.Table) -> bool:
    """True if a CTE with this name is visible from where the table is referenced."""
    name = table.name.lower()
    node: exp.Expression = table
    while node.parent is not None:
        parent = node.parent
        if isinstance(parent, exp.With):  # inside a CTE: only earlier CTEs are visible
            visible = parent.expressions[: node.index]
        else:
            with_ = next((v for v in parent.args.values() if isinstance(v, exp.With)), None)
            visible = with_.expressions if with_ is not None and with_ is not node else []
        if any(cte.alias.lower() == name for cte in visible):
            return True
        node = parent
    return False


def _check_blocked(query: exp.Query, policy: Policy) -> str:
    """Stop personal data being read, whether it is named or reached indirectly."""
    for identifier in query.find_all(exp.Identifier):
        if identifier.name.lower() in policy.blocked_columns:
            return f"Column '{identifier.name}' is personal data and cannot be used"

    tables = list(query.find_all(exp.Table))
    if not any(f"{t.db}.{t.name}".lower() in policy.pii_tables for t in tables):
        return ""

    # The rules below close the ways to reach a column without writing its name.
    if query.find(exp.Columns, exp.PositionalColumn, exp.Pivot):
        return "COLUMNS(), positional columns and PIVOT are not allowed on customer data"
    if any(join.method.upper() == "NATURAL" for join in query.find_all(exp.Join)):
        return "NATURAL JOIN is not allowed on customer data"
    if any(t.args.get("alias") and t.args["alias"].columns for t in tables):
        return "Renaming a table's columns is not allowed on customer data"
    for star in query.find_all(exp.Star):
        counted = isinstance(star.parent, exp.Count)
        if not counted:
            return "SELECT * is not allowed on customer data; list the columns you need"

    row_names = {alias.name.lower() for alias in query.find_all(exp.TableAlias)}
    row_names |= {t.name.lower() for t in tables}
    row_names |= {name.split(".")[-1] for name in policy.allowed_tables}
    for column in query.find_all(exp.Column):
        if column.name.lower() in row_names:
            return f"'{column.name}' refers to a whole row; list the columns you need"
    return ""


def _cap_rows(query: exp.Query, max_rows: int) -> exp.Query:
    """Keep a small literal LIMIT; otherwise set LIMIT to max_rows."""
    limit = query.args.get("limit")
    if isinstance(limit, exp.Limit) and not limit.args.get("limit_options"):
        value = limit.expression
        if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= max_rows:
            return query
    return query.limit(max_rows)
