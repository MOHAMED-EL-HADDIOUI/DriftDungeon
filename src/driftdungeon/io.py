"""UTF-8 JSON Lines I/O with strict object records and stable encoding."""

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from driftdungeon.artifact_io import atomic_write_text
from driftdungeon.errors import DataError
from driftdungeon.models import Record

MAX_JSONL_BYTES = 1024 * 1024 * 1024
MAX_JSONL_RECORDS = 1_000_000


def iter_jsonl(path: str | Path) -> Iterator[Record]:
    """Decode one bounded UTF-8 line at a time with a total byte/count budget."""
    input_path = Path(path)
    records = 0
    total_bytes = 0
    try:
        with input_path.open("rb") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                total_bytes += len(raw_line)
                if total_bytes > MAX_JSONL_BYTES:
                    raise DataError(f"JSONL input {input_path} exceeds the 1 GiB limit")
                try:
                    line = raw_line.decode("utf-8")
                except UnicodeError as exc:
                    raise DataError(f"{input_path} line {line_number} is not valid UTF-8") from exc
                if not line.strip():
                    continue
                try:
                    value: Any = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise DataError(
                        f"{input_path} line {line_number}: invalid JSON: {exc.msg}"
                    ) from exc
                if not isinstance(value, dict):
                    raise DataError(
                        f"{input_path} line {line_number}: record must be a JSON object"
                    )
                records += 1
                if records > MAX_JSONL_RECORDS:
                    raise DataError(f"JSONL input {input_path} exceeds the 1,000,000-record limit")
                yield value
    except OSError as exc:
        raise DataError(f"Cannot read JSONL input {input_path}: {exc}") from exc


def read_jsonl(path: str | Path) -> list[Record]:
    # Fault composition and late-arrival sorting require retained records.
    return list(iter_jsonl(path))


def write_jsonl(path: str | Path, records: list[Record]) -> None:
    def write_records(handle: Any) -> None:
        for index, record in enumerate(records):
            try:
                encoded = json.dumps(
                    record,
                    ensure_ascii=False,
                    allow_nan=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            except (TypeError, ValueError) as exc:
                raise DataError(
                    f"Cannot serialize output record {index} for {path}: {exc}"
                ) from exc
            handle.write(encoded + "\n")

    atomic_write_text(path, write_records, label="JSONL output")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    try:
        with Path(path).open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise DataError(f"Cannot hash {path}: {exc}") from exc
    return digest.hexdigest()
