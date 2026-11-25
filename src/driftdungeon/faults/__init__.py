"""Shared fault types, registration, and deterministic composition."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from typing import Any, Protocol

from driftdungeon.models import FaultSpec, MutationEvent, MutationStats, Record


@dataclass
class RecordState:
    record: Record
    original_index: int
    arrival_delay: int = 0
    record_id: int = field(default_factory=lambda: RecordState.next_id())
    _next_id = 0

    @classmethod
    def next_id(cls) -> int:
        cls._next_id += 1
        return cls._next_id


@dataclass
class FaultResult:
    states: list[RecordState]
    events: list[MutationEvent] = field(default_factory=list)
    stats: MutationStats = field(default_factory=MutationStats)
    _selected_ids: list[int] = field(default_factory=list, repr=False)

    def select(self, state: RecordState) -> None:
        """Record an actual selection, including a selected no-op."""
        self._selected_ids.append(state.record_id)

    @property
    def records(self) -> list[Record]:
        return [state.record for state in self.states]


class Injector(Protocol):
    def __init__(self, options: Any) -> None: ...

    def apply(self, states: list[RecordState], rng: random.Random, step: int) -> FaultResult:
        """Return transformed copies and a mutation audit trail."""


INJECTORS: dict[str, type[Injector]] = {}


def register_injector(name: str, injector: type[Injector]) -> None:
    if name in INJECTORS:
        raise RuntimeError(f"Duplicate fault injector registration: {name}")
    INJECTORS[name] = injector


def _load_injectors() -> None:
    if INJECTORS:
        return
    from driftdungeon.faults import (  # noqa: F401
        duplicates,
        late_arrival,
        null_injection,
        schema,
        timezone,
    )


def fault_rng(seed: int, step: int, name: str) -> random.Random:
    """Derive a stable stream independent of Python's hash randomization."""
    digest = hashlib.sha256(f"{seed}:{step}:{name}".encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


def clone_states(states: list[RecordState]) -> list[RecordState]:
    return [
        RecordState(
            deep_copy(state.record), state.original_index, state.arrival_delay, state.record_id
        )
        for state in states
    ]


def deep_copy(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: deep_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [deep_copy(item) for item in value]
    return value


def unchanged(states: list[RecordState]) -> FaultResult:
    return FaultResult(clone_states(states))


def _injector(spec: FaultSpec) -> Injector:
    _load_injectors()
    return INJECTORS[spec.type](spec.options)


def _canonical(record: Record) -> bytes:
    return json.dumps(
        record, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _audit_result(before: list[RecordState], result: FaultResult) -> None:
    """Classify selected events by actual canonical record or position changes."""
    previous = {
        state.record_id: (position, _canonical(state.record))
        for position, state in enumerate(before)
    }
    after = {
        state.record_id: (position, _canonical(state.record))
        for position, state in enumerate(result.states)
    }
    for event in result.events:
        if event.outcome == "skipped":
            result.stats.skipped += 1
            continue
        changed = event.fault == "duplicate" or any(
            record_id in previous and record_id in after and previous[record_id] != after[record_id]
            for record_id in event._record_ids
        )
        event.outcome = "applied" if changed else "noop"
        if changed:
            result.stats.applied += 1
        else:
            result.stats.noop += 1
    result.stats.selected = len(result._selected_ids)
    result.stats.skipped += len(previous) - result.stats.selected


def _measure_changes(before: list[RecordState], result: FaultResult) -> None:
    """Count distinct original records whose value, position, or multiplicity changed."""
    original = {
        state.record_id: (position, _canonical(state.record))
        for position, state in enumerate(before)
    }
    affected: set[int] = set()
    for position, state in enumerate(result.states):
        if state.record_id not in original or original[state.record_id] != (
            position,
            _canonical(state.record),
        ):
            affected.add(state.original_index)
    result.stats.changed_records = len(affected)


def _reconcile_events(result: FaultResult) -> None:
    positions = {state.record_id: index for index, state in enumerate(result.states)}
    for event in result.events:
        # Duplicate events identify their source privately, but publish only copies.
        record_ids = event._record_ids[1:] if event.fault == "duplicate" else event._record_ids
        event.output_indexes = sorted(positions[record_id] for record_id in record_ids)


def _apply_one(spec: FaultSpec, states: list[RecordState], seed: int, step: int) -> FaultResult:
    before = clone_states(states)
    result = _injector(spec).apply(states, fault_rng(seed, step, spec.type), step)
    _audit_result(before, result)
    return result


def apply_fault(spec: FaultSpec, records: list[Record], seed: int, step: int = 0) -> FaultResult:
    """Apply one fault to JSON-object records, leaving the source untouched."""
    states = [RecordState(deep_copy(record), index) for index, record in enumerate(records)]
    result = _apply_one(spec, states, seed, step)
    _reconcile_events(result)
    _measure_changes(states, result)
    return result


def apply_faults(faults: list[FaultSpec], records: list[Record], seed: int) -> FaultResult:
    originals = [RecordState(deep_copy(record), index) for index, record in enumerate(records)]
    states = clone_states(originals)
    events: list[MutationEvent] = []
    selected_ids: list[int] = []
    stats = MutationStats()
    for step, spec in enumerate(faults):
        result = _apply_one(spec, states, seed, step)
        states = result.states
        events.extend(result.events)
        selected_ids.extend(result._selected_ids)
        for name in ("selected", "applied", "skipped", "noop", "failed"):
            setattr(stats, name, getattr(stats, name) + getattr(result.stats, name))
    result = FaultResult(states, events, stats, selected_ids)
    _reconcile_events(result)
    _measure_changes(originals, result)
    return result
