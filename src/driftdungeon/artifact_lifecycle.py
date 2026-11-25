"""Explicit, scoped deletion of retained experiment evidence."""

import re
import shutil
from pathlib import Path

from driftdungeon.artifact_io import output_lease
from driftdungeon.errors import DataError

_RUN_ID = re.compile(r"[0-9a-f]{32}")


def _selected_runs(runs_root: Path, *, run_id: str | None, all_runs: bool) -> list[Path]:
    if (run_id is None) == (not all_runs):
        raise DataError("Select exactly one run ID or --all-runs")
    if run_id is not None:
        if _RUN_ID.fullmatch(run_id) is None:
            raise DataError("The run ID must be the 32 lowercase hexadecimal characters")
        selected = [runs_root / run_id]
    else:
        try:
            selected = sorted(runs_root.iterdir()) if runs_root.is_dir() else []
        except OSError as exc:
            raise DataError(f"Cannot list retained experiments {runs_root}: {exc}") from exc
    if not selected:
        raise DataError("No matching retained experiments were found")
    for path in selected:
        try:
            if _RUN_ID.fullmatch(path.name) is None or path.is_symlink():
                raise DataError(f"Retained experiment {path} is not a regular run directory")
            if not path.exists():
                raise DataError(f"No matching retained experiment was found for {path.name}")
            if not path.is_dir():
                raise DataError(f"Retained experiment {path} is not a regular run directory")
        except OSError as exc:
            raise DataError(f"Cannot inspect retained experiment {path}: {exc}") from exc
    return selected


def clean_runs(
    output_dir: str | Path,
    *,
    run_id: str | None = None,
    all_runs: bool = False,
    confirm: bool = False,
) -> list[str]:
    """Preview or delete selected runs without touching stable reports or source input."""
    if run_id is None and not all_runs:
        raise DataError(
            "Select a run ID or --all-runs; cleanup never deletes everything implicitly"
        )
    root = Path(output_dir).expanduser().resolve()
    runs_root = root / "runs"
    if runs_root.is_symlink():
        raise DataError("The runs directory must not be a link")
    with output_lease(root):
        selected = _selected_runs(runs_root, run_id=run_id, all_runs=all_runs)
        identifiers = [path.name for path in selected]
        if confirm:
            for path in selected:
                try:
                    shutil.rmtree(path)
                except OSError as exc:
                    raise DataError(f"Cannot delete retained experiment {path}: {exc}") from exc
        return identifiers
