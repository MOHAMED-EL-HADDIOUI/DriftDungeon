"""Executable checks for the intentional vulnerable demo in the CI smoke script."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml


@pytest.mark.skipif(os.name == "nt", reason="Run the CI Bash check through WSL on Windows")
@pytest.mark.skipif(shutil.which("bash") is None, reason="CI Bash shell is unavailable")
def test_ci_demo_status_capture_preserves_fail_fast(tmp_path: Path) -> None:
    workflow = yaml.safe_load(
        (Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["quality"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Wheel smoke check")
    # The install steps are covered by packaging smoke tests; isolate shell status semantics.
    command_lines = script.splitlines()[5:]
    (tmp_path / "scenario.yaml").write_text(
        """name: ci-demo
seed: 42
input: {path: input.jsonl}
pipeline: {command: 'unused'}
faults: [{type: duplicate, options: {}}]
assertions: [{pointer: /count, operator: eq, expected: 1}]
""",
        encoding="utf-8",
    )
    (tmp_path / "input.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    fake_python = tmp_path / "fake_python.py"
    fake_python.write_text(
        """from pathlib import Path
import sys
status = int(sys.argv[1])
Path('report-output').mkdir(exist_ok=True)
if status == 1:
    Path('report-output/report.html').write_text('demo')
    Path('report-output/report.json').write_text('{}')
raise SystemExit(status)
""",
        encoding="utf-8",
    )
    bindir = tmp_path / "bin"
    bindir.mkdir()
    executable = bindir / "driftdungeon-wheel-python"
    executable.write_text(f'#!/bin/sh\nexec "{Path(os.sys.executable).as_posix()}" "$@"\n')
    executable.chmod(0o755)
    command = "\n".join(command_lines).replace(
        "/tmp/driftdungeon-wheel/bin/python",
        f'"{executable}" "{fake_python}" "$1"',
    )
    environment = os.environ.copy()
    environment["PATH"] = str(bindir) + os.pathsep + environment["PATH"]
    environment["PYTHONPATH"] = str(Path(__file__).parents[1] / "src")

    def run_demo(status: int) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "bash",
                "--noprofile",
                "--norc",
                "-eo",
                "pipefail",
                "-c",
                command,
                "ci-smoke",
                str(status),
            ],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    expected = run_demo(1)
    assert expected.returncode == 0, expected.stderr
    unexpected = run_demo(2)
    assert unexpected.returncode != 0
    assert "Expected vulnerable demo exit 1, got 2" in unexpected.stderr
