"""MCP server: lets any MCP client use the warehouse, with the same guardrails as the agent.

Run: uv run python -m agent.mcp_server
"""

import json
from collections.abc import Callable

import pandas as pd
from dotenv import load_dotenv
from langchain_core.language_models import BaseChatModel
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from agent import metrics
from agent.catalog import CATALOG_PATH, build_context, load_catalog
from agent.db import Backend, get_backend
from agent.graph import run_agent
from agent.llm import build_llm, model_settings

INSTRUCTIONS = (
    "Read-only access to a bicycle shop's sales warehouse. Call get_glossary and describe_table "
    "before writing SQL for run_select. Personal data (names, birth dates) is not available."
)


def _table_data(frame: pd.DataFrame) -> dict:
    data = json.loads(frame.to_json(orient="split", index=False, date_format="iso"))
    return {"columns": data["columns"], "rows": data["data"]}


def build_server(
    backend_factory: Callable[[], Backend] = get_backend,
    llm_factory: Callable[[], BaseChatModel] = build_llm,
    log_path=metrics.RUNS_PATH,
) -> MCPServer:
    server = MCPServer("warehouse", instructions=INSTRUCTIONS)
    catalog = load_catalog()

    @server.tool()
    def list_tables() -> dict[str, str]:
        """List the tables that can be queried, with what each one holds."""
        return {name: info["description"] for name, info in catalog["tables"].items()}

    @server.tool()
    def describe_table(name: str) -> str:
        """Describe one table: grain, columns, allowed values, joins and business terms."""
        if name not in catalog["tables"]:
            raise ToolError(f"Unknown table. Choose one of: {', '.join(catalog['tables'])}")
        return build_context([name], catalog)

    @server.tool()
    def get_glossary() -> dict[str, dict[str, str]]:
        """Business terms and the SQL that calculates them."""
        return catalog["glossary"]

    @server.tool()
    def run_select(sql: str) -> dict:
        """Run one read-only SELECT on the gold tables. Returns at most 1000 rows."""
        try:
            return _table_data(backend_factory().run_query(sql))
        except Exception as error:  # tell the client why, so it can fix the SQL
            raise ToolError(str(error)) from error

    @server.tool()
    def ask_warehouse(question: str) -> dict:
        """Answer a question in plain English using the warehouse agent and its own model."""
        try:
            provider, model = model_settings()
            state = run_agent(
                question,
                llm_factory(),
                backend_factory(),
                provider=provider,
                model=model,
                log_path=log_path,
            )
        except Exception as error:  # report a missing key or model
            raise ToolError(f"The agent could not run: {error}") from error
        reply = {
            "status": state["status"],
            "answer": state["answer"],
            "sql": state.get("sql", ""),
        }
        if state["status"] == "answered":
            reply |= _table_data(state["result"])
        return reply

    return server


def main() -> None:
    load_dotenv(CATALOG_PATH.parents[1] / ".env")
    build_server().run()


if __name__ == "__main__":
    main()
