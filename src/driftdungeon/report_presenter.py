"""Jinja filters for readable, data-safe report presentation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any


def format_value(value: Any) -> str:
    """Format arbitrary pipeline values without dropping structure or escaping."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def format_date(value: str) -> str:
    """Keep the original timestamp if a legacy report has an unexpected format."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%d %b %Y · %H:%M UTC")


def numeric_delta(actual: Any, expected: Any) -> str | None:
    """Show a compact delta only for real numbers, never booleans."""
    if (
        not isinstance(actual, (int, float))
        or isinstance(actual, bool)
        or not isinstance(expected, (int, float))
        or isinstance(expected, bool)
    ):
        return None
    difference = actual - expected
    return f"{difference:+g}"


def report_counts(report: Any) -> dict[str, int]:
    """Summarize evaluated assertions, excluding an unavailable corrupted run."""
    baseline = report.baseline.assertions
    corrupted = report.corrupted.assertions if report.corrupted else []
    return {
        "total": len(baseline),
        "baseline_passed": sum(item.passed for item in baseline),
        "corrupted_passed": sum(item.passed for item in corrupted),
        "failed": sum(not item.passed for item in corrupted),
    }


def assertion_rows(report: Any) -> list[dict[str, Any]]:
    """Align the same business assertion across clean and corrupted runs."""
    corrupted = report.corrupted.assertions if report.corrupted else []
    rows: list[dict[str, Any]] = []
    for index, clean in enumerate(report.baseline.assertions):
        changed = corrupted[index] if index < len(corrupted) else None
        outcome = "not-run" if changed is None else "passed" if changed.passed else "failed"
        rows.append({"clean": clean, "changed": changed, "outcome": outcome, "number": index + 1})
    return rows


def verdict(report: Any) -> dict[str, str]:
    """Concise, state-specific language for the report's primary visual anchor."""
    failed = report_counts(report)["failed"]
    return {
        "baseline": {
            "eyebrow": "Baseline check complete",
            "title": "A clean signal. Ready to drift.",
            "lede": (
                "The clean pipeline passed its business assertions. "
                "No corrupted comparison is available in this baseline report."
            ),
        },
        "survived": {
            "eyebrow": "All checks held",
            "title": "The pipeline held its ground.",
            "lede": (
                "The same business assertions passed before and after deterministic "
                "corruption. This experiment found no regression."
            ),
        },
        "vulnerable": {
            "eyebrow": f"{failed} assertion{'s' if failed != 1 else ''} changed course",
            "title": "Small drift. Real consequences.",
            "lede": (
                "The clean run passed, but corrupted data changed the outcome. "
                "Trace the failed assertions to the exact injected fault."
            ),
        },
        "error": {
            "eyebrow": "Experiment needs attention",
            "title": "The signal broke. Start here.",
            "lede": (
                "A pipeline or output error interrupted this experiment. Resolve "
                "the error before interpreting the injected fault as a business failure."
            ),
        },
    }[report.classification]
