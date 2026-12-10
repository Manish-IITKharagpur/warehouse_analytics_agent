"""The only door to the database. Every query is validated here before it runs."""

import os
from pathlib import Path
from typing import Protocol

import duckdb
import pandas as pd

from agent.guardrails import Policy, default_policy, validate

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "warehouse.duckdb"
SCHEMA_SQL = (
    "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
    "WHERE table_schema = 'gold' ORDER BY table_name, ordinal_position"
)
Schema = dict[str, list[tuple[str, str]]]


class QueryRejected(Exception):
    """The guardrails refused the SQL."""


class Backend(Protocol):
    dialect: str

    def run_query(self, sql: str) -> pd.DataFrame: ...

    def get_schema(self) -> Schema: ...


def _checked(sql: str, policy: Policy, dialect: str) -> str:
    result = validate(sql, policy, dialect)
    if not result.ok:
        raise QueryRejected(result.reason)
    return result.sql


def _to_schema(rows: list, policy: Policy) -> Schema:
    """Group columns by table, leaving out tables and columns the agent may not use."""
    schema: Schema = {}
    for table_schema, table, column, dtype in rows:
        name = f"{table_schema}.{table}"
        if name in policy.allowed_tables and column.lower() not in policy.blocked_columns:
            schema.setdefault(name, []).append((column, dtype))
    return schema


class DuckDBBackend:
    dialect = "duckdb"

    def __init__(self, path: Path = DEFAULT_DB_PATH, policy: Policy | None = None) -> None:
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run scripts/build_duckdb.py first.")
        self.path = path
        self.policy = policy or default_policy()

    def _connect(self) -> duckdb.DuckDBPyConnection:
        # read_only stops writes; external access off stops reading files and URLs
        return duckdb.connect(
            str(self.path), read_only=True, config={"enable_external_access": False}
        )

    def run_query(self, sql: str) -> pd.DataFrame:
        safe_sql = _checked(sql, self.policy, self.dialect)
        with self._connect() as con:
            cursor = con.execute(safe_sql)
            columns = [d[0] for d in cursor.description]
            return pd.DataFrame(cursor.fetchmany(self.policy.max_rows), columns=columns)

    def get_schema(self) -> Schema:
        with self._connect() as con:
            return _to_schema(con.execute(SCHEMA_SQL).fetchall(), self.policy)


class SqlServerBackend:
    """Optional live backend. Use a database login that can only SELECT from gold."""

    dialect = "tsql"

    def __init__(self, conn_str: str, policy: Policy | None = None) -> None:
        self.conn_str = conn_str
        self.policy = policy or default_policy()

    def _fetch(self, sql: str) -> tuple[list[str], list]:
        import pyodbc  # optional dependency: uv sync --extra sqlserver

        connection = pyodbc.connect(self.conn_str, readonly=True)
        try:
            cursor = connection.cursor()
            cursor.execute(sql)
            columns = [d[0] for d in cursor.description]
            return columns, [tuple(row) for row in cursor.fetchmany(self.policy.max_rows)]
        finally:
            connection.close()

    def run_query(self, sql: str) -> pd.DataFrame:
        columns, rows = self._fetch(_checked(sql, self.policy, self.dialect))
        return pd.DataFrame(rows, columns=columns)

    def get_schema(self) -> Schema:
        return _to_schema(self._fetch(SCHEMA_SQL)[1], self.policy)


def get_backend() -> Backend:
    """Choose the backend from DB_BACKEND (default: duckdb)."""
    name = os.environ.get("DB_BACKEND", "duckdb").lower()
    if name == "duckdb":
        return DuckDBBackend()
    if name == "sqlserver":
        return SqlServerBackend(os.environ["SQLSERVER_CONN_STR"])
    raise ValueError(f"Unknown DB_BACKEND: {name}")
