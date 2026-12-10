"""The agent: classify -> schema -> write SQL -> validate -> execute -> check -> answer."""

import operator
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, TypedDict

import pandas as pd
from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from agent import metrics, prompts
from agent.catalog import build_context, load_catalog, select_tables
from agent.db import Backend
from agent.guardrails import validate

MAX_RETRIES = 2
PREVIEW_ROWS = 20


class State(TypedDict, total=False):
    question: str
    tables: list[str]
    sql: str
    error: str  # why the last query needs rewriting; empty when fine
    validation_failures: int
    execution_failures: int
    result_retried: bool
    result: pd.DataFrame
    answer: str
    chart: str
    status: str  # answered | refused | failed
    input_tokens: Annotated[int, operator.add]
    output_tokens: Annotated[int, operator.add]
    events: Annotated[list[dict], operator.add]


def _clean(text: str) -> str:
    """Drop the reasoning block some local models print before the reply."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def extract_sql(text: str) -> str:
    text = _clean(text)
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    return (fenced.group(1) if fenced else text).strip()


def split_chart(text: str) -> tuple[str, str]:
    text = _clean(text)
    match = re.search(r"CHART:\s*(bar|line|none)", text, flags=re.IGNORECASE)
    chart = match.group(1).lower() if match else "none"
    return re.sub(r"\n?\**CHART:.*", "", text, flags=re.IGNORECASE).strip(), chart


def _is_empty(result: pd.DataFrame) -> bool:
    return result.empty or bool(result.isna().all().all())


def build_graph(llm: BaseChatModel, backend: Backend):
    catalog = load_catalog()

    def ask(system: str, user: str) -> tuple[str, dict]:
        reply = llm.invoke([("system", system), ("human", user)])
        usage = reply.usage_metadata or {}
        tokens = {
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
        }
        return str(reply.content), tokens

    def classify(state: State) -> dict:
        text, tokens = ask(prompts.CLASSIFY, state["question"])
        verdict = _clean(text)
        if not verdict.upper().startswith("REFUSE"):
            return tokens
        reason = verdict.partition(":")[2].strip() or "it is outside what this data can answer."
        return {**tokens, "status": "refused", "answer": f"I can't answer that: {reason}"}

    def retrieve_schema(state: State) -> dict:
        return {"tables": select_tables(state["question"], catalog)}

    def write_sql(state: State) -> dict:
        system = prompts.WRITE_SQL.format(context=build_context(state["tables"], catalog))
        user = f"Question: {state['question']}"
        if state.get("error"):
            user += "\n\n" + prompts.RETRY.format(sql=state["sql"], error=state["error"])
        text, tokens = ask(system, user)
        return {**tokens, "sql": extract_sql(text), "error": ""}

    def validate_sql(state: State) -> dict:
        result = validate(state["sql"], dialect=backend.dialect)
        if result.ok:
            return {"sql": result.sql, "error": ""}
        failures = state.get("validation_failures", 0) + 1
        return {"error": result.reason, "validation_failures": failures}

    def execute(state: State) -> dict:
        try:
            return {"result": backend.run_query(state["sql"]), "error": ""}
        except Exception as error:  # noqa: BLE001 - any database error goes back to the model
            failures = state.get("execution_failures", 0) + 1
            return {"error": str(error), "execution_failures": failures}

    def check_result(state: State) -> dict:
        if _is_empty(state["result"]) and not state.get("result_retried"):
            hint = "The query returned no data. Check filter values and spelling."
            return {"error": hint, "result_retried": True}
        return {"error": ""}

    def answer(state: State) -> dict:
        preview = state["result"].head(PREVIEW_ROWS).to_string(index=False)
        user = (
            f"Question: {state['question']}\nSQL: {state['sql']}\n"
            f"Result ({len(state['result'])} rows, first {PREVIEW_ROWS} shown):\n{preview}"
        )
        text, tokens = ask(prompts.ANSWER, user)
        reply, chart = split_chart(text)
        return {**tokens, "answer": reply, "chart": chart, "status": "answered"}

    def give_up(state: State) -> dict:
        return {"status": "failed", "answer": f"I couldn't build a working query: {state['error']}"}

    def after(counter: str, success: str) -> Callable[[State], str]:
        def route(state: State) -> str:
            if not state.get("error"):
                return success
            return "write_sql" if state[counter] <= MAX_RETRIES else "give_up"

        return route

    def timed(name: str, node: Callable[[State], dict]) -> Callable[[State], dict]:
        def run(state: State) -> dict:
            start = time.perf_counter()
            update = node(state)
            event = {"node": name, "seconds": round(time.perf_counter() - start, 2)}
            if update.get("error"):
                event["problem"] = update["error"]
            return {**update, "events": [event]}

        return run

    graph = StateGraph(State)
    for name, node in {
        "classify": classify,
        "retrieve_schema": retrieve_schema,
        "write_sql": write_sql,
        "validate": validate_sql,
        "execute": execute,
        "check_result": check_result,
        "answer": answer,
        "give_up": give_up,
    }.items():
        graph.add_node(name, timed(name, node))

    graph.add_edge(START, "classify")
    graph.add_conditional_edges(
        "classify",
        lambda s: END if s.get("status") == "refused" else "retrieve_schema",
        ["retrieve_schema", END],
    )
    graph.add_edge("retrieve_schema", "write_sql")
    graph.add_edge("write_sql", "validate")
    graph.add_conditional_edges(
        "validate",
        after("validation_failures", "execute"),
        ["execute", "write_sql", "give_up"],
    )
    graph.add_conditional_edges(
        "execute",
        after("execution_failures", "check_result"),
        ["check_result", "write_sql", "give_up"],
    )
    graph.add_conditional_edges(
        "check_result",
        lambda s: "write_sql" if s.get("error") else "answer",
        ["write_sql", "answer"],
    )
    graph.add_edge("answer", END)
    graph.add_edge("give_up", END)
    return graph.compile()


def run_agent(
    question: str,
    llm: BaseChatModel,
    backend: Backend,
    *,
    provider: str,
    model: str,
    on_step: Callable[[str, dict], None] | None = None,
    log_path: Path = metrics.RUNS_PATH,
) -> State:
    """Run one question, report each step, and log the run even if it crashes."""
    state: dict = {"question": question, "events": [], "input_tokens": 0, "output_tokens": 0}
    start = time.perf_counter()
    try:
        stream = build_graph(llm, backend).stream(
            dict(state), {"recursion_limit": 50}, stream_mode="updates"
        )
        for chunk in stream:
            for name, update in chunk.items():
                for key, value in update.items():
                    if key in ("events", "input_tokens", "output_tokens"):
                        state[key] = state[key] + value
                    else:
                        state[key] = value
                if on_step:
                    on_step(name, update)
    finally:
        metrics.log_run(
            {
                "question": question,
                "status": state.get("status", "error"),
                "sql": state.get("sql", ""),
                "provider": provider,
                "model": model,
                "input_tokens": state["input_tokens"],
                "output_tokens": state["output_tokens"],
                "cost_usd": metrics.cost_usd(
                    provider, model, state["input_tokens"], state["output_tokens"]
                ),
                "latency_s": round(time.perf_counter() - start, 2),
                "steps": state["events"],
            },
            log_path,
        )
    return state
