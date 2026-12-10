"""Build data/warehouse.duckdb from the exported Gold parquet files.

Run: uv run python scripts/build_duckdb.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
PARQUET_DIR = ROOT / "data" / "gold_export"
DB_PATH = ROOT / "data" / "warehouse.duckdb"
TABLES = ("dim_customers", "dim_products", "fact_sales")
DIMENSION_KEYS = {"dim_customers": "customer_key", "dim_products": "product_key"}


def scalar(con: duckdb.DuckDBPyConnection, sql: str) -> object:
    return con.execute(sql).fetchone()[0]


def load_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE SCHEMA gold")
    for table in TABLES:
        path = (PARQUET_DIR / f"{table}.parquet").as_posix()
        con.execute(f"CREATE TABLE gold.{table} AS SELECT * FROM read_parquet(?)", [path])
        print(f"{table}: {scalar(con, f'SELECT COUNT(*) FROM gold.{table}'):,} rows")


def add_age(con: duckdb.DuckDBPyConnection) -> None:
    """Age in complete years at the latest order date, so answers don't drift over time."""
    as_of = scalar(con, "SELECT MAX(order_date) FROM gold.fact_sales")
    con.execute("ALTER TABLE gold.dim_customers ADD COLUMN age INTEGER")
    con.execute("UPDATE gold.dim_customers SET age = date_sub('year', birthdate, ?::DATE)", [as_of])
    print(f"age computed as of {as_of}")


def check_keys(con: duckdb.DuckDBPyConnection) -> None:
    """Fail on duplicate dimension keys; report fact rows that match no dimension row."""
    for table, key in DIMENSION_KEYS.items():
        duplicates = scalar(con, f"SELECT COUNT({key}) - COUNT(DISTINCT {key}) FROM gold.{table}")
        if duplicates:
            raise SystemExit(f"{table}.{key} has {duplicates} duplicate values")
        orphans = scalar(
            con,
            f"SELECT COUNT(*) FROM gold.fact_sales f ANTI JOIN gold.{table} d ON f.{key} = d.{key}",
        )
        print(f"orphan {key} rows in fact_sales: {orphans}")


def main() -> None:
    DB_PATH.unlink(missing_ok=True)
    con = duckdb.connect(str(DB_PATH))
    try:
        load_tables(con)
        add_age(con)
        check_keys(con)
        total = scalar(con, "SELECT SUM(sales_amount) FROM gold.fact_sales")
        print(f"total sales_amount in DuckDB: {total:,}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
