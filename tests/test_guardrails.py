import pytest

from agent.guardrails import MAX_ROWS, validate

C = "gold.dim_customers"
F = "gold.fact_sales"


def rejected(sql: str, because: str) -> None:
    result = validate(sql)
    assert not result.ok, f"should be rejected: {sql}"
    assert because in result.reason
    assert result.sql == ""


# --- one SELECT only ---


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1; DROP TABLE x", f"SELECT 1 /* note */; DELETE FROM {F}", "SELECT 1; SELECT 2"],
)
def test_rejects_multiple_statements(sql):
    rejected(sql, "one statement")


def test_rejects_statement_hidden_after_a_comment():
    rejected(f"SELECT 1 -- harmless\n; DROP TABLE {F}", "one statement")


@pytest.mark.parametrize(
    "sql",
    [
        f"DELETE FROM {F}",
        f"UPDATE {F} SET price = 0",
        f"INSERT INTO {F} VALUES (1)",
        f"DROP TABLE {F}",
        f"CREATE TABLE gold.x AS SELECT * FROM {F}",
        f"ALTER TABLE {F} ADD COLUMN x INT",
        f"TRUNCATE TABLE {F}",
        f"COPY {F} TO 'out.csv'",
        "ATTACH 'other.db'",
        "PRAGMA database_list",
        "SET memory_limit = '1GB'",
        f"WITH d AS (DELETE FROM {F} RETURNING *) SELECT COUNT(*) FROM d",
    ],
)
def test_rejects_anything_that_is_not_a_select(sql):
    assert not validate(sql).ok


def test_rejects_text_that_is_not_sql():
    assert not validate("please show me the sales (").ok
    assert not validate("").ok


def test_a_trailing_semicolon_or_comment_is_fine():
    assert validate(f"SELECT COUNT(*) FROM {F}; -- done").ok


# --- only the gold tables ---


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM silver.crm_cust_info",
        "SELECT * FROM fact_sales",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM duckdb_settings",
        "SELECT * FROM 'secrets.csv'",
        f"SELECT COUNT(*) FROM {F} WHERE product_key IN (SELECT id FROM bronze.products)",
    ],
)
def test_rejects_tables_outside_gold(sql):
    rejected(sql, "not allowed")


def test_rejects_table_functions():
    rejected("SELECT * FROM read_text('pyproject.toml')", "not allowed")
    rejected("SELECT * FROM range(1000000000)", "not allowed")


def test_a_cte_name_does_not_unlock_a_real_table_outside_its_scope():
    sql = "SELECT * FROM (WITH duckdb_settings AS (SELECT 1) SELECT 1) t, duckdb_settings"
    rejected(sql, "not allowed")


def test_rejects_recursive_queries():
    rejected(
        "WITH RECURSIVE t AS (SELECT 1 AS n UNION ALL SELECT n FROM t) SELECT n FROM t", "Recursive"
    )


def test_allows_a_valid_cte():
    sql = (
        f"WITH yearly AS (SELECT YEAR(order_date) AS y, SUM(sales_amount) AS revenue FROM {F} "
        "GROUP BY 1), best AS (SELECT * FROM yearly) SELECT * FROM best ORDER BY revenue DESC"
    )
    assert validate(sql).ok


def test_allows_a_join_across_gold_tables():
    sql = (
        f"SELECT c.country, SUM(f.sales_amount) AS revenue FROM {F} f "
        f"JOIN {C} c ON f.customer_key = c.customer_key GROUP BY c.country"
    )
    assert validate(sql).ok


# --- personal data ---


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT first_name FROM {C}",
        f'SELECT "Last_Name" FROM {C}',
        f"SELECT COUNT(*) FROM {C} WHERE birthdate < DATE '1970-01-01'",
        f"SELECT country FROM {C} ORDER BY birthdate",
        f"SELECT COUNT(*) FROM {C} a JOIN {C} b USING (last_name)",
        f"WITH t AS (SELECT first_name AS x FROM {C}) SELECT x FROM t",
    ],
)
def test_rejects_blocked_columns_anywhere_in_the_query(sql):
    rejected(sql, "personal data")


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT * FROM {C}",
        f"SELECT c.* FROM {C} c",
        f"FROM {C}",
        f"SELECT c FROM {C} c",
        f"SELECT dim_customers FROM {C}",
        f"SELECT to_json(c) FROM {C} c",
        f"SELECT #4 FROM {C}",
        f"SELECT COLUMNS('.*name') FROM {C}",
        f"SELECT d FROM {C} AS t(a, b, x, d)",
        f"SELECT COUNT(*) FROM {C} NATURAL JOIN {C} b",
    ],
)
def test_rejects_indirect_ways_to_reach_blocked_columns(sql):
    assert not validate(sql).ok, f"should be rejected: {sql}"


def test_allows_age_and_count_star_on_customers():
    assert validate(f"SELECT country, AVG(age), COUNT(*) FROM {C} GROUP BY country").ok


def test_allows_select_star_on_tables_without_personal_data():
    assert validate("SELECT * FROM gold.dim_products").ok


# --- row cap ---


@pytest.mark.parametrize(
    "tail", ["", " LIMIT 50000", " LIMIT 50%", " FETCH FIRST 5000 ROWS ONLY", " LIMIT 10 + 5000"]
)
def test_caps_the_number_of_rows(tail):
    result = validate(f"SELECT order_number FROM {F}{tail}")
    assert result.ok
    assert result.sql.endswith(f"LIMIT {MAX_ROWS}")


def test_keeps_a_smaller_limit():
    assert validate(f"SELECT order_number FROM {F} LIMIT 5").sql.endswith("LIMIT 5")


def test_caps_rows_in_sql_server_syntax():
    result = validate(f"SELECT order_number FROM {F}", dialect="tsql")
    assert f"TOP {MAX_ROWS}" in result.sql
