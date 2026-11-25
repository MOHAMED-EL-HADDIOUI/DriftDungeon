import math

from driftdungeon.assertions import evaluate_assertions
from driftdungeon.models import AssertionSpec


def test_json_pointer_and_numeric_tolerance() -> None:
    results = evaluate_assertions(
        {"daily": {"2025-01-01": 100.04}, "rows": [{"id": 1}]},
        [
            AssertionSpec(pointer="/daily/2025-01-01", expected=100, tolerance=0.05),
            AssertionSpec(pointer="/rows/0/id", expected=1),
        ],
    )
    assert all(result.passed for result in results)
    assert results[0].actual == 100.04


def test_numeric_tolerance_failure_and_non_numeric_value() -> None:
    failed = evaluate_assertions(
        {"value": "100"},
        [AssertionSpec(pointer="/value", expected=100, tolerance=0.1)],
    )[0]
    assert not failed.passed
    assert "numeric" in failed.error
    outside = evaluate_assertions(
        {"value": 100.2},
        [AssertionSpec(pointer="/value", expected=100, tolerance=0.1)],
    )[0]
    assert not outside.passed


def test_comparison_contains_and_exists() -> None:
    specs = [
        AssertionSpec(pointer="/count", operator="gte", expected=2),
        AssertionSpec(pointer="/tags", operator="contains", expected="new"),
        AssertionSpec(pointer="/missing", operator="exists", expected=False),
        AssertionSpec(pointer="/status", operator="ne", expected="bad"),
    ]
    results = evaluate_assertions({"count": 2, "tags": ["new"], "status": "ok"}, specs)
    assert [result.passed for result in results] == [True, True, True, True]


def test_missing_pointer_is_a_failed_assertion_not_a_crash() -> None:
    result = evaluate_assertions({}, [AssertionSpec(pointer="/x", expected=1)])[0]
    assert not result.passed
    assert result.error is not None
    assert "does not exist" in result.error


def test_boolean_does_not_equal_number() -> None:
    result = evaluate_assertions({"flag": True}, [AssertionSpec(pointer="/flag", expected=1)])[0]
    assert not result.passed


def test_nan_never_passes_equality() -> None:
    result = evaluate_assertions(
        {"value": math.nan}, [AssertionSpec(pointer="/value", expected=math.nan)]
    )[0]
    assert not result.passed
