"""Command line: uv run python -m agent "total revenue by country in 2013" """

import sys

from dotenv import load_dotenv

from agent.catalog import CATALOG_PATH
from agent.db import get_backend
from agent.graph import run_agent
from agent.llm import build_llm, model_settings


def show_step(name: str, update: dict) -> None:
    event = update["events"][0]
    print(f"[{name}] {event['seconds']}s")
    if "problem" in event:
        print(f"    problem: {event['problem']}")
    if name == "retrieve_schema":
        print(f"    tables: {', '.join(update['tables'])}")
    if name == "write_sql":
        print(f"    {update['sql']}")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit('Usage: uv run python -m agent "your question"')
    load_dotenv(CATALOG_PATH.parents[1] / ".env")
    sys.stdout.reconfigure(encoding="utf-8")
    provider, model = model_settings()
    try:
        state = run_agent(
            " ".join(sys.argv[1:]),
            build_llm(),
            get_backend(),
            provider=provider,
            model=model,
            on_step=show_step,
        )
    except Exception as error:
        hint = " Is Ollama running?" if provider == "ollama" else ""
        message = str(error).rstrip(".")
        raise SystemExit(f"The agent stopped: {message}.{hint}") from error

    if state["status"] == "answered":
        print("\n" + state["result"].head(20).to_string(index=False))
    print(f"\n{state['answer']}")


if __name__ == "__main__":
    main()
