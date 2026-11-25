"""Execute external pipeline commands and evaluate their JSON output."""

import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from driftdungeon.artifact_io import same_file
from driftdungeon.assertions import evaluate_assertions
from driftdungeon.errors import DataError, PipelineError
from driftdungeon.models import AssertionSpec, PipelineResult, PipelineSpec
from driftdungeon.output_integrity import read_json_with_digest
from driftdungeon.process_control import ProcessCleanupError, launch_process, terminate_tree

_OUTPUT_LIMIT = 20_000
MAX_PIPELINE_JSON_BYTES = 256 * 1024 * 1024


def _tail(path: Path) -> str:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - _OUTPUT_LIMIT))
            content = handle.read()
    except OSError:
        return ""
    text = content.decode("utf-8", "replace")
    return text if size <= _OUTPUT_LIMIT else "...[truncated]...\n" + text


def _arguments(command: str, input_path: Path, output_path: Path) -> list[str]:
    try:
        parts = shlex.split(command, posix=True)
        return [
            part.format(input=str(input_path), output=str(output_path), python=sys.executable)
            for part in parts
        ]
    except (KeyError, ValueError) as exc:
        raise PipelineError(f"Cannot render pipeline command {command!r}: {exc}") from exc


def run_pipeline(
    spec: PipelineSpec,
    input_path: Path,
    output_path: Path,
    assertions: list[AssertionSpec],
    *,
    cwd: Path,
    seed: int,
) -> PipelineResult:
    started = time.monotonic()
    command = spec.command.format(
        input=str(input_path), output=str(output_path), python=sys.executable
    )

    def error_result(message: str, returncode: int = -1) -> PipelineResult:
        return PipelineResult(
            status="error",
            returncode=returncode,
            command=command,
            duration_seconds=time.monotonic() - started,
            output_path=output_path,
            error=message,
        )

    try:
        if same_file(input_path, output_path):
            return error_result("Pipeline input and output must be different files")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.unlink(missing_ok=True)
        environment = (
            os.environ.copy()
            if spec.inherit_environment
            else {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
        )
        environment["PYTHONHASHSEED"] = str(seed)
        arguments: str | list[str] = (
            command if spec.shell else _arguments(spec.command, input_path, output_path)
        )
        with tempfile.TemporaryDirectory(prefix=".pipeline-logs-", dir=output_path.parent) as logs:
            stdout_path = Path(logs) / "stdout.log"
            stderr_path = Path(logs) / "stderr.log"
            with (
                stdout_path.open("w", encoding="utf-8") as stdout,
                stderr_path.open("w", encoding="utf-8") as stderr,
            ):
                process = launch_process(
                    arguments,
                    cwd=spec.cwd or cwd,
                    env=environment,
                    stdout=stdout,
                    stderr=stderr,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    shell=spec.shell,
                )
                try:
                    returncode = process.wait(timeout=spec.timeout_seconds)
                except subprocess.TimeoutExpired:
                    message = f"Pipeline exceeded timeout of {spec.timeout_seconds:g} seconds"
                    try:
                        termination = terminate_tree(
                            process, grace_seconds=spec.termination_grace_seconds
                        )
                    except ProcessCleanupError as exc:
                        # Cleanup failure strengthens, never replaces, the timeout evidence.
                        message += f"; process cleanup failed: {exc}"
                    else:
                        if termination.escalated:
                            message += "; process tree required forced termination"
                    result = error_result(message)
                    result.stdout = _tail(stdout_path)
                    result.stderr = _tail(stderr_path)
                    return result
            result = PipelineResult(
                status="error",
                returncode=returncode,
                command=command,
                duration_seconds=time.monotonic() - started,
                stdout=_tail(stdout_path),
                stderr=_tail(stderr_path),
                output_path=output_path,
            )
    except (OSError, ValueError) as exc:
        return error_result(f"Could not start pipeline: {exc}")

    if result.returncode != 0:
        result.error = f"Pipeline exited with code {result.returncode}"
        return result
    try:
        result.output, result.output_sha256 = read_json_with_digest(
            output_path, MAX_PIPELINE_JSON_BYTES, label="Pipeline output"
        )
    except DataError as exc:
        result.error = f"Pipeline did not produce a readable JSON output at {output_path}: {exc}"
        return result
    try:
        result.assertions = evaluate_assertions(result.output, assertions)
    except (DataError, TypeError, ValueError) as exc:
        result.error = f"Could not evaluate pipeline assertions: {exc}"
        return result
    result.status = "passed" if all(item.passed for item in result.assertions) else "failed"
    return result
