"""Test the report presenter independently of HTML and pipeline execution."""

from driftdungeon.models import AssertionResult, PipelineResult, RunReport
from driftdungeon.report_presenter import (
    assertion_rows,
    format_date,
    numeric_delta,
    report_counts,
    verdict,
)


def result(assertions: list[AssertionResult]) -> PipelineResult:
    return PipelineResult(
        status="passed" if all(item.passed for item in assertions) else "failed",
        returncode=0,
        command="test",
        duration_seconds=0,
        assertions=assertions,
    )


def assertion(name: str, actual: float, expected: float, passed: bool) -> AssertionResult:
    return AssertionResult(
        name=name,
        pointer="/value",
        operator="eq",
        actual=actual,
        expected=expected,
        passed=passed,
        detail="test",
    )


def test_assertion_comparison_aligns_clean_and_corrupted_runs() -> None:
    report = RunReport(
        tool_version="0.1.0",
        scenario="demo",
        seed=1,
        generated_at="2025-01-01T00:00:00+00:00",
        input_path="input.jsonl",
        input_sha256="abc",
        classification="vulnerable",
        baseline=result([assertion("first", 10, 10, True), assertion("second", 7, 7, True)]),
        corrupted=result([assertion("first", 12, 10, False), assertion("second", 7, 7, True)]),
        explanation="test",
    )
    rows = assertion_rows(report)
    assert rows[0]["clean"].actual == 10
    assert rows[0]["changed"].actual == 12
    assert rows[0]["outcome"] == "failed"
    assert rows[1]["outcome"] == "passed"
    assert report_counts(report)["failed"] == 1
    assert "1 assertion" in verdict(report)["eyebrow"]


def test_missing_corrupted_run_is_explicitly_not_run() -> None:
    report = RunReport(
        tool_version="0.1.0",
        scenario="demo",
        seed=1,
        generated_at="2025-01-01T00:00:00+00:00",
        input_path="input.jsonl",
        input_sha256="abc",
        classification="error",
        baseline=result([assertion("first", 10, 10, True)]),
        explanation="test",
    )
    assert assertion_rows(report)[0]["outcome"] == "not-run"
    assert report_counts(report)["total"] == 1


def test_format_date_converts_aware_timestamps_to_utc() -> None:
    assert format_date("2025-01-01T12:00:00+05:00") == "01 Jan 2025 · 07:00 UTC"


def test_numeric_delta_does_not_coerce_booleans() -> None:
    assert numeric_delta(12, 10) == "+2"
    assert numeric_delta(True, 1) is None
    assert numeric_delta("12", 10) is None
