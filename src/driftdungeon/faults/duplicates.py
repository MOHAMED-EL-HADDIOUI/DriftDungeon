"""Deterministic duplicate injection."""

import random

from driftdungeon.faults import (
    FaultResult,
    RecordState,
    clone_states,
    deep_copy,
    register_injector,
)
from driftdungeon.models import DuplicateOptions, MutationEvent


class DuplicateInjector:
    def __init__(self, options: DuplicateOptions) -> None:
        self.options = options

    def apply(self, states: list[RecordState], rng: random.Random, step: int) -> FaultResult:
        output: list[RecordState] = []
        events: list[MutationEvent] = []
        result = FaultResult(output, events)
        for state in clone_states(states):
            if rng.random() >= self.options.probability:
                output.append(state)
                continue
            copies = [
                RecordState(deep_copy(state.record), state.original_index, state.arrival_delay)
                for _ in range(self.options.copies)
            ]
            copies = clone_states(copies)
            result.select(state)
            output.append(state)
            indexes = list(range(len(output), len(output) + len(copies)))
            output.extend(copies)
            if copies:
                event = MutationEvent(
                    fault="duplicate",
                    step=step,
                    original_index=state.original_index,
                    output_indexes=indexes,
                    details={"duplicate_count": len(copies), "inserted_after": "original"},
                )
                event._record_ids = [state.record_id, *(copy.record_id for copy in copies)]
                events.append(event)
        return result


register_injector("duplicate", DuplicateInjector)
