import duckdb
import pytest

from agent.db import DuckDBBackend, QueryRejected, get_backend


@pytest.fixture
def backend(tmp_path):
    """A tiny database, so tests don't need the real one."""
    path = tmp_path / "test.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA gold")
        con.execute("CREATE TABLE gold.dim_customers (customer_key INT, first_name VARCHAR)")
        con.execute("CREATE TABLE gold.fact_sales AS SELECT range AS sales_amount FROM range(1500)")
    return DuckDBBackend(path)


def test_runs_a_query(backend):
    result = backend.run_query("SELECT COUNT(*) AS n FROM gold.fact_sales")
    assert result.to_dict("records") == [{"n": 1500}]


def test_returns_at_most_1000_rows(backend):
    assert len(backend.run_query("SELECT sales_amount FROM gold.fact_sales")) == 1000


def test_refuses_unsafe_sql_even_when_called_directly(backend):
    with pytest.raises(QueryRejected):
        backend.run_query("DELETE FROM gold.fact_sales")


def test_the_connection_itself_cannot_write(backend):
    with backend._connect() as con, pytest.raises(duckdb.Error):
        con.execute("DELETE FROM gold.fact_sales")


def test_the_connection_itself_cannot_read_files(backend):
    with backend._connect() as con, pytest.raises(duckdb.Error):
        con.execute("SELECT * FROM read_text('pyproject.toml')")


def test_schema_hides_blocked_columns(backend):
    columns = [name for name, _ in backend.get_schema()["gold.dim_customers"]]
    assert columns == ["customer_key"]


def test_unknown_backend_is_an_error(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "oracle")
    with pytest.raises(ValueError):
        get_backend()
