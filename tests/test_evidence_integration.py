"""Executable report-to-runner evidence contracts that cannot be bypassed."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from driftdungeon.errors import ReportError
from driftdungeon.models import AssertionSpec, MutationStats, PipelineSpec, RunReport
from driftdungeon.report import write_reports
from driftdungeon.runner import run_pipeline


def _report(tmp_path: Path) -> RunReport:
    from tests.test_report_roundtrip import _report as make_report

    return make_report(tmp_path, corrupted=True)


def test_success_without_effective_mutation_is_not_publishable(tmp_path: Path) -> None:
    report = _report(tmp_path)
    assert report.manifest_path is not None
    manifest_path = Path(report.manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["stats"] = MutationStats().model_dump()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report.mutation_stats = MutationStats()
    report.classification = "survived"
    with pytest.raises(ReportError, match="inconclusive"):
        write_reports(report, tmp_path / "published")
    assert not (tmp_path / "published" / "report.json").exists()


def test_report_rehashes_output_after_pipeline_evaluation(tmp_path: Path) -> None:
    report = _report(tmp_path)
    assert report.corrupted is not None
    assert report.corrupted.output_path is not None
    payload = b'{"count": 99, "occurred_at": "tampered"}'
    report.corrupted.output_path.write_bytes(payload)
    report.corrupted.output_sha256 = "0" * 64
    with pytest.raises(ReportError, match=r"changed after assertions were evaluated"):
        write_reports(report, tmp_path / "published")
    # The scenario's earlier verified boundary is retained, not approval of these new bytes.
    assert report.corrupted.final_output_sha256 is not None
    assert not (tmp_path / "published" / "report.json").exists()


def test_stable_output_is_rehashed_at_publication(tmp_path: Path) -> None:
    report = _report(tmp_path)
    assert report.corrupted is not None
    assert report.corrupted.output_path is not None
    payload = report.corrupted.output_path.read_bytes()
    expected = hashlib.sha256(payload).hexdigest()
    report.corrupted.output_sha256 = expected
    html_path, json_path = write_reports(report, tmp_path / "published")
    assert report.corrupted.final_output_sha256 == expected
    assert html_path.is_file() and json_path.is_file()


def test_expected_pipeline_failure_without_json_is_not_integrity_failure(tmp_path: Path) -> None:
    (tmp_path / "input.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    result = run_pipeline(
        PipelineSpec(
            command=f'"{sys.executable}" -c "import sys; sys.exit(7)" {{input}} {{output}}'
        ),
        tmp_path / "input.jsonl",
        tmp_path / "output.json",
        [AssertionSpec(pointer="/count", expected=1)],
        cwd=tmp_path,
        seed=42,
    )
    assert result.status == "error"
    assert result.returncode == 7
    assert result.output_sha256 is None
    assert result.final_output_sha256 is None
