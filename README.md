# DriftDungeon

DriftDungeon is a deterministic chaos-engineering toolkit for data pipelines. It deliberately corrupts JSON-object records to test assumptions that ordinary pipeline tests miss: duplicates, late arrivals, timezone conversion, schema changes, and null values.

The MVP vertical slice is:

```text
clean JSONL -> baseline pipeline -> deterministic faults -> same pipeline
             -> same business assertions -> self-contained HTML + JSON report
```

## Architecture

```mermaid
flowchart LR
  A[Clean JSONL] --> B[Baseline runner]
  A --> C[Seeded fault chain]
  C --> D[Corrupted JSONL]
  C --> E[Mutation manifest]
  D --> F[Same pipeline]
  B --> G[JSON Pointer assertions]
  F --> G
  G --> H[Classification + HTML/JSON report]
```

- `models.py` contains strict Pydantic scenario and report models.
- `faults/` contains exactly five pure, deterministic injectors: `duplicate`, `late_arrival`, `timezone_shift`, `schema_mutation`, and `null_injection`.
- `corrupt.py` writes corrupted JSONL and an auditable manifest with original indexes and mutation details. Source input bytes are checked before and after.
- `runner.py` executes a user pipeline and evaluates assertions.
- `scenario_runner.py` compares clean and corrupted outcomes: `survived`, `vulnerable`, or `error` (a clean baseline is required).
- `report.py` renders a responsive report with inline CSS/JavaScript, paired assertion comparisons, a mutation ledger, and a portable JSON report. Light/dark themes, keyboard-accessible filters, and print styles are included; no external assets or JavaScript build are required.
- `kafka_adapter.py` provides optional bounded Kafka/Redpanda consumption with validation separate from broker access.

## Quickstart

Requires Python 3.11+.

```bash
python -m venv .venv
# Linux/macOS: .venv/bin/activate
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
python -m pip install -e ".[dev]"
driftdungeon demo --output-dir demo-output
```

The demo is expected to print `Classification: vulnerable` and exit **1**. That is a successful demonstration: the clean run passes, while the timezone-corrupted run fails the same daily-revenue assertions. Open `demo-output/report.html` in a browser; it has no external assets.

From a source checkout, the equivalent module command is:

```bash
python -m driftdungeon demo --output-dir demo-output
```

The demo uses Athens (`Europe/Athens`) timestamps and converts them to UTC. The naive example pipeline groups by the displayed local date rather than normalizing to UTC first, so a day-boundary event moves into December and changes daily revenue.

## Scenario reference

```yaml
name: revenue-experiment
seed: 42
input:
  path: input.jsonl       # relative to this YAML file
  format: jsonl
pipeline:
  command: "{python} pipeline.py {input} {output}"
  cwd: .                   # optional, relative to scenario
  timeout_seconds: 120
  termination_grace_seconds: 5 # 0 < grace <= 30 seconds
  shell: false             # safe default; use shell: true only when needed
faults:
  - type: duplicate
    options: {probability: 0.25, copies: 2}
  - type: late_arrival
    options: {probability: 0.5, delay_seconds: 300}
  - type: timezone_shift
    options:
      fields: [/event_time]
      source_timezone: Europe/Athens
      target_timezone: UTC
      probability: 1.0
      output_format: iso   # or preserve
  - type: schema_mutation
    options: {operation: rename, path: /amount, new_path: /total, probability: 0.5}
  - type: null_injection
    options: {fields: [/customer/id], probability: 0.2}
assertions:
  - name: expected revenue
    pointer: /daily_revenue/2025-01-01
    operator: eq            # eq, ne, lt, lte, gt, gte, contains, exists
    expected: 15.0
    tolerance: 0.000001
```

Commands must include both `{input}` and `{output}` placeholders. The optional `{python}` placeholder expands to the interpreter running DriftDungeon, avoiding a `python` versus `python3` platform assumption. The pipeline writes a UTF-8 JSON document to `{output}` and exits zero. JSON Pointer paths support nested objects, array indexes, and `~0`/`~1` escaping. `tolerance` is an absolute numeric tolerance for `eq`/`ne`.

### Fault options

| Fault | Required options | Optional options | Behavior |
|---|---|---|---|
| `duplicate` | none | `probability` 0–1 (default 1), `copies` ≥1 | Inserts deterministic copies immediately after each selected original; preserves originals and records original indexes/counts. |
| `late_arrival` | none | `probability`, `delay_seconds`, `delay_min_seconds` + `delay_max_seconds`, `arrival_field`, `record_indexes` | Adds logical delay metadata and stably sorts by delay. `event_time` is unchanged. Batch mode simulates arrival ordering, not wall-clock streaming delays; it never sleeps. |
| `timezone_shift` | `fields`, `source_timezone`, `target_timezone` | `probability`, `output_format`, `require_all_fields` | Parses ISO-8601 values, interprets naive values in the source zone, converts with `zoneinfo`/`tzdata`, and writes ISO timestamps. |
| `schema_mutation` | `operation`, `path` | `new_path` (rename), `value` (add), `probability` | Adds, removes, or renames nested fields using JSON Pointer. |
| `null_injection` | `fields` | `probability`, `require_all_fields` | Replaces selected existing fields with JSON null. |

`record_indexes` is an optional zero-based position selector useful for small, explicit late-arrival tests; normal scenarios should generally use the seeded probability selector. Only `late_arrival` supports this option.

The mutation manifest records `selected`, `applied`, `skipped`, `noop`, and `failed` record counts, plus distinct `changed_records`. Selected records include no-ops and optional-field skips. At least one actual value, position, or multiplicity change is required for a `survived` or `vulnerable` result. Zero effective changes produce `error` and CLI exit **2**, even when both pipeline runs pass. Genuine `survived` and `vulnerable` results use exit **0** and **1**, respectively.

## CLI

```bash
driftdungeon validate scenario.yaml
driftdungeon corrupt scenario.yaml --output corrupted.jsonl --manifest manifest.json
driftdungeon run scenario.yaml --output-dir experiment-output
driftdungeon demo --output-dir demo-output
# Preview one retained run, then explicitly confirm deletion:
driftdungeon clean <run-id> --output-dir experiment-output
driftdungeon clean <run-id> --output-dir experiment-output --yes
# Or select every retained run explicitly (stable reports are preserved):
driftdungeon clean --all-runs --output-dir experiment-output --yes
```

Exit codes: **0** = survived/validation/corruption success; **1** = vulnerable (corrupted assertion failure); **2** = configuration, pipeline, serialization, or report error. A clean baseline failure is always an error, never a survived result.

## Kafka / Redpanda

Install `driftdungeon[kafka]`. `KafkaOptions` and `client_config()` validate non-empty
bootstrap/topic values, SASL combinations, TLS paths, and local resource limits without
connecting; they do not pre-resolve hostnames or verify broker reachability. `read_topic()`
consumes a bounded JSON-object snapshot with record, byte, poll, and deadline limits. Empty
polls consume the poll budget and tombstones are skipped. Normal partition-EOF notifications
are not fatal; actual broker errors still raise. The consumer closes after parse errors and
normal exhaustion. Broker/client close latency is controlled by `confluent-kafka`.

The integration test is opt-in and requires a real broker plus existing JSON-object messages:

```bash
DRIFTDUNGEON_KAFKA_BOOTSTRAP=localhost:9092 DRIFTDUNGEON_KAFKA_TOPIC=events pytest -m integration
```

No unit test requires Docker, Kafka, internet access, or credentials. A broker was not assumed by the MVP test suite.

## Limitations and roadmap

- MVP input is JSONL records; pipeline output is a JSON document.
- Late arrival is a deterministic batch ordering simulation, not a streaming runtime.
- Schema operations target object fields; arbitrary JSON Patch and array insertion are not included.
- Kafka support is a small bounded consumer adapter, not a streaming orchestrator or delivery-guarantee framework.
- Pipeline commands execute local code supplied by the scenario; review scenarios before running them. `shell: true` is opt-in, not a sandbox boundary. Set `inherit_environment: false` under `pipeline` to reduce accidental environment-secret inheritance.
- Each experiment is stored under `runs/<run-id>/` in the selected output directory. Source and corrupted bytes are hash-checked after execution. The exact bounded JSON bytes parsed for assertions are SHA-256 hashed and rehashed before scenario completion and report publication; a changed or unreadable evaluated output invalidates the result rather than becoming successful evidence. Expected nonzero pipeline failures without parsed JSON remain ordinary pipeline failures.
- Treat generated artifacts as sensitive. Commands, paths, stdout/stderr, and pipeline JSON may contain PII or credentials. Mutation-event details avoid raw mutated field values, but autoescaping is not redaction. Review artifacts before sharing. Use `clean <run-id>` to preview deletion and `--yes` to confirm, or `clean --all-runs`; neither removes stable reports, source input, or preserved `.report-journal/` evidence. Filesystem deletion does not erase external backups.
- The supported artifact budgets are 1 GiB and 1 million JSONL records (including corrupted output), a 256 MiB pipeline JSON document, a 1 MiB scenario, and bounded retained log tails. In-memory fault composition is not large-data streaming.
- An OS-backed local lease serializes cooperating DriftDungeon publishers to a given output root. Publication stages both files, records their hashes in `.report-journal/<generation>/`, replaces JSON before HTML, and durably records `PREPARED`, `COMMITTED`, or `ROLLED_BACK`. A later publication recovers an interrupted transaction by committing a complete hash-matching new pair or restoring the old pair. Completed and failed recovery retain journal copies of both generations for diagnosis; unrecognized or corrupt evidence blocks recovery rather than being deleted. Directory fsync is used on POSIX and is best-effort on Windows. This is not an ACID filesystem transaction, protection from non-cooperating writers, or a guarantee against all power-loss scenarios.
- Timeouts use bounded tree cleanup. POSIX sends TERM to the isolated group, waits `termination_grace_seconds`, then KILLs it and filters Linux zombies. Windows uses a kill-on-close job, including for descendants after root exit, and verifies tracked identities. A cleanup failure is reported alongside the original timeout. POSIX descendants that deliberately escape their process group are outside this guarantee.

Roadmap (not part of this release): more file formats, richer assertion combinators, additional source/sink adapters, streaming fault scheduling, and experiment history.

## Development

```bash
ruff check .
ruff format --check .
pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the fault-injector extension recipe,
[architecture evidence](docs/architecture/architecture-audit.md),
[local artifact isolation ADR](docs/decisions/0001-local-artifact-isolation.md), and the
[P0 remediation record](docs/p0-remediation.md).
Licensed under Apache-2.0.
