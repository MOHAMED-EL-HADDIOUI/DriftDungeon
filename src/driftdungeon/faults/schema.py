"""Add, remove, and rename record fields through JSON Pointers."""

import random

from driftdungeon.errors import DataError
from driftdungeon.faults import FaultResult, RecordState, clone_states, deep_copy, register_injector
from driftdungeon.models import MutationEvent, SchemaMutationOptions
from driftdungeon.pointers import remove_pointer, set_pointer


class SchemaMutationInjector:
    def __init__(self, options: SchemaMutationOptions) -> None:
        self.options = options

    def apply(self, states: list[RecordState], rng: random.Random, step: int) -> FaultResult:
        output = clone_states(states)
        events: list[MutationEvent] = []
        result = FaultResult(output, events)
        for state in output:
            if rng.random() >= self.options.probability:
                continue
            result.select(state)
            try:
                if self.options.operation == "rename":
                    assert self.options.new_path is not None
                    value = remove_pointer(state.record, self.options.path)
                    set_pointer(state.record, self.options.new_path, value)
                    detail = {"from": self.options.path, "to": self.options.new_path}
                elif self.options.operation == "remove":
                    value = remove_pointer(state.record, self.options.path)
                    detail = {"path": self.options.path, "removed_value_type": type(value).__name__}
                else:
                    set_pointer(state.record, self.options.path, deep_copy(self.options.value))
                    detail = {
                        "path": self.options.path,
                        "added_value_type": type(self.options.value).__name__,
                    }
            except DataError as exc:
                raise DataError(f"record {state.original_index} schema mutation: {exc}") from exc
            event = MutationEvent(
                fault="schema_mutation",
                step=step,
                original_index=state.original_index,
                details={"operation": self.options.operation, **detail},
            )
            event._record_ids = [state.record_id]
            events.append(event)
        return result


register_injector("schema_mutation", SchemaMutationInjector)
