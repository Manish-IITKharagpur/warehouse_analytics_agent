# Project: Agentic Analytics Assistant
Natural-language questions → validated, read-only SQL over a Gold-layer star schema
(gold.dim_customers, gold.dim_products, gold.fact_sales) → answer + table + chart.

## Rules
- Never run SQL that is not a single SELECT statement. All SQL goes through guardrails.validate().
- Every DB call goes through db.py; never open connections elsewhere.
  (Exception: the one-off data-build scripts in scripts/.)
- Default backend is DuckDB; SQL Server is optional and must not be required for tests.
- LLM provider/model come from env vars only. No hard-coded keys or model names in logic.
- Every agent run logs tokens, cost, latency, status and the final SQL via metrics.py.
- Write pytest tests for every guardrail rule and every graph routing branch.
- Keep functions small and typed. Use ruff. No notebooks in src/.
- Ask before adding a new dependency.
