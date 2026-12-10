"""Load semantic/catalog.yaml and pick the parts relevant to a question."""

import re
from functools import lru_cache
from pathlib import Path

import yaml

CATALOG_PATH = Path(__file__).resolve().parents[2] / "semantic" / "catalog.yaml"


@lru_cache
def load_catalog(path: Path = CATALOG_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _mentions(question: str, word: str) -> bool:
    """Whole-word match that also accepts a plural."""
    return re.search(rf"\b{re.escape(word.lower())}(s|es)?\b", question.lower()) is not None


def select_tables(question: str, catalog: dict) -> list[str]:
    """Plain keyword matching. With three tables there is no need for embeddings."""
    selected = []
    for table, info in catalog["tables"].items():
        words = list(info.get("keywords", []))
        words += [name.replace("_", " ") for name in info["columns"] if not name.endswith("key")]
        words += [str(v) for c in info["columns"].values() for v in c.get("values", [])]
        words = [w for w in words if w.lower() not in {"yes", "no", "n/a"}]
        if any(_mentions(question, word) for word in words):
            selected.append(table)
    return selected or list(catalog["tables"])


def build_context(tables: list[str], catalog: dict) -> str:
    """The schema text shown to the model. Blocked columns are never included."""
    blocked = set(catalog["blocked_columns"])
    lines = []
    for table in tables:
        info = catalog["tables"][table]
        lines.append(f"\nTable {table}: {info['description']} Grain: {info['grain']}")
        for column, details in info["columns"].items():
            if column in blocked:
                continue
            values = details.get("values")
            suffix = f" Values: {', '.join(map(str, values))}." if values else ""
            lines.append(f"- {column}: {details['description']}{suffix}")
    lines.append("\nJoins:")
    lines += [f"- {join}" for join in catalog["joins"]]
    lines.append("\nBusiness terms:")
    for term, details in catalog["glossary"].items():
        sql = f" SQL: {details['sql']}" if "sql" in details else ""
        lines.append(f"- {term}: {details['meaning']}{sql}")
    return "\n".join(lines).strip()
