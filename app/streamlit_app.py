"""Local screen for the agent. Run: uv run streamlit run app/streamlit_app.py"""

from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from views import chart_data, latest_report, load_runs, run_summary

from agent.db import get_backend
from agent.graph import run_agent
from agent.llm import build_llm, model_settings
from agent.metrics import RUNS_PATH

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = (
    "Total revenue by country in 2013",
    "Top 5 subcategories by revenue",
    "How many orders did we get each month of 2013?",
    "Average customer age by country",
    "What percentage of revenue does each category contribute?",
    "Give me the names of our top 10 customers",
)
STEP_NAMES = {
    "classify": "Checked the question",
    "retrieve_schema": "Picked the tables",
    "write_sql": "Wrote SQL",
    "validate": "Checked the SQL is safe",
    "execute": "Ran the query",
    "check_result": "Checked the result",
    "answer": "Wrote the answer",
    "give_up": "Gave up",
}

load_dotenv(ROOT / ".env")
st.set_page_config(page_title="Warehouse Analytics Agent", layout="wide")


def ask(question: str) -> None:
    """Run the agent, showing each step as it finishes, and keep the result."""
    status = st.status("Working...", expanded=True)

    def show(name: str, update: dict) -> None:
        event = update["events"][0]
        status.write(f"{STEP_NAMES.get(name, name)} ({event['seconds']}s)")
        if "problem" in event:
            status.write(f"Problem, trying again: {event['problem']}")

    try:
        provider, model = model_settings()
        state = run_agent(
            question, build_llm(), get_backend(), provider=provider, model=model, on_step=show
        )
    except Exception as error:  # noqa: BLE001 - show any setup or service problem on screen
        status.update(label="Stopped", state="error")
        st.error(f"The agent could not run: {error}")
        st.session_state.pop("last", None)
        return
    status.update(label="Done", state="complete", expanded=False)
    st.session_state["last"] = state


def show_result(state: dict) -> None:
    st.subheader(state["question"])
    message = state["answer"].replace("$", "\\$")
    if state["status"] != "answered":
        st.warning(message)
        return
    st.success(message)
    chart = chart_data(state["result"], state.get("chart", "none"))
    if chart is not None:
        if state["chart"] == "line":
            st.line_chart(chart)
        else:
            st.bar_chart(chart, sort=False, stack=False)
    st.dataframe(state["result"], hide_index=True)
    with st.expander("SQL used"):
        st.code(state["sql"], language="sql")


def ask_tab() -> None:
    chosen = None
    columns = st.columns(3)
    for index, example in enumerate(EXAMPLES):
        if columns[index % 3].button(example, width="stretch"):
            chosen = example
    typed = st.chat_input("Ask about sales, customers or products")
    question = typed or chosen
    if question:
        ask(question)
    if "last" in st.session_state:
        show_result(st.session_state["last"])


def evaluation_tab() -> None:
    report = latest_report(ROOT / "eval" / "results")
    if report is None:
        st.info("No report yet. Run: uv run python eval/run_eval.py")
        return
    st.caption(report.name)
    st.markdown(report.read_text(encoding="utf-8"))


def metrics_tab() -> None:
    runs = load_runs(RUNS_PATH)
    if runs.empty:
        st.info("No runs yet.")
        return
    summary = run_summary(runs)
    boxes = st.columns(5)
    boxes[0].metric("Runs", summary["total"])
    rate = summary["success_rate"]
    boxes[1].metric("Success rate", "-" if rate is None else f"{rate:.0%}")
    boxes[2].metric("Refused", summary["refused"])
    boxes[3].metric("Average time", f"{summary['avg_latency_s']:.1f}s")
    cost = summary["avg_cost_usd"]
    boxes[4].metric("Average cost", "not priced" if cost is None else f"${cost:.4f}")
    recent = runs.iloc[::-1].head(50)
    st.dataframe(
        recent[["time", "question", "status", "latency_s", "model", "sql"]], hide_index=True
    )


st.title("Warehouse Analytics Agent")
st.caption("Plain-English questions, answered with checked, read-only SQL.")
tab_ask, tab_eval, tab_runs = st.tabs(["Ask", "Evaluation", "Run metrics"])
with tab_ask:
    ask_tab()
with tab_eval:
    evaluation_tab()
with tab_runs:
    metrics_tab()
