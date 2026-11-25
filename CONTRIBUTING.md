# Contributing

## Add a fault injector

1. Add a strict Pydantic options model in `models.py` and register it in `FaultOptions`/`FaultSpec`.
2. Create `src/driftdungeon/faults/<name>.py` with an `apply(states, rng, step)` method. Work on copied `RecordState` values and return `FaultResult` plus `MutationEvent` entries containing original row indexes and metadata-only details. Attach affected internal `record_id` values to the event's `_record_ids`; `apply_faults` resolves final output positions and excludes this internal field from JSON.
3. Register the injector in the shared registry used by `apply_fault` and `apply_faults`; use the supplied seeded RNG, never global randomness or wall-clock sleeps.
4. Add focused tests for determinism, probability zero/one, nested JSON Pointers where applicable, source immutability, empty/single-record input, and fault ordering.
5. Document YAML options and limitations in `README.md`.

Run `ruff check .`, `ruff format --check .`, and `pytest -m 'not integration'` before submitting a change. On Windows without symlink privileges, the three link-specific cleanup tests explicitly skip; run their Linux equivalents as well. Keep modules small and do not hide pipeline or serialization errors. Architecture dependency rules and browser-JavaScript trust checks are enforced by `tests/test_architecture.py`. Do not add broker-dependent unit tests; use a fake consumer for adapter behavior and the opt-in integration marker for Kafka/Redpanda.

The hash-locked development environment is in `requirements-ci.txt`. Install it with `pip install -r requirements-ci.txt --no-deps -e .`. Regenerate it after reviewed dependency changes using `uv pip compile pyproject.toml --extra dev --extra kafka --generate-hashes --universal --output-file requirements-ci.txt`. CI also runs `pip-audit`, builds the distribution, and smoke-tests the wheel.

Read the [architecture design brief](docs/architecture/design-brief.md), [compliance evidence](docs/architecture/compliance-report.md), and [local artifact isolation ADR](docs/decisions/0001-local-artifact-isolation.md). Scenarios are trusted executable configuration, not an untrusted-code sandbox. Commands, logs, output JSON, and paths may be sensitive; inspect them before sharing reports. Do not commit credentials or real datasets.
