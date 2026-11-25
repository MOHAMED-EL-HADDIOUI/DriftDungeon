"""Record-level proof that configured faults changed the actual input."""

import sys
from copy import deepcopy
from pathlib import Path

from typer.testing import CliRunner

from driftdungeon.cli import app
from driftdungeon.corrupt import corrupt_file
from driftdungeon.faults import apply_fault, apply_faults
from driftdungeon.io import read_jsonl
from driftdungeon.models import (
    DuplicateOptions,
    FaultSpec,
    LateArrivalOptions,
    NullInjectionOptions,
    Record,
    Scenario,
    SchemaMutationOptions,
    TimezoneShiftOptions,
)
from driftdungeon.scenario_runner import run_scenario


def fault(kind: str, options: object) -> FaultSpec:
    return FaultSpec(type=kind, options=options)  # type: ignore[arg-type]


def test_zero_selection_counts_every_existing_record_as_skipped() -> None:
    records = [{"id": 1}, {"id": 2}]
    result = apply_fault(
        fault("null_injection", NullInjectionOptions(fields=["/id"], probability=0)),
        records,
        seed=7,
    )

    assert result.records == records
    assert result.events == []
    assert result.stats.model_dump() == {
        "selected": 0,
        "applied": 0,
        "skipped": 2,
        "noop": 0,
        "failed": 0,
        "changed_records": 0,
    }


def test_explicit_out_of_range_indexes_are_not_selected_records() -> None:
    records = [{"id": 1}, {"id": 2}]
    result = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(delay_seconds=60, record_indexes=[-1, 2, 100]),
        ),
        records,
        seed=7,
    )

    assert result.records == records
    assert result.events == []
    assert result.stats.selected == 0
    assert result.stats.skipped == 2
    assert result.stats.changed_records == 0


def test_selected_noop_does_not_claim_applied() -> None:
    records = [{"id": 1, "value": None}]
    result = apply_fault(
        fault("null_injection", NullInjectionOptions(fields=["/value"])),
        records,
        seed=7,
    )

    assert result.records == records
    assert [(event.original_index, event.outcome) for event in result.events] == [(0, "noop")]
    assert result.stats.model_dump() == {
        "selected": 1,
        "applied": 0,
        "skipped": 0,
        "noop": 1,
        "failed": 0,
        "changed_records": 0,
    }


def test_partial_selection_and_missing_optional_fields_are_distinct() -> None:
    records = [{"id": 1, "value": 10}, {"id": 2}, {"id": 3, "value": 30}]
    result = apply_fault(
        fault(
            "null_injection",
            NullInjectionOptions(fields=["/value"], require_all_fields=False),
        ),
        records,
        seed=8,
    )

    assert result.records == [{"id": 1, "value": None}, {"id": 2}, {"id": 3, "value": None}]
    assert [(event.original_index, event.outcome) for event in result.events] == [
        (0, "applied"),
        (1, "skipped"),
        (2, "applied"),
    ]
    assert result.events[1].details["reason"] == "optional_fields_missing"
    assert result.stats.model_dump() == {
        "selected": 3,
        "applied": 2,
        "skipped": 1,
        "noop": 0,
        "failed": 0,
        "changed_records": 2,
    }


def test_every_fault_reports_actual_applied_changes() -> None:
    records: list[Record] = [
        {"id": 0, "value": 1, "when": "2025-01-01T00:00:00Z"},
        {"id": 1, "value": 2, "when": "2025-01-01T00:00:00Z"},
    ]
    cases = [
        ("duplicate", DuplicateOptions(copies=1)),
        (
            "timezone_shift",
            TimezoneShiftOptions(
                fields=["/when"],
                source_timezone="UTC",
                target_timezone="Asia/Tokyo",
            ),
        ),
        ("schema_mutation", SchemaMutationOptions(operation="remove", path="/value")),
        ("null_injection", NullInjectionOptions(fields=["/value"])),
    ]

    for kind, options in cases:
        source = deepcopy(records)
        result = apply_fault(fault(kind, options), source, seed=4)
        assert result.stats.selected == 2, kind
        assert result.stats.applied == 2, kind
        assert result.stats.skipped == 0, kind
        assert result.stats.changed_records == 2, kind
        assert source == records, kind
        assert all(event.outcome == "applied" for event in result.events), kind


def test_late_arrival_distinguishes_metadata_noop_from_order_change() -> None:
    records = [{"id": "first"}, {"id": "second"}]
    metadata_only = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(delay_seconds=0, record_indexes=[1]),
        ),
        records,
        seed=7,
    )
    assert metadata_only.records == [
        {"id": "first"},
        {"id": "second", "_drift_arrival_delay_seconds": 0},
    ]
    assert [event.outcome for event in metadata_only.events] == ["applied"]
    assert metadata_only.stats.changed_records == 1

    already_late = deepcopy(metadata_only.records)
    reordered_only = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(delay_seconds=0, record_indexes=[1]),
        ),
        already_late,
        seed=7,
    )
    assert [event.outcome for event in reordered_only.events] == ["noop"]
    assert reordered_only.stats.changed_records == 0

    order_changed = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(delay_seconds=0, record_indexes=[0]),
        ),
        records,
        seed=7,
    )
    # Existing delay metadata makes this selected record later without changing its JSON.
    order_changed = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(delay_seconds=60, arrival_field="other", record_indexes=[0]),
        ),
        [{"id": "first", "_drift_arrival_delay_seconds": 60}, {"id": "second"}],
        seed=7,
    )
    assert order_changed.records[0]["id"] == "second"
    assert [event.outcome for event in order_changed.events] == ["applied"]
    assert order_changed.stats.changed_records == 2


def test_composed_changed_records_counts_each_changed_input_record_once() -> None:
    records = [{"id": 1, "value": 1}, {"id": 2, "value": 2}]
    source = deepcopy(records)
    result = apply_faults(
        [
            fault("duplicate", DuplicateOptions(copies=1, probability=1)),
            fault("null_injection", NullInjectionOptions(fields=["/value"])),
        ],
        records,
        seed=7,
    )

    assert records == source
    assert result.stats.selected == 6
    assert result.stats.applied == 6
    assert result.stats.skipped == 0
    assert result.stats.noop == 0
    assert result.stats.changed_records == 2
    assert result.records[0] is not result.records[1]
    result.records[0]["nested"] = {"independent": True}
    assert "nested" not in result.records[1]


def test_manifest_contains_aggregate_stats(tmp_path: Path) -> None:
    source = tmp_path / "input.jsonl"
    source.write_text('{"id":1,"value":1}\n{"id":2,"value":2}\n', encoding="utf-8")
    before = source.read_bytes()
    manifest = corrupt_file(
        source,
        tmp_path / "corrupted.jsonl",
        tmp_path / "manifest.json",
        [
            fault(
                "null_injection",
                NullInjectionOptions(fields=["/value"]),
            )
        ],
        seed=7,
    )

    assert source.read_bytes() == before
    assert manifest.stats.selected == 2
    assert manifest.stats.applied == 2
    assert manifest.stats.skipped == 0
    assert manifest.stats.changed_records == 2
    assert len(read_jsonl(tmp_path / "corrupted.jsonl")) == 2


def make_scenario(
    tmp_path: Path,
    *,
    records: list[Record],
    spec: FaultSpec,
    unique: bool = False,
) -> Scenario:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "input.jsonl").write_text(
        "".join(__import__("json").dumps(record) + "\n" for record in records), encoding="utf-8"
    )
    pipeline = tmp_path / "pipeline.py"
    expression = "len({row['id'] for row in rows})" if unique else "len(rows)"
    pipeline.write_text(
        "import json, sys\n"
        "rows = [json.loads(line) for line in open(sys.argv[1], encoding='utf-8')]\n"
        f"json.dump({{'count': {expression}}}, open(sys.argv[2], 'w'))\n",
        encoding="utf-8",
    )
    return Scenario.model_validate(
        {
            "name": "mutation-evidence",
            "seed": 7,
            "input": {"path": "input.jsonl"},
            "pipeline": {"command": f'"{sys.executable}" "{pipeline}" {{input}} {{output}}'},
            "faults": [spec.model_dump(mode="json")],
            "assertions": [{"name": "count", "pointer": "/count", "operator": "eq", "expected": 1}],
            "base_dir": tmp_path,
        },
        strict=True,
    )


def test_zero_effects_are_inconclusive_even_when_pipeline_passes(tmp_path: Path) -> None:
    scenario = make_scenario(
        tmp_path,
        records=[{"id": 1}],
        spec=fault("null_injection", NullInjectionOptions(fields=["/id"], probability=0)),
    )
    report = run_scenario(scenario, tmp_path / "run")

    assert report.classification == "error"
    assert report.corrupted is None
    assert "inconclusive" in report.explanation.lower()
    assert "zero" in report.explanation.lower()
    assert "survived" not in report.explanation.lower()
    assert report.mutation_stats is not None
    assert report.mutation_stats.changed_records == 0


def test_effective_faults_preserve_genuine_survived_and_vulnerable(tmp_path: Path) -> None:
    survived = run_scenario(
        make_scenario(
            tmp_path / "survived",
            records=[{"id": 1}],
            spec=fault("duplicate", DuplicateOptions(copies=1)),
            unique=True,
        ),
        tmp_path / "survived" / "run",
    )
    vulnerable = run_scenario(
        make_scenario(
            tmp_path / "vulnerable",
            records=[{"id": 1}],
            spec=fault("duplicate", DuplicateOptions(copies=1)),
        ),
        tmp_path / "vulnerable" / "run",
    )

    assert survived.classification == "survived"
    assert survived.corrupted is not None
    assert survived.mutation_stats is not None
    assert survived.mutation_stats.changed_records == 1
    assert vulnerable.classification == "vulnerable"
    assert vulnerable.corrupted is not None
    assert vulnerable.mutation_stats is not None
    assert vulnerable.mutation_stats.changed_records == 1


def test_zero_effect_cli_run_exits_two_without_survived_claim(tmp_path: Path) -> None:
    make_scenario(
        tmp_path,
        records=[{"id": 1}],
        spec=fault("null_injection", NullInjectionOptions(fields=["/id"], probability=0)),
    )
    scenario_path = tmp_path / "scenario.yaml"
    scenario_path.write_text(
        "name: mutation-evidence\n"
        "seed: 7\n"
        "input: {path: input.jsonl}\n"
        "pipeline: {command: '\"" + sys.executable + '" "' + str(tmp_path / "pipeline.py") + '" '
        "{input} {output}'}\n"
        "faults:\n"
        "  - type: null_injection\n"
        "    options: {fields: [/id], probability: 0}\n"
        "assertions:\n"
        "  - {name: count, pointer: /count, operator: eq, expected: 1}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        app, ["run", str(scenario_path), "--output-dir", str(tmp_path / "cli")]
    )
    assert result.exit_code == 2
    assert "Classification: error" in result.stdout
    assert "survived" not in result.stdout.lower()
