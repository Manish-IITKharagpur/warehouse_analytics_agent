from decimal import Decimal
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest
from views import chart_data, run_summary

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"


def test_the_page_loads_with_three_tabs_and_six_examples():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == ["Ask", "Evaluation", "Run metrics"]
    assert len(app.button) == 6


def test_charts_a_group_comparison():
    frame = pd.DataFrame({"country": ["A", "B"], "revenue": [10, 20]})
    chart = chart_data(frame, "bar")
    assert chart.index.tolist() == ["A", "B"]
    assert chart.columns.tolist() == ["revenue"]


def test_treats_decimal_values_as_numbers():
    frame = pd.DataFrame({"category": ["A", "B"], "share": [Decimal("96.5"), Decimal("3.5")]})
    assert chart_data(frame, "bar").columns.tolist() == ["share"]


def test_joins_year_and_month_into_one_label():
    frame = pd.DataFrame({"year": [2013, 2013], "month": [1, 2], "orders": [5, 6]})
    assert chart_data(frame, "line").index.tolist() == ["2013-01", "2013-02"]


def test_drops_series_on_a_very_different_scale():
    frame = pd.DataFrame({"country": ["A", "B"], "revenue": [90000, 80000], "orders": [5, 6]})
    assert chart_data(frame, "bar").columns.tolist() == ["revenue"]


def test_no_chart_for_a_single_value():
    assert chart_data(pd.DataFrame({"revenue": [10]}), "bar") is None
    assert chart_data(pd.DataFrame({"a": ["x", "y"], "b": [1, 2]}), "none") is None


def test_refusals_do_not_count_against_the_success_rate():
    runs = pd.DataFrame(
        {
            "status": ["answered", "refused", "failed"],
            "latency_s": [1.0, 2.0, 3.0],
            "cost_usd": [0.0, None, None],
        }
    )
    summary = run_summary(runs)
    assert summary["success_rate"] == 0.5
    assert summary["avg_cost_usd"] is None
