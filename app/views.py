"""Data preparation for the Streamlit screen, kept apart so it can be tested."""

import json
from decimal import Decimal
from pathlib import Path

import pandas as pd

MAX_SCALE_GAP = 10  # series further apart than this are unreadable on one axis


def chart_data(frame: pd.DataFrame, chart: str) -> pd.DataFrame | None:
    """Turn a result into a chart table indexed by its labels, or None if not chartable."""
    if chart == "none" or len(frame) < 2 or len(frame.columns) < 2:
        return None
    data = frame.copy()
    for column in data.columns:  # DuckDB DECIMAL values arrive as objects, not numbers
        if data[column].map(lambda value: isinstance(value, Decimal)).any():
            data[column] = data[column].astype(float)
    names = [str(c).lower() for c in data.columns]
    year = next((c for c, n in zip(data.columns, names, strict=True) if "year" in n), None)
    month = next((c for c, n in zip(data.columns, names, strict=True) if n.endswith("month")), None)
    if year is not None and month is not None:
        label = "month"
        data[label] = [
            f"{int(y)}-{int(m):02d}" for y, m in zip(data[year], data[month], strict=True)
        ]
        data = data.drop(columns=[c for c in (year, month) if c != label])
    else:
        text = [c for c in data.columns if not pd.api.types.is_numeric_dtype(data[c])]
        label = text[0] if text else data.columns[0]

    numbers = [c for c in data.columns if c != label and pd.api.types.is_numeric_dtype(data[c])]
    if not numbers:
        return None
    peaks = [abs(data[c]).max() for c in numbers]
    if min(peaks) <= 0 or max(peaks) / min(peaks) > MAX_SCALE_GAP:
        numbers = numbers[:1]
    data[label] = data[label].astype(str)
    return data.set_index(label)[numbers]


def load_runs(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    lines = path.read_text(encoding="utf-8").splitlines()
    return pd.DataFrame([json.loads(line) for line in lines if line.strip()])


def run_summary(runs: pd.DataFrame) -> dict:
    """Refusals are intended behaviour, so success is measured on the other runs."""
    attempted = runs[runs["status"] != "refused"]
    costs = runs["cost_usd"]
    return {
        "total": len(runs),
        "refused": int((runs["status"] == "refused").sum()),
        "success_rate": (attempted["status"] == "answered").mean() if len(attempted) else None,
        "avg_latency_s": runs["latency_s"].mean(),
        # shown only when every run has a price, so a few free runs cannot stand for all
        "avg_cost_usd": costs.mean() if costs.notna().all() else None,
    }


def latest_report(results_dir: Path) -> Path | None:
    reports = sorted(results_dir.glob("*.md"), key=lambda p: p.stat().st_mtime)
    return reports[-1] if reports else None
