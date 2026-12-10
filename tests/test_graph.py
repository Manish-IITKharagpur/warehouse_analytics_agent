import json

import duckdb
import pytest
from langchain_core.messages import AIMessage

from agent.catalog import build_context, load_catalog, select_tables
from agent.db import DuckDBBackend
from agent.graph import extract_sql, run_agent, split_chart
from agent.metrics import cost_usd

GOOD = "SELECT SUM(f.sales_amount) AS revenue FROM gold.fact_sales f"
UNSAFE = "DROP TABLE gold.fact_sales"
BROKEN = "SELECT f.no_such_column FROM gold.fact_sales f"
EMPTY = "SELECT f.sales_amount FROM gold.fact_sales f WHERE f.sales_amount > 999"


class FakeLLM:
    """Returns scripted replies in order, so routing can be tested without a model."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def invoke(self, messages: list) -> AIMessage:
        self.prompts.append(messages[-1][1])
        usage = {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12}
        return AIMessage(content=self.replies.pop(0), usage_metadata=usage)


@pytest.fixture
def backend(tmp_path):
    path = tmp_path / "test.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA gold")
        con.execute("CREATE TABLE gold.fact_sales AS SELECT 100 AS sales_amount")
    return DuckDBBackend(path)


@pytest.fixture
def run(backend, tmp_path):
    def _run(llm: FakeLLM):
        return run_agent(
            "total revenue",
            llm,
            backend,
            provider="ollama",
            model="fake",
            log_path=tmp_path / "runs.jsonl",
        )

    return _run


def steps(state) -> list[str]:
    return [event["node"] for event in state["events"]]


def test_answers_a_question(run):
    state = run(FakeLLM("ANSWERABLE", GOOD, "Revenue is 100.\nCHART: none"))
    assert state["status"] == "answered"
    assert state["answer"] == "Revenue is 100."
    assert state["result"]["revenue"].tolist() == [100]
    assert steps(state) == [
        "classify",
        "retrieve_schema",
        "write_sql",
        "validate",
        "execute",
        "check_result",
        "answer",
    ]


def test_refuses_before_writing_any_sql(run):
    llm = FakeLLM("REFUSE: that would delete data")
    state = run(llm)
    assert state["status"] == "refused"
    assert "delete data" in state["answer"]
    assert steps(state) == ["classify"]


def test_rewrites_sql_the_guardrails_reject(run):
    llm = FakeLLM("ANSWERABLE", UNSAFE, GOOD, "100\nCHART: none")
    state = run(llm)
    assert state["status"] == "answered"
    assert "Only SELECT" in llm.prompts[2]  # the reason is sent back to the model


def test_gives_up_after_two_rejected_rewrites(run):
    state = run(FakeLLM("ANSWERABLE", UNSAFE, UNSAFE, UNSAFE))
    assert state["status"] == "failed"
    assert steps(state).count("write_sql") == 3
    assert "execute" not in steps(state)


def test_rewrites_sql_that_fails_in_the_database(run):
    llm = FakeLLM("ANSWERABLE", BROKEN, GOOD, "100\nCHART: none")
    state = run(llm)
    assert state["status"] == "answered"
    assert "no_such_column" in llm.prompts[2]


def test_gives_up_after_two_database_failures(run):
    state = run(FakeLLM("ANSWERABLE", BROKEN, BROKEN, BROKEN))
    assert state["status"] == "failed"
    assert steps(state).count("execute") == 3


def test_retries_an_empty_result_only_once(run):
    state = run(FakeLLM("ANSWERABLE", EMPTY, EMPTY, "No data found.\nCHART: none"))
    assert state["status"] == "answered"
    assert steps(state).count("write_sql") == 2


def test_logs_each_run(run, tmp_path):
    run(FakeLLM("ANSWERABLE", GOOD, "100\nCHART: none"))
    record = json.loads((tmp_path / "runs.jsonl").read_text(encoding="utf-8"))
    assert record["status"] == "answered"
    assert (record["input_tokens"], record["output_tokens"]) == (30, 6)
    assert record["cost_usd"] == 0.0
    assert "LIMIT 1000" in record["sql"]


def test_logs_a_run_that_crashes(run, tmp_path):
    with pytest.raises(IndexError):
        run(FakeLLM())  # no replies: the model call fails
    record = json.loads((tmp_path / "runs.jsonl").read_text(encoding="utf-8"))
    assert record["status"] == "error"


def test_reads_sql_from_a_chatty_reply():
    reply = "<think>hmm</think>Here you go:\n```sql\nSELECT 1\n```"
    assert extract_sql(reply) == "SELECT 1"


def test_separates_the_chart_suggestion():
    assert split_chart("Sales rose.\nCHART: line") == ("Sales rose.", "line")
    assert split_chart("Just text") == ("Just text", "none")


def test_unknown_model_price_is_not_guessed():
    assert cost_usd("openai", "some-model", 10, 10) is None


@pytest.mark.parametrize(
    ("question", "tables"),
    [
        ("total revenue by country", {"gold.fact_sales", "gold.dim_customers"}),
        ("how many customers are from Germany", {"gold.dim_customers"}),
        ("top subcategories by sales", {"gold.fact_sales", "gold.dim_products"}),
    ],
)
def test_picks_the_tables_a_question_needs(question, tables):
    assert tables <= set(select_tables(question, load_catalog()))


def test_model_never_sees_blocked_columns():
    context = build_context(list(load_catalog()["tables"]), load_catalog())
    for blocked in load_catalog()["blocked_columns"]:
        assert f"- {blocked}:" not in context
