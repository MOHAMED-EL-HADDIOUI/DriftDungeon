"""Pipeline output hashing and publication-time integrity checks."""

import hashlib
import multiprocessing
import sys
from collections.abc import Callable
from multiprocessing.synchronize import Event as ProcessEvent
from pathlib import Path

import pytest

from driftdungeon.errors import DataError, ReportError
from driftdungeon.models import AssertionSpec, PipelineResult, PipelineSpec, Scenario
from driftdungeon.output_integrity import read_json_with_digest, verify_outputs
from driftdungeon.report import write_reports
from driftdungeon.runner import run_pipeline
from driftdungeon.scenario_runner import run_scenario

_ORIGINAL_OUTPUT = b'{"count": 1}\n'


def _run_pipeline(tmp_path: Path, body: str | None = None) -> PipelineResult:
    input_path = tmp_path / "input.jsonl"
    output_path = tmp_path / "output.json"
    pipeline = tmp_path / "pipeline.py"
    input_path.write_bytes(b'{"id": 1}\n')
    pipeline.write_text(
        body
        or (
            "from pathlib import Path\n"
            "import sys\n"
            f"Path(sys.argv[2]).write_bytes({_ORIGINAL_OUTPUT!r})\n"
        ),
        encoding="utf-8",
    )
    return run_pipeline(
        PipelineSpec(command=f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
        input_path,
        output_path,
        [AssertionSpec(pointer="/count", expected=1)],
        cwd=tmp_path,
        seed=42,
    )


def test_run_pipeline_hashes_exact_output_bytes_including_whitespace(tmp_path: Path) -> None:
    payload = b'{\n  "count": 1\n}  \n\t'
    result = _run_pipeline(
        tmp_path,
        f"from pathlib import Path\nimport sys\nPath(sys.argv[2]).write_bytes({payload!r})\n",
    )

    assert result.status == "passed"
    assert result.output == {"count": 1}
    assert result.output_sha256 == hashlib.sha256(payload).hexdigest()
    assert result.final_output_sha256 is None


def test_read_json_with_digest_hashes_the_single_opened_bounded_document(tmp_path: Path) -> None:
    output_path = tmp_path / "output.json"
    payload = b' { "count": 1 } \n'
    output_path.write_bytes(payload)

    value, digest = read_json_with_digest(output_path, 1024, label="Pipeline output")

    assert value == {"count": 1}
    assert digest == hashlib.sha256(payload).hexdigest()
    with pytest.raises(DataError, match="byte limit"):
        read_json_with_digest(output_path, len(payload) - 1, label="Pipeline output")


def _result(output_path: Path) -> PipelineResult:
    return PipelineResult(
        status="passed",
        returncode=0,
        command="test pipeline",
        duration_seconds=0.01,
        output_path=output_path,
        output_sha256=hashlib.sha256(output_path.read_bytes()).hexdigest(),
        output={"count": 1},
    )


def test_verify_outputs_accepts_stable_output_and_records_final_digest(tmp_path: Path) -> None:
    output_path = tmp_path / "output.json"
    output_path.write_bytes(_ORIGINAL_OUTPUT)
    result = _result(output_path)

    verify_outputs(iter([result, None]))

    assert result.final_output_sha256 == result.output_sha256


def test_verification_rehashes_without_reading_or_evaluating_json_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output_path = tmp_path / "output.json"
    output_path.write_bytes(_ORIGINAL_OUTPUT)
    result = _result(output_path)

    def reject_json_evaluation(*args: object, **kwargs: object) -> None:
        raise AssertionError("verification must not parse JSON or evaluate assertions again")

    monkeypatch.setattr("driftdungeon.output_integrity.json.loads", reject_json_evaluation)
    monkeypatch.setattr("driftdungeon.runner.evaluate_assertions", reject_json_evaluation)

    verify_outputs([result])

    assert result.output == {"count": 1}
    assert result.final_output_sha256 == result.output_sha256


def _modify_output(output_path: Path, release: ProcessEvent, done: ProcessEvent) -> None:
    release.wait()
    output_path.write_bytes(b'{"count": 999}\n')
    done.set()


def _remove_output(output_path: Path, release: ProcessEvent, done: ProcessEvent) -> None:
    release.wait()
    output_path.unlink()
    done.set()


def _replace_output_with_directory(
    output_path: Path, release: ProcessEvent, done: ProcessEvent
) -> None:
    release.wait()
    output_path.unlink()
    output_path.mkdir()
    done.set()


def _verify_with_delayed_mutation(
    tmp_path: Path,
    mutate: Callable[[Path, ProcessEvent, ProcessEvent], None],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[PipelineResult, str]:
    result = _run_pipeline(tmp_path)
    assert result.status == "passed"
    assert result.output_path is not None
    context = multiprocessing.get_context("spawn")
    release = context.Event()
    done = context.Event()
    writer = context.Process(target=mutate, args=(result.output_path, release, done))
    writer.start()
    import driftdungeon.output_integrity as integrity

    original_sha256 = integrity.sha256_file

    def synchronize_then_hash(path: str | Path) -> str:
        # The real writer runs only after successful evaluation, at the publication
        # rehash. Both processes use event handshakes rather than timing sleeps.
        release.set()
        assert done.wait(timeout=10)
        return original_sha256(path)

    monkeypatch.setattr(integrity, "sha256_file", synchronize_then_hash)
    try:
        with pytest.raises(DataError) as caught:
            verify_outputs([result])
        writer.join(timeout=10)
        assert not writer.is_alive()
        assert writer.exitcode == 0
        return result, str(caught.value)
    finally:
        if writer.is_alive():
            writer.terminate()
        writer.join(timeout=10)


def test_delayed_writer_change_prevents_stale_assertion_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, error = _verify_with_delayed_mutation(tmp_path, _modify_output, monkeypatch)

    assert "changed" in error
    assert result.output_path is not None
    assert str(result.output_path) in error
    assert result.output_path.read_bytes() == b'{"count": 999}\n'
    assert result.output == {"count": 1}
    assert result.final_output_sha256 is None


def test_delayed_writer_disappearance_is_rejected_at_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, error = _verify_with_delayed_mutation(tmp_path, _remove_output, monkeypatch)

    assert "output.json" in error
    assert "missing" in error.lower()
    assert "Do not publish" in error


def test_unreadable_output_is_an_actionable_integrity_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, error = _verify_with_delayed_mutation(tmp_path, _replace_output_with_directory, monkeypatch)

    assert "cannot" in error.lower()
    assert "read" in error.lower()
    assert "output.json" in error
    assert "Do not publish" in error


def test_changed_output_error_includes_path_expected_and_actual_digests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, message = _verify_with_delayed_mutation(tmp_path, _modify_output, monkeypatch)

    assert "output.json" in message
    assert hashlib.sha256(_ORIGINAL_OUTPUT).hexdigest() in message
    assert hashlib.sha256(b'{"count": 999}\n').hexdigest() in message
    assert "Do not publish" in message


def test_expected_failures_and_absent_results_are_not_integrity_mismatches(
    tmp_path: Path,
) -> None:
    missing_output = tmp_path / "missing.json"
    failure = PipelineResult(
        status="error",
        returncode=1,
        command="expected failure",
        duration_seconds=0.01,
        output_path=missing_output,
    )
    no_output = PipelineResult(
        status="passed",
        returncode=0,
        command="legacy result without an expected digest",
        duration_seconds=0.01,
        output_path=missing_output,
    )

    verify_outputs([failure, no_output, None])

    assert failure.output_sha256 is None
    assert failure.final_output_sha256 is None
    assert no_output.final_output_sha256 is None


def test_run_pipeline_failures_leave_both_hashes_unset(tmp_path: Path) -> None:
    missing = _run_pipeline(tmp_path, "# Deliberately produce no output.\n")
    invalid = _run_pipeline(
        tmp_path,
        "import sys\nfrom pathlib import Path\nPath(sys.argv[2]).write_bytes(b'not-json')\n",
    )

    assert missing.status == invalid.status == "error"
    assert missing.output_sha256 is missing.final_output_sha256 is None
    assert invalid.output_sha256 is invalid.final_output_sha256 is None
    verify_outputs([missing, invalid])


def _scenario(tmp_path: Path, pipeline: Path) -> Scenario:
    (tmp_path / "input.jsonl").write_bytes(b'{"id": 1}\n')
    return Scenario.model_validate(
        {
            "name": "output integrity",
            "seed": 42,
            "input": {"path": "input.jsonl"},
            "pipeline": {"command": f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'},
            "faults": [{"type": "duplicate", "options": {"probability": 1.0, "copies": 1}}],
            "assertions": [{"pointer": "/count", "operator": "eq", "expected": 1}],
            "base_dir": tmp_path,
        },
        strict=True,
    )


def test_scenario_does_not_publish_stale_success_after_delayed_output_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = tmp_path / "pipeline.py"
    pipeline.write_text(
        "from pathlib import Path\n"
        "import sys\n"
        f"Path(sys.argv[2]).write_bytes({_ORIGINAL_OUTPUT!r})\n",
        encoding="utf-8",
    )
    context = multiprocessing.get_context("spawn")
    release = context.Event()
    done = context.Event()
    import driftdungeon.output_integrity as integrity

    original_sha256 = integrity.sha256_file
    writer: multiprocessing.Process | None = None

    def mutate_baseline_at_verification(path: str | Path) -> str:
        nonlocal writer
        if Path(path).name == "baseline-output.json" and writer is None:
            writer = context.Process(target=_modify_output, args=(Path(path), release, done))
            writer.start()
            release.set()
            assert done.wait(timeout=10)
        return original_sha256(path)

    monkeypatch.setattr(integrity, "sha256_file", mutate_baseline_at_verification)
    try:
        report = run_scenario(_scenario(tmp_path, pipeline), tmp_path / "run")
    finally:
        if writer is not None:
            if writer.is_alive():
                writer.terminate()
            writer.join(timeout=10)

    assert report.classification == "error"
    assert report.baseline.status == "error"
    assert "changed" in (report.baseline.error or "").lower()
    assert report.baseline.final_output_sha256 is None


def test_report_rejects_missing_resilience_evaluation_digests(tmp_path: Path) -> None:
    from driftdungeon.models import RunReport
    from driftdungeon.report import write_reports

    report = RunReport(
        schema_version=1,
        tool_version="0.1.0",
        scenario="missing digests",
        seed=42,
        generated_at="2025-01-01T00:00:00+00:00",
        input_path=str(tmp_path / "input.jsonl"),
        input_sha256="abc123",
        classification="vulnerable",
        baseline=PipelineResult(
            status="passed",
            returncode=0,
            command="baseline",
            duration_seconds=0.01,
            output_path=tmp_path / "baseline.json",
        ),
        corrupted=PipelineResult(
            status="failed",
            returncode=0,
            command="corrupted",
            duration_seconds=0.01,
            output_path=tmp_path / "corrupted.json",
        ),
        explanation="synthetic library report",
    )
    (tmp_path / "input.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    from driftdungeon.faults import apply_fault
    from driftdungeon.models import DuplicateOptions, FaultSpec

    result = apply_fault(
        FaultSpec(type="duplicate", options=DuplicateOptions()), [{"id": 1}], seed=42
    )
    from driftdungeon.models import MutationManifest

    manifest = MutationManifest(
        scenario=report.scenario,
        seed=report.seed,
        input_sha256=report.input_sha256,
        output_sha256="f" * 64,
        source_record_count=1,
        output_record_count=2,
        faults=[{"type": "duplicate", "options": {}}],
        events=result.events,
        stats=result.stats,
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(manifest.model_dump_json(), encoding="utf-8")
    report.manifest_path = str(manifest_path)
    report.mutation_stats = result.stats
    report = RunReport.model_validate_json(report.model_dump_json())
    with pytest.raises(ReportError, match="evaluation digests"):
        write_reports(report, tmp_path / "published")
    assert not (tmp_path / "published" / "report.json").exists()


def test_report_publication_refuses_stale_assertion_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = tmp_path / "pipeline.py"
    pipeline.write_text(
        "from pathlib import Path\n"
        "import sys\n"
        f"Path(sys.argv[2]).write_bytes({_ORIGINAL_OUTPUT!r})\n",
        encoding="utf-8",
    )
    report = run_scenario(_scenario(tmp_path, pipeline), tmp_path / "run")
    assert report.classification == "survived"
    assert report.baseline.output_path is not None
    context = multiprocessing.get_context("spawn")
    release = context.Event()
    done = context.Event()
    writer = context.Process(
        target=_modify_output, args=(report.baseline.output_path, release, done)
    )
    writer.start()
    import driftdungeon.output_integrity as integrity

    original_sha256 = integrity.sha256_file

    def synchronize_then_hash(path: str | Path) -> str:
        if Path(path) == report.baseline.output_path:
            release.set()
            assert done.wait(timeout=10)
        return original_sha256(path)

    monkeypatch.setattr(integrity, "sha256_file", synchronize_then_hash)
    try:
        with pytest.raises(ReportError, match="output integrity") as caught:
            write_reports(report, tmp_path / "published")
        writer.join(timeout=10)
        assert not writer.is_alive()
        assert writer.exitcode == 0
    finally:
        if writer.is_alive():
            writer.terminate()
        writer.join(timeout=10)

    assert str(report.baseline.output_path) in str(caught.value)
    assert report.baseline.status == "passed"
    # This records the earlier stable scenario boundary, not approval of the tampered
    # publication. The report-time rehash has detected the later byte change above.
    assert report.baseline.final_output_sha256 == report.baseline.output_sha256
    assert not (tmp_path / "published" / "report.json").exists()
    assert not (tmp_path / "published" / "report.html").exists()
