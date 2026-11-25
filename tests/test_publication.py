"""Filesystem publication ownership and reversible report replacement tests."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from driftdungeon.artifact_io import output_lease
from driftdungeon.errors import ReportError
from driftdungeon.models import RunReport
from driftdungeon.report import write_reports


def report(tmp_path: Path, name: str = "experiment") -> RunReport:
    source = tmp_path / "source.jsonl"
    source.write_text('{"id": 1}\n', encoding="utf-8")
    return RunReport.model_validate(
        {
            "schema_version": 1,
            "tool_version": "0.1.0",
            "scenario": name,
            "seed": 42,
            "generated_at": "2025-01-01T00:00:00+00:00",
            "input_path": str(source),
            "input_sha256": "abc123",
            "classification": "baseline",
            "baseline": {
                "status": "passed",
                "returncode": 0,
                "command": "example",
                "duration_seconds": 0.1,
            },
            "explanation": "test",
        },
        strict=True,
    )


def test_busy_output_lease_prevents_overlapping_publishers(tmp_path: Path) -> None:
    with output_lease(tmp_path):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; "
                "from driftdungeon.artifact_io import output_lease; "
                "from driftdungeon.errors import DataError; "
                "exec('try:\\n with output_lease(sys.argv[1]):\\n  raise SystemExit(1)\\n"
                "except DataError:\\n pass')",
                str(tmp_path),
            ],
            check=False,
        )
        assert result.returncode == 0


def test_report_publication_restores_previous_pair_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    old_json = {"scenario": "previous", "complete": True}
    (root / "report.json").write_text(json.dumps(old_json), encoding="utf-8")
    (root / "report.html").write_text("previous html", encoding="utf-8")
    import driftdungeon.report as report_module

    original_replace = report_module.os.replace

    failures = 0

    def fail_html(source: Path, destination: Path) -> None:
        nonlocal failures
        if destination == root / "report.html" and not failures:
            failures += 1
            raise OSError("injected publication failure")
        original_replace(source, destination)

    monkeypatch.setattr(report_module.os, "replace", fail_html)
    with pytest.raises(ReportError, match="injected publication failure"):
        write_reports(report(tmp_path), root)
    assert json.loads((root / "report.json").read_text(encoding="utf-8")) == old_json
    assert (root / "report.html").read_text(encoding="utf-8") == "previous html"
    assert failures == 1
    assert not list((root / "runs").glob(".report-*"))


def test_first_publication_failure_removes_new_partial_pair(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    import driftdungeon.report as report_module

    original_replace = report_module.os.replace
    failures = 0

    def fail_html(source: Path, destination: Path) -> None:
        nonlocal failures
        if destination == root / "report.html" and not failures:
            failures += 1
            raise OSError("injected publication failure")
        original_replace(source, destination)

    monkeypatch.setattr(report_module.os, "replace", fail_html)
    with pytest.raises(ReportError, match="injected publication failure"):
        write_reports(report(tmp_path), root)
    assert not (root / "report.html").exists()
    assert not (root / "report.json").exists()
    transaction = next((root / ".report-journal").glob("rolledback-*"))
    assert (transaction / "new" / "report.json").exists()
    assert (transaction / "new" / "report.html").exists()


def test_persistent_first_json_failure_retains_new_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    import driftdungeon.report_publication as publication

    original_replace = publication.os.replace

    def fail_root_json(source: Path, destination: Path) -> None:
        if destination == root / "report.json":
            raise OSError("persistent JSON publication failure")
        original_replace(source, destination)

    monkeypatch.setattr(publication.os, "replace", fail_root_json)
    with pytest.raises(ReportError, match="persistent JSON publication failure"):
        write_reports(report(tmp_path), root)
    assert not (root / "report.json").exists()
    assert not (root / "report.html").exists()
    transaction = next((root / ".report-journal").glob("rolledback-*"))
    assert (transaction / "new" / "report.json").exists()
    assert (transaction / "new" / "report.html").exists()
    monkeypatch.undo()
    from driftdungeon.report_publication import recover_reports

    recover_reports(root)
    assert not (root / "report.json").exists()


def test_report_publication_reports_rollback_failure(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    (root / "report.html").write_text("previous html", encoding="utf-8")
    import driftdungeon.report as report_module

    original_replace = report_module.os.replace

    def fail_html(source: Path, destination: Path) -> None:
        if destination == root / "report.html":
            raise OSError("persistent publication failure")
        original_replace(source, destination)

    monkeypatch.setattr(report_module.os, "replace", fail_html)
    with pytest.raises(ReportError, match="rollback also failed"):
        write_reports(report(tmp_path), root)
    transaction = next((root / ".report-journal").iterdir())
    assert (transaction / "previous" / "report.html").read_text(encoding="utf-8") == "previous html"
