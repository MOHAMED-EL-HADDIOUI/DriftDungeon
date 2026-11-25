"""Replace selected fields with JSON null and retain only metadata evidence."""

import hashlib
import random

from pydantic import TypeAdapter

from driftdungeon.errors import DataError
from driftdungeon.faults import FaultResult, RecordState, clone_states, register_injector
from driftdungeon.models import MutationEvent, NullInjectionOptions
from driftdungeon.pointers import MISSING, get_pointer, set_pointer


class NullInjectionInjector:
    def __init__(self, options: NullInjectionOptions) -> None:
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
                fields = [
                    field
                    for field in self.options.fields
                    if get_pointer(state.record, field, MISSING) is not MISSING
                ]
                if self.options.require_all_fields and len(fields) != len(self.options.fields):
                    raise DataError("one or more required fields do not exist")
                previous_values = {
                    field: {
                        "type": type(value).__name__,
                        "sha256": hashlib.sha256(TypeAdapter(object).dump_json(value)).hexdigest(),
                    }
                    for field in fields
                    for value in [get_pointer(state.record, field)]
                }
                for field in fields:
                    set_pointer(state.record, field, None)
            except DataError as exc:
                raise DataError(f"record {state.original_index} null injection: {exc}") from exc
            if not fields:
                event = MutationEvent(
                    fault="null_injection",
                    step=step,
                    original_index=state.original_index,
                    outcome="skipped",
                    details={"reason": "optional_fields_missing", "fields": self.options.fields},
                )
                event._record_ids = [state.record_id]
                events.append(event)
                continue
            event = MutationEvent(
                fault="null_injection",
                step=step,
                original_index=state.original_index,
                details={"fields": fields, "previous_values": previous_values},
            )
            event._record_ids = [state.record_id]
            events.append(event)
        return result


register_injector("null_injection", NullInjectionInjector)
