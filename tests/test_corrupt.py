from pathlib import Path

import pytest

from driftdungeon.corrupt import corrupt_file
from driftdungeon.io import read_jsonl, write_jsonl
from driftdungeon.models import DuplicateOptions, FaultSpec


def test_jsonl_round_trip_and_manifest(tmp_path: Path) -> None:
    source = tmp_path / "input.jsonl"
    source.write_text('{"id": 1, "amount": 2}\n{"id": 2, "amount": 3}\n', encoding="utf-8")
    original_bytes = source.read_bytes()
    spec = FaultSpec(type="duplicate", options=DuplicateOptions(probability=1, copies=2))
    manifest = corrupt_file(
        source, tmp_path / "corrupt.jsonl", tmp_path / "manifest.json", [spec], 42
    )

    assert source.read_bytes() == original_bytes
    assert read_jsonl(tmp_path / "corrupt.jsonl") == [
        {"amount": 2, "id": 1},
        {"amount": 2, "id": 1},
        {"amount": 2, "id": 1},
        {"amount": 3, "id": 2},
        {"amount": 3, "id": 2},
        {"amount": 3, "id": 2},
    ]
    assert manifest.source_immutable is True
    assert manifest.source_record_count == 2
    assert manifest.output_record_count == 6
    assert len(manifest.events) == 2
    assert manifest.events[0].details["duplicate_count"] == 2
    assert manifest.input_sha256 != manifest.output_sha256


def test_repeated_corruption_is_byte_identical(tmp_path: Path) -> None:
    source = tmp_path / "input.jsonl"
    write_jsonl(source, [{"id": index} for index in range(10)])
    spec = FaultSpec(type="duplicate", options=DuplicateOptions(probability=0.4))
    corrupt_file(source, tmp_path / "one.jsonl", tmp_path / "one.manifest.json", [spec], 9)
    corrupt_file(source, tmp_path / "two.jsonl", tmp_path / "two.manifest.json", [spec], 9)
    assert (tmp_path / "one.jsonl").read_bytes() == (tmp_path / "two.jsonl").read_bytes()


def test_empty_and_single_record_jsonl(tmp_path: Path) -> None:
    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"")
    assert read_jsonl(empty) == []
    single = tmp_path / "single.jsonl"
    write_jsonl(single, [{"id": 1}])
    assert read_jsonl(single) == [{"id": 1}]


def test_hard_link_alias_cannot_overwrite_source(tmp_path: Path) -> None:
    import os

    source = tmp_path / "input.jsonl"
    source.write_text('{"id": 1}\n', encoding="utf-8")
    original_bytes = source.read_bytes()
    output = tmp_path / "corrupt.jsonl"
    os.link(source, output)
    spec = FaultSpec(type="duplicate", options=DuplicateOptions(probability=1, copies=1))
    with pytest.raises(ValueError, match="different files"):
        corrupt_file(source, output, tmp_path / "manifest.json", [spec], 42)
    assert source.read_bytes() == original_bytes


def test_failed_jsonl_write_preserves_existing_file(tmp_path: Path) -> None:
    output = tmp_path / "out.jsonl"
    output.write_text('{"id": "previous"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="serialize"):
        write_jsonl(output, [{"id": 1}, {"id": object()}])
    assert output.read_text(encoding="utf-8") == '{"id": "previous"}\n'
    assert list(tmp_path.glob("*.tmp")) == []


def test_jsonl_rejects_non_object_and_bad_json_with_line(tmp_path: Path) -> None:
    source = tmp_path / "bad.jsonl"
    source.write_text('{"id": 1}\n[1, 2]\n', encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        read_jsonl(source)
    assert "line 2" in str(caught.value)
    assert "JSON object" in str(caught.value)
    source.write_text('{"id": 1}\n{broken}\n', encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        read_jsonl(source)
    assert "line 2" in str(caught.value)
    assert "invalid JSON" in str(caught.value)
