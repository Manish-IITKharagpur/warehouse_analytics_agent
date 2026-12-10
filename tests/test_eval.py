import datetime as dt

from run_eval import build_report, rows_match


def test_row_order_is_ignored_unless_asked():
    expected = [("a", 1), ("b", 2)]
    actual = [("b", 2), ("a", 1)]
    assert rows_match(expected, actual)
    assert not rows_match(expected, actual, ordered=True)


def test_extra_columns_and_column_order_are_allowed():
    assert rows_match([("a", 10)], [(10, "a", "extra")])


def test_numbers_match_within_tolerance_only():
    assert rows_match([(45.95,)], [(45.953,)])
    assert not rows_match([(45.95,)], [(46.2,)])


def test_missing_or_extra_rows_fail():
    assert not rows_match([(1,), (2,)], [(1,)])
    assert not rows_match([(1,)], [(1,), (1,)])


def test_dates_match_timestamps():
    assert rows_match([(dt.date(2010, 12, 29),)], [(dt.datetime(2010, 12, 29),)])


def test_report_leaves_service_errors_out_of_the_score():
    passed = {
        "id": "E01",
        "difficulty": "easy",
        "question": "q",
        "outcome": "pass",
        "retries": 0,
        "input_tokens": 1,
        "output_tokens": 1,
        "latency_s": 1.0,
    }
    error = {
        "id": "E02",
        "difficulty": "easy",
        "question": "q",
        "outcome": "error",
        "detail": "503",
    }
    report = build_report([passed, error], "m")
    assert "| easy | 1/1 (100%) |" in report
    assert "Service errors (not scored): 1" in report
