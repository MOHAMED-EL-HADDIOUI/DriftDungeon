"""Self-contained HTML and portable JSON experiment reports."""

import os
from contextlib import suppress
from importlib.resources import files
from pathlib import Path
from shutil import rmtree
from uuid import uuid4

from jinja2 import Environment, PackageLoader, TemplateError, select_autoescape
from markupsafe import Markup
from pydantic import ValidationError

from driftdungeon.artifact_io import (
    atomic_write_text,
    output_lease,
    read_json_bounded,
    read_text_bounded,
    same_file,
)
from driftdungeon.errors import DataError, ReportError
from driftdungeon.models import MutationManifest, RunReport
from driftdungeon.report_presenter import (
    assertion_rows,
    format_date,
    format_value,
    numeric_delta,
    report_counts,
    verdict,
)


def _assets() -> tuple[str, str]:
    templates = files("driftdungeon").joinpath("templates")
    try:
        return (
            templates.joinpath("report.css").read_text(encoding="utf-8"),
            templates.joinpath("report.js").read_text(encoding="utf-8"),
        )
    except OSError as exc:
        raise ReportError(f"Cannot load report assets: {exc}") from exc


def _manifest(path: str | None, report: RunReport) -> MutationManifest | None:
    if path is None:
        return None
    try:
        manifest = MutationManifest.model_validate(
            read_json_bounded(Path(path), 64 * 1024 * 1024, label="Mutation manifest")
        )
    except (DataError, ValidationError) as exc:
        raise ReportError(f"Cannot read valid mutation manifest {path}: {exc}") from exc
    identity = (manifest.scenario, manifest.seed, manifest.input_sha256)
    expected = (report.scenario, report.seed, report.input_sha256)
    if identity != expected or (
        report.corrupted_sha256 is not None and manifest.output_sha256 != report.corrupted_sha256
    ):
        raise ReportError("Mutation manifest does not belong to this experiment")
    return manifest


def write_reports(report: RunReport, output_dir: Path) -> tuple[Path, Path]:
    with output_lease(output_dir):
        return _publish_reports(report, output_dir)


def _publish_reports(report: RunReport, output_dir: Path) -> tuple[Path, Path]:
    import driftdungeon.report_publication as publication
    from driftdungeon.report_publication import recover_reports

    # Preserve the pre-existing failure-injection seam used by publication tests.
    publication.os = os

    recover_reports(output_dir)
    staging = output_dir / "runs" / f".report-{uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        html_path, json_path = _render_reports(report, staging)
        for path in (output_dir / "report.html", output_dir / "report.json"):
            if same_file(report.input_path, path):
                raise ReportError(f"Report path {path} aliases the source input")
        return publication.publish(html_path, json_path, output_dir)
    finally:
        with suppress(OSError):
            rmtree(staging)


def _validate_experiment_evidence(report: RunReport, manifest: MutationManifest | None) -> None:
    """A completed experiment must prove effective mutation and unchanged evaluated bytes."""
    if report.classification in {"survived", "vulnerable"}:
        stats = report.mutation_stats or (manifest.stats if manifest else None)
        if stats is None or stats.changed_records < 1:
            raise ReportError(
                "Cannot publish a resilience result without an effective record mutation; "
                "this experiment is inconclusive"
            )
        if stats.failed:
            raise ReportError(
                "Cannot publish a resilience result with failed mutation applications; "
                "inspect the mutation manifest"
            )
        corrupted = report.corrupted
        if report.baseline.status != "passed" or corrupted is None:
            raise ReportError("A resilience result requires a passed baseline and corrupted run")
        expected_corrupted = "passed" if report.classification == "survived" else "failed"
        if corrupted.status != expected_corrupted:
            raise ReportError(
                f"A {report.classification} result requires corrupted status {expected_corrupted}"
            )
        for result in (report.baseline, corrupted):
            if result.output_path is None or result.output_sha256 is None:
                raise ReportError(
                    "A resilience result requires retained output paths and evaluation digests"
                )
    if (
        manifest is not None
        and report.mutation_stats is not None
        and report.mutation_stats != manifest.stats
    ):
        raise ReportError("Report mutation evidence does not match its mutation manifest")


def _render_reports(report: RunReport, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    html_path = output_dir / "report.html"
    json_path = output_dir / "report.json"
    if report.manifest_path is None and report.classification != "baseline":
        raise ReportError("A completed experiment requires its mutation manifest")
    for artifact_path in (html_path, json_path):
        if same_file(report.input_path, artifact_path):
            raise ReportError(f"Report path {artifact_path} aliases the source input")
    manifest = _manifest(report.manifest_path, report)
    _validate_experiment_evidence(report, manifest)
    # Keep this verification in the publication boundary too: library callers cannot
    # accidentally bypass run_scenario's final rehash by calling write_reports directly.
    from driftdungeon.output_integrity import verify_outputs

    try:
        verify_outputs((report.baseline, report.corrupted))
    except DataError as exc:
        raise ReportError(f"Cannot publish experiment output integrity evidence: {exc}") from exc
    if report.classification in {"survived", "vulnerable"}:
        for result in (report.baseline, report.corrupted):
            if result is not None and result.final_output_sha256 != result.output_sha256:
                raise ReportError("Pipeline output has not passed its final evaluation rehash")
    environment = Environment(
        loader=PackageLoader("driftdungeon", "templates"),
        autoescape=select_autoescape(("html", "xml")),
    )
    environment.filters.update(value=format_value, date=format_date, delta=numeric_delta)
    css, javascript = _assets()
    try:
        rendered = environment.get_template("report.html").render(
            report=report,
            counts=report_counts(report),
            rows=assertion_rows(report),
            verdict=verdict(report),
            scenario_path=report.scenario_path or "<scenario.yaml>",
            manifest=manifest,
            inline_css=Markup(css),
            inline_js=Markup(javascript),
        )
    except TemplateError as exc:
        raise ReportError(f"Cannot render experiment report: {exc}") from exc
    atomic_write_text(html_path, lambda handle: handle.write(rendered), label="HTML report")
    atomic_write_text(
        json_path,
        lambda handle: handle.write(report.model_dump_json(indent=2) + "\n"),
        label="JSON report",
    )
    return html_path, json_path


def load_report(path: Path) -> RunReport:
    try:
        text = read_text_bounded(path, 64 * 1024 * 1024, label="Experiment report")
        return RunReport.model_validate_json(text)
    except (DataError, ValidationError, TypeError, ValueError) as exc:
        raise ReportError(f"Invalid JSON report {path}: {exc}") from exc
