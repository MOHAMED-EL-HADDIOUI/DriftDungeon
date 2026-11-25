"""Bind evaluated pipeline JSON to the exact bytes approved for publication."""

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from driftdungeon.errors import DataError
from driftdungeon.io import sha256_file
from driftdungeon.models import PipelineResult


def read_json_with_digest(path: str | Path, max_bytes: int, *, label: str) -> tuple[Any, str]:
    """Read one bounded file, returning its parsed JSON and exact-byte SHA-256."""
    input_path = Path(path)
    try:
        with input_path.open("rb") as handle:
            content = handle.read(max_bytes + 1)
    except OSError as exc:
        raise DataError(f"Cannot read {label} {input_path}: {exc}") from exc
    if len(content) > max_bytes:
        raise DataError(f"{label.capitalize()} {input_path} exceeds the {max_bytes:,}-byte limit")
    digest = hashlib.sha256(content).hexdigest()
    try:
        text = content.decode("utf-8")
    except UnicodeError as exc:
        raise DataError(f"{label.capitalize()} {input_path} is not valid UTF-8: {exc}") from exc
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataError(
            f"{label.capitalize()} {input_path} is not valid UTF-8 JSON: {exc}"
        ) from exc
    return value, digest


def _read_error(path: Path, error: DataError) -> DataError:
    detail = str(error)
    lower_detail = detail.lower()
    if isinstance(error.__cause__, FileNotFoundError) or "no such file" in lower_detail:
        problem = "is missing"
    elif isinstance(error.__cause__, PermissionError) or "permission denied" in lower_detail:
        problem = "cannot be read because permission was denied"
    else:
        problem = "cannot be read"
    return DataError(
        f"Pipeline output {path} {problem} at publication: {detail}. "
        "Do not publish this result; restore the original output or rerun the experiment."
    )


def verify_outputs(results: Iterable[PipelineResult | None]) -> None:
    """Rehash every evaluated output immediately before its result can be published."""
    for result in results:
        if result is None:
            continue
        if result.output_sha256 is None:
            # A nonzero exit, missing/malformed output, or an unevaluated pipeline is
            # an ordinary result, not evidence of a post-evaluation integrity change.
            continue
        if result.output_path is None:
            raise DataError(
                "Pipeline output has an evaluation digest but no output path. "
                "Do not publish this result; rerun the experiment with retained outputs."
            )
        try:
            actual_digest = sha256_file(result.output_path)
        except DataError as exc:
            raise _read_error(result.output_path, exc) from exc
        if actual_digest != result.output_sha256:
            raise DataError(
                f"Pipeline output {result.output_path} changed after assertions were evaluated: "
                f"expected SHA-256 {result.output_sha256}, actual SHA-256 {actual_digest}. "
                "Do not publish this result; rerun the experiment."
            )
        result.final_output_sha256 = actual_digest
