import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from driftdungeon.config import load_scenario
from driftdungeon.models import (
    AssertionSpec,
    DuplicateOptions,
    KafkaOptions,
    LateArrivalOptions,
    NullInjectionOptions,
    Scenario,
    SchemaMutationOptions,
    TimezoneShiftOptions,
)


def test_duplicate_options_reject_invalid_probability() -> None:
    with pytest.raises(ValidationError, match="probability"):
        DuplicateOptions(probability=1.1)


def test_late_arrival_rejects_negative_delay() -> None:
    with pytest.raises(ValidationError, match="delay_seconds"):
        LateArrivalOptions(delay_seconds=-1)


def test_timezone_options_validate_zones_and_paths() -> None:
    with pytest.raises(ValidationError, match="source_timezone"):
        TimezoneShiftOptions(
            fields=["/event_time"], source_timezone="Mars/Olympus", target_timezone="UTC"
        )
    with pytest.raises(ValidationError, match="relative JSON Pointer"):
        TimezoneShiftOptions(fields=["event_time"], source_timezone="UTC", target_timezone="UTC")


def test_schema_operation_is_strictly_validated() -> None:
    with pytest.raises(ValidationError):
        SchemaMutationOptions(operation="explode", path="/total")


def test_null_options_require_json_pointer() -> None:
    with pytest.raises(ValidationError, match="relative JSON Pointer"):
        NullInjectionOptions(fields=["total"])


def test_assertions_validate_operator_and_tolerance() -> None:
    with pytest.raises(ValidationError):
        AssertionSpec(pointer="/revenue", operator="approximately", expected=10)
    with pytest.raises(ValidationError, match="tolerance"):
        AssertionSpec(pointer="/revenue", operator="eq", expected=10, tolerance=-1)


def test_kafka_options_validate_without_connecting() -> None:
    options = KafkaOptions(bootstrap_servers="localhost:9092", topic="events")
    assert options.group_id == "driftdungeon"
    with pytest.raises(ValidationError, match="topic"):
        KafkaOptions(bootstrap_servers="localhost:9092", topic="")
    with pytest.raises(ValidationError, match="bootstrap_servers"):
        KafkaOptions(bootstrap_servers="", topic="events")


def test_scenario_requires_faults_and_assertions() -> None:
    with pytest.raises(ValidationError):
        Scenario.model_validate(
            {
                "name": "empty",
                "seed": 1,
                "input": {"path": "input.jsonl"},
                "pipeline": {"command": "python pipeline.py {input} {output}"},
                "faults": [],
                "assertions": [],
            }
        )


def test_load_scenario_resolves_paths_and_command(tmp_path: Path) -> None:
    (tmp_path / "pipeline.py").write_text("# test pipeline\n", encoding="utf-8")
    (tmp_path / "scenario.yaml").write_text(
        """
name: demo
seed: 42
input:
  path: input.jsonl
pipeline:
  command: python pipeline.py {input} {output}
faults:
  - type: duplicate
    options: {probability: 1.0, copies: 1}
assertions:
  - name: row count
    pointer: /count
    operator: eq
    expected: 2
""",
        encoding="utf-8",
    )
    scenario = load_scenario(tmp_path / "scenario.yaml")
    assert scenario.base_dir == tmp_path
    assert scenario.input.path == (tmp_path / "input.jsonl").resolve()
    assert scenario.pipeline.command.startswith("python")
    assert scenario.faults[0].type == "duplicate"


def test_python_placeholder_is_strict_and_resolves_to_current_interpreter(tmp_path: Path) -> None:
    from driftdungeon.runner import _arguments

    spec = Scenario.model_validate(
        {
            "name": "portable",
            "seed": 42,
            "input": {"path": "input.jsonl"},
            "pipeline": {"command": "{python} pipeline.py {input} {output}"},
            "faults": [{"type": "duplicate", "options": {}}],
            "assertions": [{"pointer": "/count", "operator": "eq", "expected": 1}],
            "base_dir": tmp_path,
        },
        strict=True,
    ).pipeline
    arguments = _arguments(spec.command, tmp_path / "input.jsonl", tmp_path / "output.json")
    assert arguments[0] == sys.executable
    assert arguments[2:] == [str(tmp_path / "input.jsonl"), str(tmp_path / "output.json")]


def test_invalid_quoted_command_is_a_configuration_error(tmp_path: Path) -> None:
    (tmp_path / "input.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
    (tmp_path / "bad-command.yaml").write_text(
        """
name: bad-command
seed: 1
input: {path: input.jsonl}
pipeline: {command: 'python "unterminated {input} {output}'}
faults: [{type: duplicate, options: {}}]
assertions: [{pointer: /x, operator: eq, expected: 1}]
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="pipeline command"):
        load_scenario(tmp_path / "bad-command.yaml")


def test_unknown_fault_type_has_context(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(
        """
name: bad
seed: 1
input: {path: input.jsonl}
pipeline: {command: "python x.py {input} {output}"}
faults: [{type: meteor, options: {}}]
assertions: [{pointer: /x, operator: eq, expected: 1}]
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as caught:
        load_scenario(path)
    assert "Unsupported fault 'meteor'" in str(caught.value)
