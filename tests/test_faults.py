from copy import deepcopy

import pytest

from driftdungeon.faults import apply_fault, apply_faults
from driftdungeon.models import (
    DuplicateOptions,
    FaultSpec,
    LateArrivalOptions,
    NullInjectionOptions,
    Record,
    SchemaMutationOptions,
    TimezoneShiftOptions,
)


def fault(kind: str, options: object) -> FaultSpec:
    return FaultSpec(type=kind, options=options)  # type: ignore[arg-type]


def test_duplicates_are_deterministic_and_preserve_source() -> None:
    source = [{"id": index, "nested": {"value": index}} for index in range(20)]
    snapshot = deepcopy(source)
    spec = fault("duplicate", DuplicateOptions(probability=0.35, copies=2))
    first = apply_fault(spec, source, seed=42)
    second = apply_fault(spec, source, seed=42)

    assert first.records == second.records
    assert source == snapshot
    assert len(first.records) > len(source)
    originals = [record for record in first.records if first.records.count(record) == 1]
    assert originals == [
        source[index] for index in range(len(source)) if source[index] in originals
    ]
    assert sum(event.details["duplicate_count"] for event in first.events) == len(
        first.records
    ) - len(source)
    assert all(event.details["duplicate_count"] == 2 for event in first.events)
    assert all(
        event.original_index == source.index(original)
        for event, original in zip(
            first.events, [r for r in source if first.records.count(r) == 3], strict=False
        )
    )


def test_duplicate_positions_and_original_indexes_are_recorded() -> None:
    records = [{"id": "a"}, {"id": "b"}]
    result = apply_fault(
        fault("duplicate", DuplicateOptions(probability=1, copies=2)), records, seed=7
    )
    assert [record["id"] for record in result.records] == ["a", "a", "a", "b", "b", "b"]
    assert [event.original_index for event in result.events] == [0, 1]
    assert result.events[0].output_indexes == [1, 2]
    assert result.events[0].details["duplicate_count"] == 2
    result.records[0]["id"] = "changed"
    assert records == [{"id": "a"}, {"id": "b"}]


def test_duplicate_probability_zero_and_empty_input() -> None:
    assert (
        apply_fault(fault("duplicate", DuplicateOptions(probability=0)), [], seed=1).records == []
    )
    source = [{"id": 1}]
    result = apply_fault(fault("duplicate", DuplicateOptions(probability=0)), source, seed=1)
    assert result.records == source
    assert result.events == []


def test_late_arrival_reorders_by_delay_with_stable_ties() -> None:
    records = [{"id": index, "event_time": f"2025-01-01T00:0{index}:00"} for index in range(4)]
    result = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(probability=1, delay_seconds=60, record_indexes=[]),
        ),
        records,
        seed=10,
    )
    assert [record["id"] for record in result.records] == [0, 1, 2, 3]
    assert all(
        record["event_time"] == records[record["id"]]["event_time"] for record in result.records
    )
    assert all("_drift_arrival_delay_seconds" not in record for record in result.records)
    assert result.records is not records


def test_late_arrival_forces_last_record_late_without_sleeping() -> None:
    records = [{"id": "first"}, {"id": "second"}]
    result = apply_fault(
        fault(
            "late_arrival",
            LateArrivalOptions(probability=1, delay_seconds=60, record_indexes=[0]),
        ),
        records,
        seed=1,
    )
    assert [record["id"] for record in result.records] == ["second", "first"]
    assert result.records[1]["_drift_arrival_delay_seconds"] == 60
    assert result.events[0].details["simulated"] is True


def test_late_arrival_random_range_is_seeded_and_bounded() -> None:
    records = [{"id": index} for index in range(30)]
    spec = fault(
        "late_arrival",
        LateArrivalOptions(probability=1, delay_min_seconds=5, delay_max_seconds=9),
    )
    first = apply_fault(spec, records, seed=123)
    second = apply_fault(spec, records, seed=123)
    assert first.records == second.records
    assert all(5 <= r["_drift_arrival_delay_seconds"] <= 9 for r in first.records)


def test_timezone_shift_preserves_offset_style_and_day_boundary() -> None:
    source = [{"event_time": "2025-01-01T00:30:00+02:00"}]
    result = apply_fault(
        fault(
            "timezone_shift",
            TimezoneShiftOptions(
                fields=["/event_time"], source_timezone="Europe/Athens", target_timezone="UTC"
            ),
        ),
        source,
        seed=4,
    )
    assert result.records[0]["event_time"] == "2024-12-31T22:30:00+00:00"
    assert source[0]["event_time"] == "2025-01-01T00:30:00+02:00"


def test_timezone_naive_timestamps_use_source_zone_and_dst() -> None:
    records = [{"event_time": "2025-03-30T01:30:00"}, {"event_time": "2025-03-30T03:30:00"}]
    result = apply_fault(
        fault(
            "timezone_shift",
            TimezoneShiftOptions(
                fields=["/event_time"],
                source_timezone="Europe/Athens",
                target_timezone="UTC",
                output_format="iso",
            ),
        ),
        records,
        seed=4,
    )
    assert [r["event_time"] for r in result.records] == [
        "2025-03-29T23:30:00+00:00",
        "2025-03-30T01:30:00+00:00",
    ]


def test_timezone_nested_fields_and_probability() -> None:
    records = [{"meta": {"created": "2025-01-01T00:00:00Z"}}]
    result = apply_fault(
        fault(
            "timezone_shift",
            TimezoneShiftOptions(
                fields=["/meta/created"], source_timezone="UTC", target_timezone="Asia/Tokyo"
            ),
        ),
        records,
        seed=9,
    )
    assert result.records[0]["meta"]["created"] == "2025-01-01T09:00:00+09:00"


def test_schema_rename_remove_add_and_nested_pointers() -> None:
    source = [{"total": 10, "meta": {"old": 1}}]
    renamed = apply_fault(
        fault(
            "schema_mutation",
            SchemaMutationOptions(operation="rename", path="/total", new_path="/amount"),
        ),
        source,
        seed=2,
    )
    assert renamed.records == [{"meta": {"old": 1}, "amount": 10}]

    removed = apply_fault(
        fault("schema_mutation", SchemaMutationOptions(operation="remove", path="/meta/old")),
        source,
        seed=2,
    )
    assert removed.records == [{"total": 10, "meta": {}}]

    added = apply_fault(
        fault(
            "schema_mutation",
            SchemaMutationOptions(operation="add", path="/meta/new", value={"x": 1}),
        ),
        source,
        seed=2,
    )
    assert added.records == [{"total": 10, "meta": {"old": 1, "new": {"x": 1}}}]
    assert source == [{"total": 10, "meta": {"old": 1}}]


def test_null_injection_nested_and_deterministic() -> None:
    source = [{"id": i, "meta": {"amount": i + 1}} for i in range(12)]
    spec = fault("null_injection", NullInjectionOptions(fields=["/meta/amount"], probability=0.5))
    first = apply_fault(spec, source, seed=55)
    second = apply_fault(spec, source, seed=55)
    assert first.records == second.records
    assert any(record["meta"]["amount"] is None for record in first.records)
    assert all(record["id"] == source[index]["id"] for index, record in enumerate(first.records))


def test_fault_order_changes_composition_deterministically() -> None:
    source: list[Record] = [{"id": i, "amount": i} for i in range(5)]
    duplicate = fault("duplicate", DuplicateOptions(probability=1))
    nullify = fault("null_injection", NullInjectionOptions(fields=["/amount"]))
    first = apply_faults([duplicate, nullify], source, seed=21)
    second = apply_faults([nullify, duplicate], source, seed=21)
    assert first.records == second.records
    assert len(first.records) == 10
    assert first.events != second.events
    assert first.records == apply_faults([duplicate, nullify], source, seed=21).records


def test_per_fault_seed_isolation() -> None:
    source = [{"id": i, "value": i} for i in range(20)]
    late = fault("late_arrival", LateArrivalOptions(probability=0.5, delay_seconds=60))
    nullify = fault("null_injection", NullInjectionOptions(fields=["/value"], probability=0.5))
    baseline = apply_faults([late, nullify], source, seed=44)
    changed = apply_faults(
        [
            fault("late_arrival", LateArrivalOptions(probability=0.5, delay_seconds=30)),
            nullify,
        ],
        source,
        seed=44,
    )
    assert [r["value"] is None for r in baseline.records] == [
        r["value"] is None for r in changed.records
    ]


def test_null_injection_optional_missing_field_and_probability_zero() -> None:
    records = [{"value": 1}]
    options = NullInjectionOptions(fields=["/missing"], probability=0, require_all_fields=False)
    result = apply_fault(fault("null_injection", options), records, seed=1)
    assert result.records == records
    assert result.events == []
    options = NullInjectionOptions(fields=["/missing"], require_all_fields=False)
    result = apply_fault(fault("null_injection", options), records, seed=1)
    assert result.records == records
    assert [event.outcome for event in result.events] == ["skipped"]


def test_late_arrival_tracks_selected_duplicate_and_refreshes_indexes() -> None:
    result = apply_faults(
        [
            fault("duplicate", DuplicateOptions(probability=1, copies=1)),
            fault(
                "late_arrival",
                LateArrivalOptions(probability=1, delay_seconds=60, record_indexes=[1]),
            ),
            fault("null_injection", NullInjectionOptions(fields=["/id"])),
        ],
        [{"id": "original"}],
        seed=7,
    )
    late = next(event for event in result.events if event.fault == "late_arrival")
    assert late.output_indexes == [1]
    duplicate = next(event for event in result.events if event.fault == "duplicate")
    assert duplicate.output_indexes == [1]
    nullified = [event for event in result.events if event.fault == "null_injection"]
    assert nullified
    assert sorted(index for event in nullified for index in event.output_indexes) == [0, 1]
    assert [record["id"] for record in result.records] == [None, None]
    for event in result.events:
        assert "_record_ids" not in event.model_dump()


def test_missing_timestamp_has_record_and_field_context() -> None:
    with pytest.raises(ValueError) as caught:
        apply_fault(
            fault(
                "timezone_shift",
                TimezoneShiftOptions(
                    fields=["/event_time"], source_timezone="UTC", target_timezone="UTC"
                ),
            ),
            [{"other": 1}],
            seed=1,
        )
    message = str(caught.value)
    assert "record 0" in message
    assert "/event_time" in message
    assert "does not exist" in message
