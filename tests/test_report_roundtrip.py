"""JSON report loading preserves models without Python-to-JSON coercion."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from driftdungeon.errors import ReportError
from driftdungeon.models import (
    AssertionResult,
    AssertionSpec,
    MutationStats,
    PipelineResult,
    PipelineSpec,
    RunReport,
)
from driftdungeon.report import load_report, write_reports
from driftdungeon.runner import run_pipeline

_GENERATED_AT = "2025-02-03T04:05:06.123456+00:00"
_NESTED_DATE = "2025-02-03T04:05:06.123456+00:00"


def _real_pipeline_result(tmp_path: Path) -> PipelineResult:
    input_path = tmp_path / "source.jsonl"
    input_path.write_text('{"id": 1}\n', encoding="utf-8")
    output_path = tmp_path / "pipeline-output.json"
    output_path.write_text(
        json.dumps(
            {
                "count": 1,
                "occurred_at": _NESTED_DATE,
                "nested": {"processed_dates": [_NESTED_DATE, None]},
            }
        ),
        encoding="utf-8",
    )
    assertions = [
        AssertionSpec(pointer="/count", expected=1),
        AssertionSpec(name="date retained", pointer="/occurred_at", expected=_NESTED_DATE),
    ]
    result = run_pipeline(
        PipelineSpec(
            command=f'"{sys.executable}" -c '
            '"import shutil, sys; shutil.copyfile(sys.argv[3], sys.argv[2])" '
            f'{{input}} {{output}} "{output_path}"'
        ),
        input_path,
        tmp_path / "baseline-output.json",
        assertions,
        cwd=tmp_path,
        seed=42,
    )
    assert isinstance(result, PipelineResult)
    assert isinstance(result.output_path, Path)
    assert all(isinstance(item, AssertionResult) for item in result.assertions)
    assert result.status == "passed"
    return result


def _report(tmp_path: Path, *, corrupted: bool) -> RunReport:
    baseline = _real_pipeline_result(tmp_path)
    corrupted_result = None
    corrupted_path = None
    corrupted_sha256 = None
    manifest_path = None
    mutation_stats = None
    classification = "baseline"
    if corrupted:
        corrupted_path = tmp_path / "corrupted.jsonl"
        corrupted_path.write_text('{"id": 1}\n', encoding="utf-8")
        corrupted_sha256 = "f" * 64
        corrupted_output_path = tmp_path / "corrupted-output.json"
        corrupted_output_path.write_text(
            json.dumps({"count": 2, "occurred_at": _NESTED_DATE}), encoding="utf-8"
        )
        corrupted_output_sha256 = hashlib.sha256(corrupted_output_path.read_bytes()).hexdigest()
        mutation_stats = MutationStats(selected=1, applied=1, changed_records=1)
        corrupted_result = PipelineResult(
            status="failed",
            returncode=0,
            command="corrupted pipeline",
            duration_seconds=0.25,
            stdout="corrupted stdout",
            stderr="",
            output_path=corrupted_output_path,
            output_sha256=corrupted_output_sha256,
            final_output_sha256=corrupted_output_sha256,
            output={"count": 2, "occurred_at": _NESTED_DATE},
            assertions=[
                AssertionResult(
                    name="date retained",
                    pointer="/occurred_at",
                    operator="eq",
                    expected=_NESTED_DATE,
                    actual=_NESTED_DATE,
                    tolerance=None,
                    passed=True,
                    detail="assertion passed",
                ),
                AssertionResult(
                    name="count",
                    pointer="/count",
                    operator="eq",
                    expected=1,
                    actual=2,
                    tolerance=0.0,
                    passed=False,
                    detail="assertion failed",
                    error=None,
                ),
            ],
        )
        classification = "vulnerable"
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "scenario": "round trip",
                    "seed": 42,
                    "input_sha256": "a" * 64,
                    "output_sha256": corrupted_sha256,
                    "source_record_count": 1,
                    "output_record_count": 2,
                    "faults": [{"type": "duplicate", "options": {"copies": 1}}],
                    "events": [],
                    "stats": {
                        "selected": 1,
                        "applied": 1,
                        "skipped": 0,
                        "noop": 0,
                        "failed": 0,
                        "changed_records": 1,
                    },
                    "source_immutable": True,
                }
            ),
            encoding="utf-8",
        )
    return RunReport(
        tool_version="0.1.0",
        scenario="round trip",
        scenario_path=str(tmp_path / "scenario.yaml"),
        seed=42,
        generated_at=_GENERATED_AT,
        input_path=str(tmp_path / "source.jsonl"),
        input_sha256="a" * 64,
        corrupted_path=str(corrupted_path) if corrupted_path else None,
        corrupted_sha256=corrupted_sha256,
        manifest_path=str(manifest_path) if manifest_path else None,
        mutation_stats=mutation_stats,
        classification=classification,
        baseline=baseline,
        corrupted=corrupted_result,
        explanation="Verify the complete JSON report model round trip.",
    )


def _valid_json(tmp_path: Path) -> dict:
    return json.loads(_report(tmp_path, corrupted=True).model_dump_json())


@pytest.mark.parametrize(
    "with_corrupted", [False, True], ids=["corrupted-none", "nested-corrupted"]
)
def test_generated_json_report_round_trips_to_identical_strict_models(
    tmp_path: Path, with_corrupted: bool
) -> None:
    original = _report(tmp_path, corrupted=with_corrupted)

    _, json_path = write_reports(original, tmp_path / "published")
    document = json.loads(json_path.read_text(encoding="utf-8"))
    assert document["baseline"]["status"] == "passed"
    assert document["classification"] == ("vulnerable" if with_corrupted else "baseline")
    assert isinstance(document["baseline"]["output_path"], str)
    assert document["baseline"]["assertions"][1]["actual"] == _NESTED_DATE

    loaded = load_report(json_path)

    assert loaded == original
    assert loaded.model_dump() == original.model_dump()
    assert isinstance(loaded.baseline.output_path, Path)
    assert isinstance(loaded.generated_at, str)
    assert loaded.generated_at == _GENERATED_AT
    assert loaded.baseline.assertions[1].actual == _NESTED_DATE
    assert loaded.baseline.assertions[1].expected == _NESTED_DATE
    assert loaded.baseline.output["nested"]["processed_dates"] == [_NESTED_DATE, None]
    if with_corrupted:
        assert loaded.corrupted is not None
        assert isinstance(loaded.corrupted.output_path, Path)
        assert loaded.corrupted.assertions[0].actual == _NESTED_DATE
    else:
        assert loaded.corrupted is None
        assert loaded.corrupted_path is None
        assert loaded.corrupted_sha256 is None


@pytest.mark.parametrize(
    "contents",
    [
        "{not json",
        '"not an object"',
        "[]",
        "null",
        "123",
    ],
    ids=["malformed", "string-root", "array-root", "null-root", "number-root"],
)
def test_load_report_rejects_malformed_and_non_object_json(tmp_path: Path, contents: str) -> None:
    path = tmp_path / "report.json"
    path.write_text(contents, encoding="utf-8")
    with pytest.raises(ReportError, match="Invalid JSON report"):
        load_report(path)


def test_load_report_rejects_missing_required_fields(tmp_path: Path) -> None:
    document = _valid_json(tmp_path)
    del document["baseline"]
    del document["generated_at"]
    path = tmp_path / "report.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ReportError) as caught:
        load_report(path)
    message = str(caught.value)
    assert "baseline" in message
    assert "generated_at" in message


@pytest.mark.parametrize("version", [0, 2, "1"])
def test_load_report_rejects_incompatible_schema_version(tmp_path: Path, version) -> None:
    document = _valid_json(tmp_path)
    document["schema_version"] = version
    path = tmp_path / "report.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ReportError) as caught:
        load_report(path)
    assert "schema_version" in str(caught.value)


def test_load_report_rejects_unknown_fields_at_any_model_depth(tmp_path: Path) -> None:
    document = _valid_json(tmp_path)
    document["unexpected"] = "not allowed"
    document["baseline"]["assertions"][0]["unexpected"] = "not allowed"
    path = tmp_path / "report.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ReportError) as caught:
        load_report(path)
    assert "unexpected" in str(caught.value)


@pytest.mark.parametrize("output_path", [42, True, {}, ["output.json"]])
def test_load_report_rejects_invalid_path_values(tmp_path: Path, output_path) -> None:
    document = _valid_json(tmp_path)
    document["baseline"]["output_path"] = output_path
    path = tmp_path / "report.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ReportError) as caught:
        load_report(path)
    assert "output_path" in str(caught.value)


@pytest.mark.parametrize("value", [1.0, False, "1"])
def test_load_report_does_not_coerce_incorrect_scalar_types(tmp_path: Path, value) -> None:
    document = _valid_json(tmp_path)
    document["baseline"]["returncode"] = value
    path = tmp_path / "report.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ReportError) as caught:
        load_report(path)
    assert "returncode" in str(caught.value)


def test_load_report_rejects_oversized_json(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    path.write_text(" " * (64 * 1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(ReportError, match="exceeds the 67,108,864-byte limit"):
        load_report(path)
