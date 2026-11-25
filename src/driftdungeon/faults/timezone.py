"""Convert timestamps between named IANA timezones."""

import random
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from driftdungeon.errors import DataError
from driftdungeon.faults import FaultResult, RecordState, clone_states, register_injector
from driftdungeon.models import MutationEvent, TimezoneShiftOptions
from driftdungeon.pointers import get_pointer, set_pointer


class TimezoneShiftInjector:
    def __init__(self, options: TimezoneShiftOptions) -> None:
        self.options = options
        self.source_zone = ZoneInfo(options.source_timezone)
        self.target_zone = ZoneInfo(options.target_timezone)

    def apply(self, states: list[RecordState], rng: random.Random, step: int) -> FaultResult:
        output = clone_states(states)
        events: list[MutationEvent] = []
        result = FaultResult(output, events)
        for state in output:
            if rng.random() >= self.options.probability:
                continue
            result.select(state)
            changed: dict[str, dict[str, str | bool]] = {}
            missing: list[str] = []
            for field in self.options.fields:
                try:
                    original = get_pointer(state.record, field)
                except DataError as exc:
                    if self.options.require_all_fields:
                        raise DataError(
                            f"record {state.original_index} field {field}: {exc}"
                        ) from exc
                    missing.append(field)
                    continue
                if not isinstance(original, str):
                    raise DataError(
                        f"record {state.original_index} field {field}: expected an ISO-8601 string"
                    )
                parsed = self._parse(original, state.original_index, field)
                source = (
                    parsed.replace(tzinfo=self.source_zone)
                    if parsed.tzinfo is None
                    else parsed.astimezone(self.source_zone)
                )
                target = source.astimezone(self.target_zone)
                value = self._format(original, target)
                set_pointer(state.record, field, value)
                changed[field] = {
                    "from_offset": original[-6:] if original[-6:-5] in {"+", "-"} else "naive",
                    "to_offset": value[-6:] if value[-6:-5] in {"+", "-"} else "naive",
                    "instant_changed": original != value,
                }
            if not changed:
                event = MutationEvent(
                    fault="timezone_shift",
                    step=step,
                    original_index=state.original_index,
                    outcome="skipped",
                    details={"reason": "optional_fields_missing", "fields": missing},
                )
            else:
                event = MutationEvent(
                    fault="timezone_shift",
                    step=step,
                    original_index=state.original_index,
                    details={
                        "changes": changed,
                        "source_timezone": self.options.source_timezone,
                        "target_timezone": self.options.target_timezone,
                    },
                )
            event._record_ids = [state.record_id]
            events.append(event)
        return result

    def _parse(self, value: str, index: int, field: str) -> datetime:
        try:
            normalized = value.removesuffix("Z") + "+00:00" if value.endswith("Z") else value
            return datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise DataError(
                f"record {index} field {field}: invalid ISO-8601 timestamp {value!r}: {exc}"
            ) from exc

    def _format(self, original: str, target: datetime) -> str:
        value = target.isoformat()
        if (
            self.options.output_format == "preserve"
            and original.endswith("Z")
            and target.utcoffset() == UTC.utcoffset(target)
        ):
            return value.removesuffix("+00:00") + "Z"
        return value


register_injector("timezone_shift", TimezoneShiftInjector)
