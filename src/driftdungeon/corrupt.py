"""Deterministic JSONL corruption and auditable mutation manifests."""

from pathlib import Path

from driftdungeon.artifact_io import atomic_write_text, same_file
from driftdungeon.config import dump_json
from driftdungeon.errors import DataError
from driftdungeon.faults import apply_faults
from driftdungeon.io import MAX_JSONL_RECORDS, read_jsonl, sha256_file, write_jsonl
from driftdungeon.models import FaultSpec, MutationManifest

MAX_CORRUPTED_RECORDS = MAX_JSONL_RECORDS


def corrupt_file(
    input_path: str | Path,
    output_path: str | Path,
    manifest_path: str | Path,
    faults: list[FaultSpec],
    seed: int,
    scenario: str = "corrupt",
) -> MutationManifest:
    source = Path(input_path).resolve()
    output = Path(output_path).resolve()
    manifest_file = Path(manifest_path).resolve()
    if (
        same_file(source, output)
        or same_file(source, manifest_file)
        or same_file(output, manifest_file)
    ):
        raise DataError("Input, corrupted output, and manifest must be different files")

    before = sha256_file(source)
    records = read_jsonl(source)
    result = apply_faults(faults, records, seed)
    if len(result.records) > MAX_CORRUPTED_RECORDS:
        raise DataError("Corrupted record count exceeds the 1,000,000-record limit")
    write_jsonl(output, result.records)
    after = sha256_file(source)
    if before != after:
        raise DataError(f"Source input changed during corruption: {source}")
    manifest = MutationManifest(
        scenario=scenario,
        seed=seed,
        input_sha256=before,
        output_sha256=sha256_file(output),
        source_record_count=len(records),
        output_record_count=len(result.records),
        faults=[
            {"type": fault.type, "step": step, "options": fault.options.model_dump(mode="json")}
            for step, fault in enumerate(faults)
        ],
        events=result.events,
        stats=result.stats,
    )
    atomic_write_text(
        manifest_file,
        lambda handle: handle.write(dump_json(manifest)),
        label="mutation manifest",
    )
    return manifest
