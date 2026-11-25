"""Simulate arrival ordering with logical delays; never sleeps.

This batch injector changes only arrival metadata and record ordering. It does
not simulate wall-clock streaming behavior or modify ``event_time``.
"""

import random

from driftdungeon.faults import FaultResult, RecordState, clone_states, register_injector
from driftdungeon.models import LateArrivalOptions, MutationEvent


class LateArrivalInjector:
    def __init__(self, options: LateArrivalOptions) -> None:
        self.options = options

    def apply(self, states: list[RecordState], rng: random.Random, step: int) -> FaultResult:
        output = clone_states(states)
        events: list[MutationEvent] = []
        minimum = self.options.delay_min_seconds
        maximum = self.options.delay_max_seconds
        result = FaultResult(output, events)
        for position, state in enumerate(output):
            if self.options.record_indexes is not None:
                selected = position in self.options.record_indexes
            else:
                selected = rng.random() < self.options.probability
            if not selected:
                continue
            result.select(state)
            if self.options.record_indexes is not None:
                delay = self.options.delay_seconds
            elif minimum is not None and maximum is not None:
                delay = rng.randint(minimum, maximum)
            else:
                delay = self.options.delay_seconds
            state.arrival_delay = delay
            state.record[self.options.arrival_field] = delay
            event = MutationEvent(
                fault="late_arrival",
                step=step,
                original_index=state.original_index,
                output_indexes=[position],
                details={
                    "arrival_delay_seconds": delay,
                    "arrival_field": self.options.arrival_field,
                    "event_time_unchanged": True,
                    "simulated": True,
                },
            )
            event._record_ids = [state.record_id]
            events.append(event)
        # Stable ordering by logical delay: undelayed records have rank zero.
        output.sort(key=lambda state: state.arrival_delay)
        positions = {state.record_id: index for index, state in enumerate(output)}
        for event in events:
            event.output_indexes = [positions[event._record_ids[0]]]
        return result


register_injector("late_arrival", LateArrivalInjector)
