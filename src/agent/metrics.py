"""Append one line per agent run to runs.jsonl."""

import json
from datetime import UTC, datetime
from pathlib import Path

RUNS_PATH = Path(__file__).resolve().parents[2] / "runs.jsonl"
# model name -> (USD per million input tokens, USD per million output tokens).
# Add paid models here with the provider's current prices.
PRICES: dict[str, tuple[float, float]] = {}


def cost_usd(provider: str, model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Local models are free; None means the price of this model is not in the table."""
    if provider == "ollama":
        return 0.0
    if model not in PRICES:
        return None
    input_price, output_price = PRICES[model]
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000


def log_run(record: dict, path: Path = RUNS_PATH) -> None:
    line = {"time": datetime.now(UTC).isoformat(timespec="seconds"), **record}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(line, default=str) + "\n")
