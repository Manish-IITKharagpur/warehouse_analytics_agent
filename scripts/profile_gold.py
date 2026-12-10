"""Print a profile of every column in the DuckDB gold tables.

Run: uv run python scripts/profile_gold.py
"""

from pathlib import Path

import duckdb

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "warehouse.duckdb"
PII_COLUMNS = {"first_name", "last_name", "birthdate"}
MAX_LISTED_VALUES = 30
RANGE_TYPES = ("INTEGER", "BIGINT", "DECIMAL", "DOUBLE", "DATE")


def profile_column(con: duckdb.DuckDBPyConnection, table: str, column: str, dtype: str) -> str:
    total, filled, distinct = con.execute(
        f'SELECT COUNT(*), COUNT("{column}"), COUNT(DISTINCT "{column}") FROM gold.{table}'
    ).fetchone()
    line = f"  {column} ({dtype}): null {100 * (total - filled) / total:.1f}%, {distinct} distinct"
    if column in PII_COLUMNS:
        return f"{line}, PII (values not shown)"
    if dtype.startswith(RANGE_TYPES):
        low, high = con.execute(
            f'SELECT MIN("{column}"), MAX("{column}") FROM gold.{table}'
        ).fetchone()
        line += f", range {low} to {high}"
    if distinct < MAX_LISTED_VALUES:
        rows = con.execute(f'SELECT DISTINCT "{column}" FROM gold.{table} ORDER BY 1').fetchall()
        line += f", values {[row[0] for row in rows]}"
    return line


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        columns = con.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'gold' ORDER BY table_name, ordinal_position"
        ).fetchall()
        current = None
        for table, column, dtype in columns:
            if table != current:
                current = table
                print(f"\ngold.{table}")
            print(profile_column(con, table, column, dtype))
    finally:
        con.close()


if __name__ == "__main__":
    main()
