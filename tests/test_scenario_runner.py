"""Pipeline assertions and classification semantics for the vertical slice."""

from pathlib import Path

import pytest

from driftdungeon.models import Scenario
from driftdungeon.report import write_reports
from driftdungeon.scenario_runner import run_scenario


def scenario(tmp_path: Path, command: str | None = None) -> Scenario:
    (tmp_path / "input.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    return Scenario.model_validate(
        {
            "name": "slice",
            "seed": 42,
            "input": {"path": "input.jsonl"},
            "pipeline": {
                "command": command
                or f'"{Path(pytest.__file__).parent.parent / "does-not-exist"}" '
                "{input} {output}",
            },
            "faults": [{"type": "duplicate", "options": {"probability": 1.0, "copies": 1}}],
            "assertions": [{"name": "count", "pointer": "/count", "operator": "eq", "expected": 1}],
            "base_dir": tmp_path,
        },
        strict=True,
    )


def write_pipeline(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "pipeline.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_baseline_survived_and_vulnerable(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        "unique = {row['id']: row for row in rows}\n"
        "with open(sys.argv[2], 'w', encoding='utf-8') as f:\n"
        "    json.dump({'count': len(unique)}, f)\n",
    )
    config = scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}')
    survived = run_scenario(config, tmp_path / "survived")
    assert survived.classification == "survived"
    assert survived.baseline.status == "passed"
    assert survived.corrupted is not None
    assert survived.corrupted.status == "passed"

    duplicate_sensitive = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        "json.dump({'count': len(rows)}, open(sys.argv[2], 'w'))\n",
    )
    config.pipeline.command = f'"{sys.executable}" "{duplicate_sensitive}" {{input}} {{output}}'
    vulnerable = run_scenario(config, tmp_path / "vulnerable-duplicate")
    assert vulnerable.classification == "vulnerable"
    assert vulnerable.corrupted is not None
    assert vulnerable.corrupted.status == "failed"


def test_baseline_failure_is_error(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\njson.dump({'count': 0}, open(sys.argv[2], 'w'))\n",
    )
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
        tmp_path / "baseline-error",
    )
    assert result.classification == "error"
    assert result.corrupted is None
    assert "Baseline assertions failed or the clean pipeline errored" in result.explanation


def test_pipeline_nonzero_exit_and_invalid_json_are_errors(tmp_path: Path) -> None:
    import sys

    failing = write_pipeline(tmp_path, "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{failing}" {{input}} {{output}}'),
        tmp_path / "failure",
    )
    assert result.classification == "error"
    assert result.baseline.error == "Pipeline exited with code 3"
    assert result.baseline.stderr == "boom"

    invalid = write_pipeline(tmp_path, "import sys\nopen(sys.argv[2], 'w').write('not-json')\n")
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{invalid}" {{input}} {{output}}'),
        tmp_path / "invalid",
    )
    assert result.classification == "error"
    assert "not valid UTF-8 JSON" in (result.baseline.error or "")


def test_successful_pipeline_cannot_reuse_stale_output(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(tmp_path, "# Deliberately exit zero without producing output.\n")
    output_dir = tmp_path / "run"
    stale_run = output_dir / "runs" / "stale"
    stale_run.mkdir(parents=True)
    (stale_run / "baseline-output.json").write_text('{"count": 1}', encoding="utf-8")
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
        output_dir,
    )
    assert result.classification == "error"
    assert result.baseline.status == "error"
    assert result.baseline.output is None
    assert result.baseline.assertions == []
    assert "did not produce" in (result.baseline.error or "")


def test_pipeline_timeout_and_invalid_working_directory_are_report_errors(
    tmp_path: Path,
) -> None:
    import sys

    timeout = write_pipeline(
        tmp_path,
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
        "time.sleep(10)\n",
    )
    config = scenario(tmp_path, f'"{sys.executable}" "{timeout}" {{input}} {{output}}')
    config.pipeline.timeout_seconds = 0.2
    started = __import__("time").monotonic()
    result = run_scenario(config, tmp_path / "timeout")
    assert result.classification == "error"
    assert "exceeded timeout" in (result.baseline.error or "")
    assert __import__("time").monotonic() - started < 5

    config.pipeline.cwd = tmp_path / "missing"
    result = run_scenario(config, tmp_path / "missing-cwd")
    assert result.classification == "error"
    assert "Could not start pipeline" in (result.baseline.error or "")


def test_experiment_artifacts_cannot_alias_source_input(tmp_path: Path) -> None:
    import os
    import sys

    pipeline = write_pipeline(tmp_path, "# This command must never be executed.\n")
    original = '{"id": 1}\n'
    (tmp_path / "input.jsonl").write_text(original, encoding="utf-8")
    work_dir = tmp_path / "run"
    work_dir.mkdir()
    os.link(tmp_path / "input.jsonl", work_dir / "report.html")
    with pytest.raises(ValueError, match="Source input aliases experiment artifact"):
        run_scenario(
            scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
            work_dir,
        )
    assert (tmp_path / "input.jsonl").read_text(encoding="utf-8") == original
    assert (work_dir / "report.html").read_text(encoding="utf-8") == original


def test_repeated_runs_use_isolated_artifacts_and_source_stays_unchanged(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        "json.dump({'count': len({row['id'] for row in rows})}, open(sys.argv[2], 'w'))\n",
    )
    config = scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}')
    original = (tmp_path / "input.jsonl").read_bytes()
    first = run_scenario(config, tmp_path / "run")
    second = run_scenario(config, tmp_path / "run")
    assert first.corrupted_path != second.corrupted_path
    assert first.manifest_path != second.manifest_path
    assert Path(first.corrupted_path).is_file()
    assert Path(second.corrupted_path).is_file()
    assert first.input_sha256 == second.input_sha256
    assert (tmp_path / "input.jsonl").read_bytes() == original


def test_pipeline_source_modification_invalidates_experiment(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "with open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
        "    f.write('{\"id\": 999}\\n')\n"
        "json.dump({'count': 1}, open(sys.argv[2], 'w'))\n",
    )
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
        tmp_path / "run",
    )
    assert result.classification == "error"
    assert "Source input changed during experiment" in (result.baseline.error or "")


def test_original_source_modification_invalidates_experiment(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, pathlib, sys\n"
        "pathlib.Path(sys.argv[1]).parent.parent.parent.parent.joinpath('input.jsonl').write_text("
        "'{\"id\": 999}\\n', encoding='utf-8')\n"
        "json.dump({'count': 1}, open(sys.argv[2], 'w'))\n",
    )
    result = run_scenario(
        scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'),
        tmp_path / "run",
    )
    assert result.classification == "error"
    assert "Source input changed during experiment" in (result.baseline.error or "")


def test_report_is_self_contained_and_escapes_output(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        "json.dump({'count': len(rows), 'note': '<script>alert(1)</script>'}, "
        "open(sys.argv[2], 'w'))\n",
    )
    config = scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}')
    result = run_scenario(config, tmp_path / "run")
    html_path, json_path = write_reports(result, tmp_path / "run")
    html = html_path.read_text(encoding="utf-8")
    assert html_path.is_file()
    assert json_path.is_file()
    assert "<style>" in html
    assert "<script>(() =>" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "https://" not in html
    assert 'id="finding"' in html
    assert 'id="assertions"' in html
    assert 'id="evidence"' in html
    assert 'id="reproduce"' in html
    assert 'aria-label="Switch color theme to light mode"' in html
    assert 'aria-label="Copy reproduction command"' in html
    assert "prefers-reduced-motion" in html
    assert 'data-outcome="failed"' in html
    assert result.classification in html
    assert "baseline" in html.lower()
    assert "corrupted" in html.lower()


def test_survived_report_shows_success_and_mutation_evidence(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(
        tmp_path,
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        "json.dump({'count': len({row['id'] for row in rows})}, open(sys.argv[2], 'w'))\n",
    )
    config = scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}')
    result = run_scenario(config, tmp_path / "run")
    html_path, _ = write_reports(result, tmp_path / "run")
    html = html_path.read_text(encoding="utf-8")
    assert result.classification == "survived"
    assert "No regression under this experiment." in html
    assert "original row 1" in html
    assert "duplicate_count" in html
    assert "Failed after drift" not in html


def test_error_report_explains_skipped_corrupted_run(tmp_path: Path) -> None:
    import sys

    pipeline = write_pipeline(tmp_path, "import sys\nsys.stderr.write('boom')\nsys.exit(3)\n")
    config = scenario(tmp_path, f'"{sys.executable}" "{pipeline}" {{input}} {{output}}')
    result = run_scenario(config, tmp_path / "run")
    html_path, _ = write_reports(result, tmp_path / "run")
    html = html_path.read_text(encoding="utf-8")
    assert "Repair the clean baseline first." in html
    assert "Corrupted run was not run" in html
    assert "Pipeline exited with code 3" in html
    assert '<details class="run-details" open>' in html
