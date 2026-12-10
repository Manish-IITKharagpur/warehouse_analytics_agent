"""Check semantic/catalog.yaml against the DuckDB gold tables.

Run: uv run python scripts/check_catalog.py
"""

from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "semantic" / "catalog.yaml"
DB_PATH = ROOT / "data" / "warehouse.duckdb"
FROM_ALL = (
    "FROM gold.fact_sales f JOIN gold.dim_products p USING (product_key) "
    "JOIN gold.dim_customers c USING (customer_key)"
)


def column_problems(con: duckdb.DuckDBPyConnection, catalog: dict) -> list[str]:
    """Columns that are missing or extra, and listed values that don't match the data."""
    problems = []
    for table, info in catalog["tables"].items():
        actual = {row[0] for row in con.execute(f"DESCRIBE {table}").fetchall()}
        described = set(info["columns"])
        problems += [f"{table}.{c}: not described" for c in sorted(actual - described)]
        problems += [f"{table}.{c}: not in database" for c in sorted(described - actual)]
        for column, details in info["columns"].items():
            if column not in actual or "values" not in details:
                continue
            rows = con.execute(
                f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL"
            ).fetchall()
            if {row[0] for row in rows} != set(details["values"]):
                problems.append(f"{table}.{column}: value list differs from the data")
    return problems


def glossary_problems(con: duckdb.DuckDBPyConnection, catalog: dict) -> list[str]:
    """Glossary SQL that doesn't run."""
    problems = []
    for term, details in catalog["glossary"].items():
        if "sql" not in details:
            continue
        try:
            con.execute(f"SELECT {details['sql']} {FROM_ALL} LIMIT 1")
        except duckdb.Error as error:
            problems.append(f"glossary '{term}': {error}")
    return problems


def main() -> None:
    text = CATALOG_PATH.read_text(encoding="utf-8")
    catalog = yaml.safe_load(text)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        problems = column_problems(con, catalog) + glossary_problems(con, catalog)
    finally:
        con.close()

    marks = sum("# REVIEW " in line for line in text.splitlines() if not line.startswith("#"))
    print(f"glossary terms: {len(catalog['glossary'])}, REVIEW marks left: {marks}")
    if problems:
        raise SystemExit("\n".join(problems))
    print("catalog matches the database")


if __name__ == "__main__":
    main()
