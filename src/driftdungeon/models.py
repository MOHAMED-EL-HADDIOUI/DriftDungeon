"""Strict Pydantic models for scenarios, mutations, and reports."""

from __future__ import annotations

import json
import re
import shlex
import string
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

Record = dict[str, Any]
YamlPath = Annotated[
    Path, BeforeValidator(lambda value: Path(value) if isinstance(value, str) else value)
]
JsonScalar = str | int | float | bool | None


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def validate_pointer(pointer: str) -> str:
    if not pointer.startswith("/"):
        raise ValueError("must be a relative JSON Pointer beginning with '/'")
    try:
        json.dumps(pointer)
    except (TypeError, ValueError) as exc:  # pragma: no cover - str is always serializable
        raise ValueError("invalid JSON Pointer") from exc
    return pointer


def validate_zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown IANA timezone {name!r}") from exc
    return name


class DuplicateOptions(StrictModel):
    probability: float = Field(default=1.0, ge=0.0, le=1.0)
    copies: int = Field(default=1, ge=1, le=100)


class LateArrivalOptions(StrictModel):
    probability: float = Field(default=1.0, ge=0.0, le=1.0)
    delay_seconds: Annotated[int, Field(ge=0, le=31_536_000)] = 60
    delay_min_seconds: Annotated[int, Field(ge=0, le=31_536_000)] | None = None
    delay_max_seconds: Annotated[int, Field(ge=0, le=31_536_000)] | None = None
    arrival_field: str = "_drift_arrival_delay_seconds"
    record_indexes: list[int] | None = None

    @model_validator(mode="after")
    def validate_delay_range(self) -> Self:
        if (self.delay_min_seconds is None) != (self.delay_max_seconds is None):
            raise ValueError("delay_min_seconds and delay_max_seconds must be supplied together")
        if (
            self.delay_min_seconds is not None
            and self.delay_max_seconds is not None
            and self.delay_min_seconds > self.delay_max_seconds
        ):
            raise ValueError("delay_min_seconds must not exceed delay_max_seconds")
        return self


class TimezoneShiftOptions(StrictModel):
    fields: list[str] = Field(min_length=1)
    source_timezone: str
    target_timezone: str
    probability: float = Field(default=1.0, ge=0.0, le=1.0)
    output_format: Literal["preserve", "iso"] = "preserve"
    require_all_fields: bool = True

    @field_validator("fields")
    @classmethod
    def validate_fields(cls, fields: list[str]) -> list[str]:
        for field in fields:
            validate_pointer(field)
        return fields

    @field_validator("source_timezone", "target_timezone")
    @classmethod
    def validate_timezones(cls, zone: str) -> str:
        return validate_zone(zone)


class SchemaMutationOptions(StrictModel):
    operation: Literal["rename", "remove", "add"]
    path: str
    new_path: str | None = None
    value: Any = None
    probability: float = Field(default=1.0, ge=0.0, le=1.0)

    @field_validator("path", "new_path")
    @classmethod
    def validate_paths(cls, path: str | None) -> str | None:
        if path is not None:
            validate_pointer(path)
        return path

    @model_validator(mode="after")
    def validate_operation_options(self) -> Self:
        if self.operation == "rename" and self.new_path is None:
            raise ValueError("new_path is required for rename")
        if self.operation != "rename" and self.new_path is not None:
            raise ValueError("new_path is only valid for rename")
        if self.operation == "add" and self.path == "/":
            raise ValueError("cannot replace the whole record with add")
        return self


class NullInjectionOptions(StrictModel):
    fields: list[str] = Field(min_length=1)
    probability: float = Field(default=1.0, ge=0.0, le=1.0)
    require_all_fields: bool = True

    @field_validator("fields")
    @classmethod
    def validate_fields(cls, fields: list[str]) -> list[str]:
        for field in fields:
            validate_pointer(field)
        return fields


FaultOptions = (
    DuplicateOptions
    | LateArrivalOptions
    | TimezoneShiftOptions
    | SchemaMutationOptions
    | NullInjectionOptions
)


class FaultSpec(StrictModel):
    type: Literal[
        "duplicate", "late_arrival", "timezone_shift", "schema_mutation", "null_injection"
    ]
    options: FaultOptions

    @model_validator(mode="after")
    def validate_matching_options(self) -> Self:
        expected = {
            "duplicate": DuplicateOptions,
            "late_arrival": LateArrivalOptions,
            "timezone_shift": TimezoneShiftOptions,
            "schema_mutation": SchemaMutationOptions,
            "null_injection": NullInjectionOptions,
        }[self.type]
        if not isinstance(self.options, expected):
            raise ValueError(f"options do not match fault type {self.type!r}")
        return self


class InputSpec(StrictModel):
    path: YamlPath
    format: Literal["jsonl"] = "jsonl"


class PipelineSpec(StrictModel):
    command: str = Field(min_length=1)
    timeout_seconds: float = Field(default=120.0, gt=0, le=3600)
    termination_grace_seconds: float = Field(default=5.0, gt=0, le=30)
    cwd: YamlPath | None = None
    shell: bool = False
    inherit_environment: bool = True

    @model_validator(mode="after")
    def validate_placeholders(self) -> Self:
        try:
            fields = [
                field_name
                for _, field_name, _, _ in string.Formatter().parse(self.command)
                if field_name is not None
            ]
        except ValueError as exc:
            raise ValueError(f"invalid pipeline command placeholders: {exc}") from exc
        if any(field not in {"python", "input", "output"} for field in fields):
            raise ValueError(
                "pipeline command placeholders must be {python}, {input}, and {output}"
            )
        if not {"input", "output"}.issubset(fields):
            raise ValueError("pipeline command must contain {input} and {output} placeholders")
        if not self.shell:
            try:
                shlex.split(self.command, posix=True)
            except ValueError as exc:
                raise ValueError(f"invalid pipeline command quoting: {exc}") from exc
        return self


class AssertionSpec(StrictModel):
    name: str | None = None
    pointer: str
    operator: Literal["eq", "ne", "lt", "lte", "gt", "gte", "contains", "exists"] = "eq"
    expected: Any = None
    tolerance: Annotated[float, Field(ge=0.0)] | None = None

    @field_validator("pointer")
    @classmethod
    def validate_assertion_pointer(cls, pointer: str) -> str:
        return validate_pointer(pointer)

    @model_validator(mode="after")
    def validate_tolerance(self) -> Self:
        if self.tolerance is not None and self.operator not in {"eq", "ne"}:
            raise ValueError("tolerance is only supported with eq or ne")
        if self.operator == "exists" and not isinstance(self.expected, bool):
            raise ValueError("exists assertions require a boolean expected value")
        return self


class KafkaOptions(StrictModel):
    bootstrap_servers: str = Field(min_length=1)
    topic: str = Field(min_length=1)
    group_id: str = Field(default="driftdungeon", min_length=1)
    security_protocol: Literal["PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"] = "PLAINTEXT"
    sasl_mechanism: str | None = None
    sasl_username: str | None = None
    sasl_password: str | None = None
    ssl_ca_location: YamlPath | None = None
    poll_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    max_polls: int = Field(default=10_000, ge=1, le=10_000)
    max_message_bytes: int = Field(default=1024 * 1024, ge=1, le=16 * 1024 * 1024)
    snapshot_deadline_seconds: float = Field(default=300.0, gt=0, le=3600)

    @model_validator(mode="after")
    def validate_sasl(self) -> Self:
        sasl = self.security_protocol.startswith("SASL_")
        credentials = [self.sasl_mechanism, self.sasl_username, self.sasl_password]
        if sasl and not all(credentials):
            raise ValueError(
                "SASL protocols require sasl_mechanism, sasl_username, and sasl_password"
            )
        if not sasl and any(credentials):
            raise ValueError("SASL options require a SASL security protocol")
        if re.search(r"[\r\n]", self.bootstrap_servers):
            raise ValueError("bootstrap_servers cannot contain newlines")
        return self


class Scenario(StrictModel):
    name: str = Field(min_length=1)
    seed: int = Field(ge=0, le=2**63 - 1)
    input: InputSpec
    pipeline: PipelineSpec
    faults: list[FaultSpec] = Field(min_length=1, max_length=100)
    assertions: list[AssertionSpec] = Field(min_length=1, max_length=1000)
    base_dir: YamlPath = Field(default_factory=Path.cwd, exclude=True)
    source_path: YamlPath | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def resolve_paths(self) -> Self:
        if not self.input.path.is_absolute():
            self.input.path = (self.base_dir / self.input.path).resolve()
        if self.pipeline.cwd is not None and not self.pipeline.cwd.is_absolute():
            self.pipeline.cwd = (self.base_dir / self.pipeline.cwd).resolve()
        return self


class MutationEvent(StrictModel):
    model_config = ConfigDict(extra="forbid")
    fault: str
    step: int = Field(ge=0)
    original_index: int = Field(ge=0)
    output_indexes: list[int] = Field(default_factory=list)
    outcome: Literal["applied", "skipped", "noop"] = "applied"
    details: dict[str, Any] = Field(default_factory=dict)
    _record_ids: list[int] = PrivateAttr(default_factory=list)


class MutationStats(StrictModel):
    """Per-record fault attempts for a completed mutation chain."""

    selected: int = Field(default=0, ge=0)
    applied: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    noop: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    changed_records: int = Field(default=0, ge=0)


class MutationManifest(StrictModel):
    scenario: str
    seed: int
    input_sha256: str
    output_sha256: str
    source_record_count: int = Field(ge=0)
    output_record_count: int = Field(ge=0)
    faults: list[dict[str, Any]]
    events: list[MutationEvent]
    stats: MutationStats = Field(default_factory=MutationStats)
    source_immutable: bool = True


class AssertionResult(StrictModel):
    name: str
    pointer: str
    operator: str
    expected: Any = None
    actual: Any = None
    tolerance: float | None = None
    passed: bool
    detail: str
    error: str | None = None


class PipelineResult(StrictModel):
    status: Literal["passed", "failed", "error"]
    returncode: int
    command: str
    duration_seconds: float = Field(ge=0)
    stdout: str = ""
    stderr: str = ""
    output_path: Path | None = None
    output_sha256: str | None = None
    final_output_sha256: str | None = None
    output: Any = None
    assertions: list[AssertionResult] = Field(default_factory=list)
    error: str | None = None


class RunReport(StrictModel):
    schema_version: Literal[1] = 1
    tool_version: str
    scenario: str
    scenario_path: str | None = None
    seed: int
    generated_at: str
    input_path: str
    input_sha256: str
    corrupted_path: str | None = None
    corrupted_sha256: str | None = None
    manifest_path: str | None = None
    mutation_stats: MutationStats | None = None
    classification: Literal["baseline", "survived", "vulnerable", "error"]
    baseline: PipelineResult
    corrupted: PipelineResult | None = None
    explanation: str
