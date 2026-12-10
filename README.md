# warehouse-analytics-agent

Ask questions in plain English and get answers from a Gold-layer star schema through
validated, read-only SQL. Work in progress.

Data pipeline: `SQL_Data_WareHouse_Project`.

## Setup

```
uv sync
uv run pytest
uv run ruff check .
```

## Run the app

```
uv run python scripts/build_duckdb.py
uv run streamlit run app/streamlit_app.py
```

Copy `.env.example` to `.env` and set a model first. The app listens on this computer only.

## Use it from Claude Desktop (MCP)

The MCP server gives any MCP client these tools: `list_tables`, `describe_table`, `get_glossary`,
`run_select` and `ask_warehouse`. All SQL goes through the same guardrails.

1. Build the database once: `uv run python scripts/build_duckdb.py`
2. In Claude Desktop open Settings, Developer, Edit Config, and add:

```json
{
  "mcpServers": {
    "warehouse": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/warehouse-analytics-agent",
               "run", "python", "-m", "agent.mcp_server"]
    }
  }
}
```

3. Quit Claude Desktop completely and open it again.

If it can't find `uv`, use the full path to the `uv` program as `command`.
Only `ask_warehouse` needs a model set up in `.env`; the other tools work without one.

