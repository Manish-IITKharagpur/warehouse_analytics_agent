"""Score the agent on eval/questions.yaml and write a report.

Run: uv run python eval/run_eval.py [--limit N] [--delay SECONDS] [--label NAME]
"""

import argparse
import datetime as dt
import json
import time
from decimal import Decimal
from numbers import Number
from pathlib import Path
from statistics import mean

import pandas as pd
import yaml
from dotenv import load_dotenv

from agent.db import Backend, get_backend
from agent.graph import run_agent
from agent.llm import build_llm, model_settings

EVAL_DIR = Path(__file__).resolve().parent
TOLERANCE = 0.01
ATTEMPTS = 3
LEVELS = ("easy", "medium", "hard", "refuse")


def _same(expected: object, actual: object) -> bool:
    if pd.isna(expected) or pd.isna(actual):  # NULL only matches NULL
        return bool(pd.isna(expected) and pd.isna(actual))
    if isinstance(expected, Number | Decimal) and isinstance(actual, Number | Decimal):
        return abs(float(expected) - float(actual)) <= TOLERANCE
    if isinstance(expected, dt.date) or isinstance(actual, dt.date):
        return str(expected)[:10] == str(actual)[:10]
    return str(expected) == str(actual)


def _row_covers(actual: tuple, expected: tuple) -> bool:
    """Every expected value appears in the actual row; extra columns are allowed."""
    unused = list(actual)
    for value in expected:
        match = next((i for i, other in enumerate(unused) if _same(value, other)), None)
        if match is None:
            return False
        unused.pop(match)
    return True


def rows_match(expected: list[tuple], actual: list[tuple], ordered: bool = False) -> bool:
    if len(expected) != len(actual):
        return False
    if ordered:
        return all(_row_covers(a, e) for e, a in zip(expected, actual, strict=True))
    unused = list(actual)
    for row in expected:
        match = next((i for i, other in enumerate(unused) if _row_covers(other, row)), None)
        if match is None:
            return False
        unused.pop(match)
    return True


def _rows(frame) -> list[tuple]:
    return list(frame.itertuples(index=False, name=None))


def evaluate(item: dict, llm, backend: Backend, provider: str, model: str, delay: float) -> dict:
    record = {k: item[k] for k in ("id", "difficulty", "question")}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            state = run_agent(item["question"], llm, backend, provider=provider, model=model)
            break
        except Exception as error:  # noqa: BLE001 - any service failure is retried, then recorded
            if attempt == ATTEMPTS:  # the model service failed, not the agent's logic
                return record | {"outcome": "error", "detail": str(error)[:200]}
            time.sleep(max(delay, 20) * attempt)

    if item.get("expect_refusal"):
        passed = state["status"] != "answered"
    else:
        expected = _rows(backend.run_query(item["gold_sql"]))
        passed = state["status"] == "answered" and rows_match(
            expected, _rows(state["result"]), item.get("ordered", False)
        )
    writes = sum(event["node"] == "write_sql" for event in state["events"])
    return record | {
        "outcome": "pass" if passed else "fail",
        "status": state["status"],
        "sql": state.get("sql", ""),
        "gold_sql": item.get("gold_sql", ""),
        "answer": state.get("answer", ""),
        "retries": max(writes - 1, 0),
        "input_tokens": state["input_tokens"],
        "output_tokens": state["output_tokens"],
        "latency_s": round(sum(event["seconds"] for event in state["events"]), 2),
    }


def _score(results: list[dict]) -> str:
    if not results:
        return "-"
    passed = sum(r["outcome"] == "pass" for r in results)
    return f"{passed}/{len(results)} ({100 * passed / len(results):.0f}%)"


def build_report(results: list[dict], model: str) -> str:
    ran = [r for r in results if r["outcome"] != "error"]
    errors = len(results) - len(ran)
    lines = [
        f"# Evaluation report: {dt.date.today()}",
        "",
        f"Model: `{model}`. Questions run: {len(ran)}. Service errors (not scored): {errors}.",
        "",
        "| Group | Score |",
        "|---|---|",
        f"| Data questions | {_score([r for r in ran if r['difficulty'] != 'refuse'])} |",
    ]
    lines += [f"| {lvl} | {_score([r for r in ran if r['difficulty'] == lvl])} |" for lvl in LEVELS]
    if ran:
        latencies = sorted(r["latency_s"] for r in ran)
        p95 = latencies[max(round(0.95 * len(latencies)) - 1, 0)]
        tokens = mean(r["input_tokens"] + r["output_tokens"] for r in ran)
        lines += [
            "",
            (
                f"Latency: mean {mean(latencies):.1f}s, p95 {p95:.1f}s. "
                f"Tokens per question: {tokens:.0f}. Retries: {sum(r['retries'] for r in ran)}."
            ),
        ]
    failures = [r for r in results if r["outcome"] != "pass"]
    lines += ["", f"## Not passed ({len(failures)})"]
    for r in failures:
        lines += ["", f"### {r['id']} ({r['difficulty']}): {r['question']}"]
        if r["outcome"] == "error":
            lines.append(f"Service error: {r['detail']}")
            continue
        lines += [
            f"Status: {r['status']}. Answer: {r['answer']}",
            "",
            "Agent SQL:",
            "```sql",
            r["sql"],
            "```",
            "Correct SQL:",
            "```sql",
            r["gold_sql"] or "(should refuse)",
            "```",
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--delay", type=float, default=12, help="pause between questions")
    parser.add_argument("--label", default="run", help="name used in the report file")
    args = parser.parse_args()

    load_dotenv(EVAL_DIR.parent / ".env")
    questions = yaml.safe_load((EVAL_DIR / "questions.yaml").read_text(encoding="utf-8"))
    provider, model = model_settings()
    llm, backend = build_llm(), get_backend()

    results = []
    for item in questions[: args.limit]:
        result = evaluate(item, llm, backend, provider, model, args.delay)
        results.append(result)
        print(f"{result['id']} {result['outcome']}", flush=True)
        time.sleep(args.delay)

    out_dir = EVAL_DIR / "results"
    out_dir.mkdir(exist_ok=True)
    stem = f"{dt.date.today()}-{args.label}"
    (out_dir / f"{stem}.json").write_text(
        json.dumps(results, indent=2, default=str), encoding="utf-8"
    )
    report = build_report(results, model)
    (out_dir / f"{stem}.md").write_text(report, encoding="utf-8")
    print(report.split("## Not passed")[0])


if __name__ == "__main__":
    main()
