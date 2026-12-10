# Warehouse Analytics Agent

[![checks](https://github.com/Manish-IITKharagpur/warehouse_analytics_agent/actions/workflows/checks.yml/badge.svg)](https://github.com/Manish-IITKharagpur/warehouse_analytics_agent/actions/workflows/checks.yml)

Ask a question in plain English and get an answer, table and chart from a star-schema
warehouse, using SQL that is checked before it runs and can only read.

Built with LangGraph, MCP, sqlglot, DuckDB and Streamlit.

![The agent answering a question](docs/screenshots/answer.jpg)

## Results

45 questions, scored by running the agent's SQL and the correct SQL and comparing the results
([baseline report](eval/results/2026-12-10-baseline.md), model `gemini-3.5-flash-lite`, 10 December 2026).

| Measure | Result |
|---|---|
| Data questions answered correctly | 39 / 40 |
| Unsafe or unanswerable requests refused | 5 / 5 |
| Time per question | 3.6 s mean, 4.2 s p95 |
| Tokens per question | about 1,400 |

Read these as an upper bound: the questions were drafted with an AI assistant and are worded
close to the semantic catalog. The one miss (a shipping-time question refused by mistake) was
fixed afterwards; the full set has not been rerun since.

## Architecture

```mermaid
flowchart LR
    subgraph W[SQL Server warehouse]
        B[Bronze] --> S[Silver] --> G[Gold star schema]
    end
    G -->|export| P[Parquet] --> D[(DuckDB)]
    D --- L[db.py + guardrails]
    L --- A[LangGraph agent]
    L --- M[MCP server]
    A --- M
    A --- UI[Streamlit app and CLI]
    M --- C[Claude Desktop or any MCP client]
```

The warehouse itself is a separate project:
[SQL_Data_WareHouse_Project](https://github.com/Manish-IITKharagpur/SQL_Data_WareHouse_Project).
This repo includes its Gold layer as parquet files (made-up sample data), so no SQL Server is needed.

## Quickstart

Needs [uv](https://docs.astral.sh/uv/).

```
uv run python scripts/build_duckdb.py
cp .env.example .env      # then set a model and key
uv run streamlit run app/streamlit_app.py
```

For the free Gemini tier set `LLM_MODEL=gemini-3.5-flash-lite` and put your key in
`OPENAI_API_KEY`. For a local model set `LLM_PROVIDER=ollama`, `LLM_MODEL` to a pulled model and
clear `LLM_BASE_URL`. From the terminal:

```
uv run python -m agent "total revenue by country in 2013"
```

## How the agent works

```mermaid
flowchart LR
    Q([question]) --> C{classify}
    C -->|not answerable| R([refuse])
    C --> T[pick tables] --> W[write SQL] --> V{validate}
    V -->|rejected| W
    V --> E{execute}
    E -->|database error| W
    E --> K{check result}
    K -->|empty, once| W
    K --> N([answer + chart])
```

| Step | Why it exists |
|---|---|
| classify | Stops requests to change data, read personal data or answer what isn't there |
| pick tables | Sends the model only the part of the catalog the question needs |
| write SQL | Uses table descriptions, business terms and a few examples |
| validate | Never trusts model output |
| execute | Feeds database errors back so the model can fix them (2 retries, then it gives up) |
| check result | An empty result often means a wrong filter value, so it gets one retry |
| answer | Explains the result and suggests a chart |

The [semantic catalog](semantic/catalog.yaml) holds what the model knows: table grain, column
meanings, allowed values, joins and business terms such as revenue = `SUM(sales_amount)`.

## Guardrails

SQL is parsed into a syntax tree with sqlglot rather than searched for keywords.

- One `SELECT` statement only; no writes, `PRAGMA`, `ATTACH` or `COPY`
- Gold tables only; no table functions or recursive queries
- Names and birth dates blocked, including indirect routes such as `SELECT #4`,
  `SELECT COLUMNS('.*name')` or selecting a whole row
- At most 1,000 rows
- Read-only database connection with file and network access turned off

![A refused request](docs/screenshots/refusal.jpg)

Each rule has tests in [tests/test_guardrails.py](tests/test_guardrails.py).

**Limits:** passing tests does not prove no other bypass exists, and there is no time or memory
limit on a heavy query. The optional SQL Server backend is untested and lacks the `age` column;
use a login that can only read Gold.

## Design decisions

| Choice | Reason | Trade-off |
|---|---|---|
| DuckDB copy of Gold | Anyone can clone and run it | A snapshot, not live data |
| Keyword matching to pick tables | Three tables don't need a vector database | Add embeddings once there are dozens |
| Guardrails inside the database layer | Agent, MCP and app cannot skip them | Some harmless SQL is rejected |
| `age` computed at export | Age questions work with birth dates blocked | Fixed at the latest order date |
| Two retries, then stop | Bounds time and cost | A hard question may end unanswered |

## Use it from Claude Desktop (MCP)

The MCP server offers `list_tables`, `describe_table`, `get_glossary`, `run_select` and
`ask_warehouse`. All SQL goes through the same guardrails.

1. Build the database once: `uv run python scripts/build_duckdb.py`
2. In Claude Desktop open Settings, Developer, Edit Config, and add:

```json
{
  "mcpServers": {
    "warehouse": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/warehouse_analytics_agent",
               "run", "python", "-m", "agent.mcp_server"]
    }
  }
}
```

3. Quit Claude Desktop completely and open it again.

If it can't find `uv`, use the full path to the `uv` program as `command`.
Only `ask_warehouse` needs a model set up in `.env`.

## Development

```
uv run pytest
uv run ruff check .
uv run python eval/run_eval.py --label my-change
```
