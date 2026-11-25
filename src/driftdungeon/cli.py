"""Typer command-line interface for DriftDungeon."""

from pathlib import Path
from typing import Annotated

import typer

from driftdungeon.artifact_io import output_lease
from driftdungeon.artifact_lifecycle import clean_runs
from driftdungeon.config import load_scenario
from driftdungeon.corrupt import corrupt_file
from driftdungeon.errors import DriftDungeonError
from driftdungeon.report import write_reports
from driftdungeon.scenario_runner import run_scenario

app = typer.Typer(
    name="driftdungeon",
    help="Deterministic chaos engineering for data pipelines.",
    no_args_is_help=True,
    add_completion=False,
)


def _configuration_error(exc: Exception) -> None:
    typer.secho(str(exc), err=True, fg=typer.colors.RED)
    raise typer.Exit(2) from exc


def _run_or_error(scenario_path: Path, output_dir: Path) -> int:
    try:
        scenario = load_scenario(scenario_path)
        with output_lease(output_dir):
            report = run_scenario(scenario, output_dir)
            html_path, json_path = write_reports(report, output_dir)
    except DriftDungeonError as exc:
        _configuration_error(exc)
    except OSError as exc:
        typer.secho(f"Output error: {exc}", err=True, fg=typer.colors.RED)
        raise typer.Exit(2) from exc
    typer.echo(f"Classification: {report.classification}")
    typer.echo(f"HTML report: {html_path}")
    typer.echo(f"JSON report: {json_path}")
    if report.classification == "vulnerable":
        return 1
    if report.classification == "error":
        return 2
    return 0


@app.command("run")
def run_command(
    scenario: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Directory for reports and artifacts.")
    ] = Path("driftdungeon-output"),
) -> None:
    """Run the clean baseline, inject faults, and evaluate the same assertions."""
    raise typer.Exit(_run_or_error(scenario, output_dir))


@app.command("corrupt")
def corrupt_command(
    scenario: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    output: Annotated[Path, typer.Option("--output", "-o", help="Corrupted JSONL output.")],
    manifest: Annotated[
        Path, typer.Option("--manifest", "-m", help="Mutation manifest output.")
    ] = Path("manifest.json"),
) -> None:
    """Inject scenario faults into JSONL without executing the pipeline."""
    try:
        config = load_scenario(scenario)
        result = corrupt_file(
            config.input.path, output, manifest, config.faults, config.seed, config.name
        )
    except DriftDungeonError as exc:
        _configuration_error(exc)
    typer.echo(
        f"Wrote {result.output_record_count} records from "
        f"{result.source_record_count} source records."
    )
    typer.echo(f"Mutation manifest: {manifest.resolve()}")


@app.command("validate")
def validate_command(
    scenario: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
) -> None:
    """Validate a scenario and its fault options without running a pipeline."""
    try:
        config = load_scenario(scenario)
    except DriftDungeonError as exc:
        _configuration_error(exc)
    typer.echo(f"Valid scenario: {config.name} ({len(config.faults)} faults)")


@app.command("clean")
def clean_command(
    run_id: Annotated[
        str | None, typer.Argument(help="Exact 32-character run ID to remove.")
    ] = None,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Experiment output directory.")
    ] = Path("driftdungeon-output"),
    all_runs: Annotated[
        bool, typer.Option("--all-runs", help="Select all retained run directories.")
    ] = False,
    confirm: Annotated[
        bool, typer.Option("--yes", help="Delete selected evidence; otherwise preview only.")
    ] = False,
) -> None:
    """Preview or delete retained run evidence, preserving stable reports."""
    try:
        selected = clean_runs(output_dir, run_id=run_id, all_runs=all_runs, confirm=confirm)
    except DriftDungeonError as exc:
        _configuration_error(exc)
    action = "Deleted" if confirm else "Preview (not deleted)"
    typer.echo(f"{action}: {len(selected)} retained experiment(s)")
    for identifier in selected:
        typer.echo(identifier)
    typer.echo("Stable report.html and report.json were preserved.")


@app.command("demo")
def demo_command(
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Directory for demo artifacts.")
    ] = Path("driftdungeon-demo-output"),
) -> None:
    """Run the included day-boundary timezone demonstration."""
    packaged_scenario = (
        Path(__file__).resolve().parent / "examples" / "timezone-demo" / "scenario.yaml"
    )
    workspace_scenario = Path.cwd() / "examples" / "timezone-demo" / "scenario.yaml"
    scenario_path = packaged_scenario if packaged_scenario.exists() else workspace_scenario
    if not scenario_path.exists():
        typer.secho(
            "Timezone demo files are missing. Reinstall DriftDungeon or see README.md.",
            err=True,
            fg=typer.colors.RED,
        )
        raise typer.Exit(2)
    raise typer.Exit(_run_or_error(scenario_path, output_dir))


@app.callback(invoke_without_command=True)
def main(
    context: typer.Context,
    version: Annotated[bool | None, typer.Option("--version", help="Show version.")] = None,
) -> None:
    """Run reproducible data-pipeline fault experiments."""
    if version:
        typer.echo("driftdungeon 0.1.0")
        raise typer.Exit()
    if context.invoked_subcommand is None:
        typer.echo(context.get_help())
        raise typer.Exit()


if __name__ == "__main__":
    app()
