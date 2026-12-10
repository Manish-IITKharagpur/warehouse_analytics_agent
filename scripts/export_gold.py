"""Export the Gold views from SQL Server to parquet files.

Run: uv run --extra sqlserver python scripts/export_gold.py
"""

import os
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pyodbc
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "gold_export"
TABLES = ("dim_customers", "dim_products", "fact_sales")


def fetch_table(cursor: pyodbc.Cursor, table: str) -> pa.Table:
    """Read one Gold view into an Arrow table."""
    cursor.execute(f"SELECT * FROM gold.{table}")
    names = [column[0] for column in cursor.description]
    rows = cursor.fetchall()
    return pa.table({name: [row[i] for row in rows] for i, name in enumerate(names)})


def main() -> None:
    load_dotenv(ROOT / ".env")
    conn_str = os.environ.get("SQLSERVER_CONN_STR")
    if not conn_str:
        raise SystemExit("SQLSERVER_CONN_STR is not set. Copy .env.example to .env.")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    connection = pyodbc.connect(conn_str, readonly=True)
    try:
        cursor = connection.cursor()
        for table in TABLES:
            data = fetch_table(cursor, table)
            pq.write_table(data, OUT_DIR / f"{table}.parquet")
            print(f"{table}: {data.num_rows:,} rows exported")
        cursor.execute("SELECT SUM(CAST(sales_amount AS BIGINT)) FROM gold.fact_sales")
        print(f"total sales_amount in SQL Server: {cursor.fetchone()[0]:,}")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
