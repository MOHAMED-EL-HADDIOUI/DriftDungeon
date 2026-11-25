"""Evaluate business assertions against a pipeline's JSON result."""

import math
from typing import Any

from driftdungeon.errors import DataError
from driftdungeon.models import AssertionResult, AssertionSpec
from driftdungeon.pointers import MISSING, lookup_pointer


def _numbers(actual: Any, expected: Any) -> bool:
    return (
        isinstance(actual, (int, float))
        and not isinstance(actual, bool)
        and isinstance(expected, (int, float))
        and not isinstance(expected, bool)
    )


def _equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, bool) != isinstance(expected, bool):
        return False
    if isinstance(actual, float) and math.isnan(actual):
        return False
    if isinstance(expected, float) and math.isnan(expected):
        return False
    return actual == expected


def evaluate_assertion(output: Any, spec: AssertionSpec) -> AssertionResult:
    name = spec.name or f"{spec.pointer} {spec.operator}"
    actual = lookup_pointer(output, spec.pointer)
    missing = actual is MISSING
    if missing:
        actual = None
    passed = False
    error: str | None = None
    detail = ""
    if missing and spec.operator == "exists":
        passed = spec.expected is False
        detail = "value is absent"
    elif missing:
        error = f"JSON Pointer {spec.pointer!r} does not exist"
        detail = error
    elif spec.operator == "exists":
        passed = spec.expected is True
        detail = "value exists"
    else:
        try:
            if spec.tolerance is not None:
                if not _numbers(actual, spec.expected):
                    raise DataError("numeric tolerance requires numeric actual and expected values")
                close = math.isclose(actual, spec.expected, rel_tol=0.0, abs_tol=spec.tolerance)
                passed = close if spec.operator == "eq" else not close
                detail = f"absolute difference is {abs(actual - spec.expected):g}"
            elif spec.operator == "eq":
                passed = _equal(actual, spec.expected)
            elif spec.operator == "ne":
                passed = not _equal(actual, spec.expected)
            elif spec.operator in {"lt", "lte", "gt", "gte"}:
                if not _numbers(actual, spec.expected):
                    raise DataError(
                        "ordered comparisons require numeric actual and expected values"
                    )
                passed = {
                    "lt": actual < spec.expected,
                    "lte": actual <= spec.expected,
                    "gt": actual > spec.expected,
                    "gte": actual >= spec.expected,
                }[spec.operator]
            elif spec.operator == "contains":
                if not isinstance(actual, (list, dict, str)):
                    raise DataError("contains requires an array, object, or string actual value")
                passed = spec.expected in actual
            if not error:
                detail = detail or "assertion passed" if passed else detail or "assertion failed"
        except (DataError, TypeError, ValueError) as exc:
            error = str(exc)
            detail = error
    return AssertionResult(
        name=name,
        pointer=spec.pointer,
        operator=spec.operator,
        expected=spec.expected,
        actual=actual,
        tolerance=spec.tolerance,
        passed=passed,
        detail=detail,
        error=error,
    )


def evaluate_assertions(output: Any, specs: list[AssertionSpec]) -> list[AssertionResult]:
    return [evaluate_assertion(output, spec) for spec in specs]
