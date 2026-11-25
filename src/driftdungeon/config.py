"""YAML scenario loading with path-aware validation errors."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from driftdungeon.artifact_io import read_text_bounded
from driftdungeon.errors import ConfigurationError, DataError
from driftdungeon.models import Scenario

MAX_SCENARIO_BYTES = 1024 * 1024
FAULT_TYPES = {"duplicate", "late_arrival", "timezone_shift", "schema_mutation", "null_injection"}


def load_scenario(path: str | Path) -> Scenario:
    scenario_path = Path(path).expanduser().resolve()
    try:
        raw = yaml.safe_load(read_text_bounded(scenario_path, MAX_SCENARIO_BYTES, label="Scenario"))
    except DataError as exc:
        raise ConfigurationError(f"Cannot read scenario {scenario_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Invalid YAML in {scenario_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Scenario {scenario_path} must contain a YAML mapping")
    raw["base_dir"] = scenario_path.parent
    raw["source_path"] = scenario_path
    faults = raw.get("faults", [])
    if isinstance(faults, list):
        for fault in faults:
            if isinstance(fault, dict) and fault.get("type") not in FAULT_TYPES:
                raise ConfigurationError(f"Unsupported fault {fault.get('type')!r}")
    try:
        return Scenario.model_validate(raw, strict=True)
    except ValidationError as exc:
        raise ConfigurationError(f"Invalid scenario {scenario_path}:\n{exc}") from exc


def dump_json(model: Any) -> str:
    """Serialize Pydantic models in their portable JSON form."""
    return model.model_dump_json(indent=2) + "\n"
