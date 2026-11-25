"""Orchestrate baseline, deterministic corruption, and evaluation."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from driftdungeon.artifact_io import same_file
from driftdungeon.corrupt import corrupt_file
from driftdungeon.errors import DataError
from driftdungeon.io import sha256_file
from driftdungeon.models import RunReport, Scenario
from driftdungeon.runner import run_pipeline


def run_scenario(scenario: Scenario, work_dir: Path) -> RunReport:
    output_dir = work_dir.expanduser().resolve()
    for artifact_name in ("report.html", "report.json"):
        if same_file(scenario.input.path, output_dir / artifact_name):
            raise DataError(
                f"Source input aliases experiment artifact {output_dir / artifact_name}; "
                "choose a different output directory"
            )
    work_dir = output_dir / "runs" / uuid4().hex
    work_dir.mkdir(parents=True)
    snapshot_path = work_dir / "clean-snapshot.jsonl"
    try:
        with scenario.input.path.open("rb") as source, snapshot_path.open("xb") as snapshot:
            while block := source.read(1024 * 1024):
                if snapshot.tell() + len(block) > 1024 * 1024 * 1024:
                    raise DataError("Source input exceeds the 1 GiB experiment limit")
                snapshot.write(block)
    except OSError as exc:
        raise DataError(f"Cannot create experiment snapshot: {exc}") from exc
    if sha256_file(snapshot_path) != sha256_file(scenario.input.path):
        raise DataError("Source input changed while creating experiment snapshot")
    initial_hash = sha256_file(snapshot_path)
    corrupted_path = work_dir / "corrupted.jsonl"
    manifest_path = work_dir / "manifest.json"
    manifest = corrupt_file(
        snapshot_path,
        corrupted_path,
        manifest_path,
        scenario.faults,
        scenario.seed,
        scenario.name,
    )
    baseline = run_pipeline(
        scenario.pipeline,
        snapshot_path,
        work_dir / "baseline-output.json",
        scenario.assertions,
        cwd=scenario.base_dir,
        seed=scenario.seed,
    )
    corrupted = None
    if baseline.status == "passed" and manifest.stats.changed_records > 0:
        corrupted = run_pipeline(
            scenario.pipeline,
            corrupted_path,
            work_dir / "corrupted-output.json",
            scenario.assertions,
            cwd=scenario.base_dir,
            seed=scenario.seed,
        )
        if corrupted.status == "error":
            classification = "error"
            explanation = (
                "The clean baseline passed, but the corrupted pipeline errored. "
                "Inspect stderr and the mutation manifest before treating this as a survived fault."
            )
        elif corrupted.status == "failed":
            classification = "vulnerable"
            explanation = (
                "The clean baseline passed the business assertions, but deterministic "
                "corruption caused at least one corrupted assertion to fail. The pipeline "
                "is vulnerable to the injected data behavior."
            )
        else:
            classification = "survived"
            explanation = (
                "Both clean and corrupted runs passed the same business assertions. "
                "This scenario survived the injected faults."
            )
    elif baseline.status == "passed" and manifest.stats.changed_records == 0:
        classification = "error"
        explanation = (
            "Inconclusive experiment: zero effective record mutations. "
            f"Selected {manifest.stats.selected}, applied {manifest.stats.applied}, "
            f"skipped {manifest.stats.skipped}, no-op {manifest.stats.noop}, "
            f"failed {manifest.stats.failed}. No resilience conclusion is available."
        )
    else:
        classification = "error"
        explanation = (
            "Baseline assertions failed or the clean pipeline errored. Fix the baseline "
            "before interpreting fault behavior; the corrupted comparison was not "
            "treated as evidence."
        )
    if (
        sha256_file(scenario.input.path) != initial_hash
        or sha256_file(snapshot_path) != initial_hash
        or sha256_file(corrupted_path) != manifest.output_sha256
    ):
        message = (
            "Source input changed during experiment; its snapshot no longer matches the "
            "mutation manifest"
        )
        baseline.status = "error"
        baseline.error = f"{baseline.error}; {message}" if baseline.error else message
        classification = "error"
        explanation = "The experiment artifacts were modified. Do not interpret this run."
    from driftdungeon.output_integrity import verify_outputs

    try:
        verify_outputs((baseline, corrupted))
    except DataError as exc:
        classification = "error"
        baseline.status = "error"
        baseline.error = (
            f"{baseline.error}; output integrity: {exc}"
            if baseline.error
            else f"Output integrity: {exc}"
        )
        explanation = f"Pipeline output integrity verification failed: {exc}"
    return RunReport(
        tool_version="0.1.0",
        scenario=scenario.name,
        scenario_path=str(scenario.source_path) if scenario.source_path else None,
        seed=scenario.seed,
        generated_at=datetime.now(UTC).isoformat(),
        input_path=str(scenario.input.path),
        input_sha256=initial_hash,
        corrupted_path=str(corrupted_path),
        corrupted_sha256=manifest.output_sha256,
        manifest_path=str(manifest_path),
        mutation_stats=manifest.stats,
        classification=classification,
        baseline=baseline,
        corrupted=corrupted,
        explanation=explanation,
    )
