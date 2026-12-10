import asyncio
import json

import duckdb
import pytest
from langchain_core.messages import AIMessage
from mcp import Client

from agent.db import DuckDBBackend
from agent.mcp_server import build_server


class FakeLLM:
    def __init__(self) -> None:
        self.replies = [
            "ANSWERABLE",
            "SELECT SUM(f.sales_amount) AS revenue FROM gold.fact_sales f",
            "Revenue is 100.\nCHART: none",
        ]

    def invoke(self, messages: list) -> AIMessage:
        return AIMessage(content=self.replies.pop(0))


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_MODEL", "fake")
    path = tmp_path / "test.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE SCHEMA gold")
        con.execute("CREATE TABLE gold.fact_sales AS SELECT 100 AS sales_amount")
    return build_server(lambda: DuckDBBackend(path), FakeLLM, tmp_path / "runs.jsonl")


def call(server, tool: str, **arguments):
    """Call a tool the way a client would; return (is_error, text)."""

    async def go():
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
            return result.is_error, result.content[0].text

    return asyncio.run(go())


def test_offers_five_tools(server):
    async def go():
        async with Client(server) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    expected = {"list_tables", "describe_table", "get_glossary", "run_select", "ask_warehouse"}
    assert asyncio.run(go()) == expected


def test_list_tables(server):
    error, text = call(server, "list_tables")
    assert not error and "gold.fact_sales" in json.loads(text)


def test_describe_table_hides_personal_columns(server):
    error, text = call(server, "describe_table", name="gold.dim_customers")
    assert not error and "- age:" in text
    assert "- first_name:" not in text


def test_describe_unknown_table(server):
    error, text = call(server, "describe_table", name="silver.secret")
    assert error and "gold.fact_sales" in text


def test_get_glossary(server):
    error, text = call(server, "get_glossary")
    assert not error and "SUM(f.sales_amount)" in json.loads(text)["revenue"]["sql"]


def test_run_select(server):
    error, text = call(server, "run_select", sql="SELECT sales_amount FROM gold.fact_sales")
    assert not error
    assert json.loads(text) == {"columns": ["sales_amount"], "rows": [[100]]}


def test_run_select_cannot_get_past_the_guardrails(server):
    error, text = call(server, "run_select", sql="DROP TABLE gold.fact_sales")
    assert error and "Only SELECT" in text


def test_ask_warehouse(server):
    error, text = call(server, "ask_warehouse", question="total revenue")
    reply = json.loads(text)
    assert not error and reply["status"] == "answered"
    assert reply["rows"] == [[100]]
