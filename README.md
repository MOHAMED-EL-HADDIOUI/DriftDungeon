<div align="center">

  <h1>DriftDungeon</h1>
  <p><strong>Break the assumptions. Measure what survives.</strong></p>
  <p>A deterministic chaos-engineering toolkit for testing data pipelines against realistic record-level faults.</p>

  [![CI](https://github.com/MOHAMED-EL-HADDIOUI/DriftDungeon/actions/workflows/ci.yml/badge.svg)](https://github.com/MOHAMED-EL-HADDIOUI/DriftDungeon/actions/workflows/ci.yml)
  ![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
  ![Pytest](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
  ![Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)

  **Seeded faults** · **JSONL pipelines** · **Evidence manifests** · **Offline HTML + JSON reports**

</div>

---

## Your pipeline passed the happy path. What happens when the data gets weird?

Production data rarely arrives in the neat shape used by a unit-test fixture. Records get duplicated. Events arrive late. Timezones cross date boundaries. Schemas change. Fields that were always populated suddenly become null.

**DriftDungeon tests those assumptions deliberately.** It runs a clean baseline, applies a deterministic chain of data faults, runs the same pipeline again, and evaluates the same business assertions against both outcomes.

It is a local experiment runner — not a hosted service, a streaming orchestrator, or a production data platform.

## A controlled experiment, not random chaos

    Clean JSONL
        |
        +--------------------------+
        |                          |
        v                          v
    Baseline pipeline        Seeded fault chain
        |                          |
        v                          v
    Baseline output          Corrupted JSONL
        |                    + mutation manifest
        |                          |
        |                          v
        |                    Same pipeline
        |                          |
        +------------+-------------+
                     v
             Same business assertions
                     |
                     v
          Compare + classify + report
                     |
             +-------+-------+
             |       |       |
             v       v       v
          survived vulnerable error
                     |
                     v
             HTML + JSON evidence

The same pipeline command and assertions are used for the clean and corrupted data. A clean baseline must pass before a resilience result can be reported.

## Five deterministic fault injectors

| Fault | What it simulates | Example |
| --- | --- | --- |
| **duplicate** | Repeated source records | A source event is delivered more than once. |
| **late_arrival** | Delayed arrival order | A prior-day event appears after later events. |
| **timezone_shift** | Timestamp interpretation and conversion errors | Local timestamps cross a UTC day boundary. |
| **schema_mutation** | Structural changes to JSON objects | A field is renamed, removed, or added. |
| **null_injection** | Missing values in previously populated fields | A customer ID or amount becomes null. |

Each fault is seeded and configured in the scenario file. The mutation manifest records selection, application, skips, no-ops, failures, changed records, original indexes, and mutation provenance.

**A selected record is not automatically a changed record.** An experiment cannot be classified as survived or vulnerable unless at least one effective mutation occurred. Zero effective changes are classified as an error/inconclusive run.

## See the difference

The included demo focuses on a timezone boundary. It converts Athens timestamps to UTC, then compares daily-revenue assertions against a deliberately naive pipeline that groups by displayed local date.

Run:

    driftdungeon demo --output-dir demo-output

The demo is expected to print:

    Classification: vulnerable

It intentionally exits with code **1** because the corrupted run violates the same assertions that the clean baseline passed. That is a successful demonstration, not a failed installation.

Open demo-output/report.html in a browser. The report is self-contained: CSS and JavaScript are embedded, so it can be inspected offline without external assets.

## Quickstart

### Requirements

- Python 3.11 or later.
- pip.
- Optional: Docker and Kafka/Redpanda for the bounded broker adapter.

### Install from source

    git clone https://github.com/MOHAMED-EL-HADDIOUI/DriftDungeon.git
    cd DriftDungeon

    python -m venv .venv
    # Linux/macOS:
    source .venv/bin/activate
    # Windows PowerShell:
    # .venv\Scripts\Activate.ps1

    python -m pip install -e ".[dev]"

### Validate, corrupt, and run

    # Validate the scenario and fault options without running a pipeline
    driftdungeon validate examples/timezone-demo/scenario.yaml

    # Generate corrupted JSONL and a separate mutation manifest
    driftdungeon corrupt examples/timezone-demo/scenario.yaml \
      --output corrupted.jsonl \
      --manifest mutation-manifest.json

    # Run the clean baseline, inject faults, run the same pipeline, and report
    driftdungeon run examples/timezone-demo/scenario.yaml \
      --output-dir experiment-output

## Write a scenario

A scenario is a YAML file describing the input, pipeline command, deterministic seed, fault chain, and JSON Pointer assertions.

    name: revenue-experiment
    seed: 42

    input:
      path: input.jsonl
      format: jsonl

    pipeline:
      command: "{python} pipeline.py {input} {output}"
      cwd: .
      timeout_seconds: 120
      termination_grace_seconds: 5
      shell: false
      inherit_environment: false

    faults:
      - type: duplicate
        options:
          probability: 0.25
          copies: 2

      - type: late_arrival
        options:
          probability: 0.5
          delay_seconds: 300

      - type: timezone_shift
        options:
          fields: [/event_time]
          source_timezone: Europe/Athens
          target_timezone: UTC
          probability: 1.0
          output_format: iso

      - type: schema_mutation
        options:
          operation: rename
          path: /amount
          new_path: /total
          probability: 0.5

      - type: null_injection
        options:
          fields: [/customer/id]
          probability: 0.2

    assertions:
      - name: expected revenue
        pointer: /daily_revenue/2025-01-01
        operator: eq
        expected: 15.0
        tolerance: 0.000001

### Pipeline contract

- Input is JSONL: one JSON object per line.
- The pipeline writes a UTF-8 JSON document to the required output path.
- The command must contain both {input} and {output} placeholders.
- The optional {python} placeholder resolves to the interpreter running DriftDungeon.
- Pipeline commands run with shell disabled by default. Set shell true only when the scenario genuinely requires it.
- Pipeline working directory, timeout, termination grace, and environment inheritance are explicit scenario options.
- Assertions use JSON Pointer paths, supporting nested objects, array indexes, and escaped pointer segments.
- Numeric tolerance is absolute and is supported for equality / inequality assertions.

The scenario model is strict: unknown fields, invalid fault options, invalid timezones, and malformed placeholders are rejected before the pipeline runs.

## Outcomes and exit codes

| Classification | Meaning | CLI exit |
| --- | --- | ---: |
| **survived** | The clean baseline passed and the effectively corrupted run also passed the assertions. | 0 |
| **vulnerable** | The clean baseline passed, but the effectively corrupted run failed the assertions. | 1 |
| **error** | The baseline failed, execution/reporting failed, or the experiment did not produce valid effective-mutation evidence. | 2 |

A failed clean baseline is always an error, never a survived result. This prevents a broken pipeline from being reported as resilient simply because both runs failed.

## Reports and evidence integrity

Each experiment produces:

- **report.html** — responsive, offline-readable report with paired assertion comparisons, mutation ledger, filters, light/dark themes, keyboard-accessible controls, and print styles.
- **report.json** — portable, typed JSON representation of the run.
- **Run artifacts** — clean snapshot, corrupted data, pipeline outputs, logs, scenario details, and mutation manifest under a unique run directory.

The implementation adds integrity checks around the experiment and its published evidence:

- Source input bytes are checked before and after corruption.
- Mutation manifests bind the scenario, seed, and input/output hashes.
- The exact bounded output bytes evaluated by assertions are hashed and rechecked before result publication.
- A result with no effective mutation or invalid evidence cannot be published as survived/vulnerable.
- Report publication uses a local output-root lease, staging, hash-journaled generations, and recovery logic for interrupted writes.

This is designed to make accidental evidence drift visible. It is not an ACID filesystem transaction, a distributed lock, or a guarantee against non-cooperating writers and every power-loss scenario.

## Optional Kafka / Redpanda snapshot adapter

Install the optional dependency:

    python -m pip install -e ".[kafka]"

DriftDungeon can consume a **bounded snapshot** of JSON-object messages from a Kafka/Redpanda topic, then pass the records into the local experiment workflow.

The adapter validates broker settings and bounds record count, message size, poll count, and snapshot deadline. It is not a continuous streaming consumer, an exactly-once processing framework, or a streaming fault scheduler.

An integration test requires a real broker and is opt-in:

    DRIFTDUNGEON_KAFKA_BOOTSTRAP=localhost:9092 \
    DRIFTDUNGEON_KAFKA_TOPIC=events \
    pytest -m integration

No unit test requires Docker, Kafka, internet access, or broker credentials.

## CLI reference

    driftdungeon validate scenario.yaml
    driftdungeon corrupt scenario.yaml --output corrupted.jsonl --manifest manifest.json
    driftdungeon run scenario.yaml --output-dir experiment-output
    driftdungeon demo --output-dir demo-output

    # Preview retained runs (does not delete)
    driftdungeon clean RUN_ID --output-dir experiment-output

    # Explicitly confirm deletion of one run
    driftdungeon clean RUN_ID --output-dir experiment-output --yes

    # Explicitly select all retained runs
    driftdungeon clean --all-runs --output-dir experiment-output --yes

The clean command previews by default and requires an explicit confirmation flag before deleting selected run artifacts. Stable report files and source input are preserved.

## Architecture

DriftDungeon is intentionally a **local CLI application**. It has no HTTP controllers, frontend/API boundary, application database, ORM, account system, tenant model, or service deployment.

The codebase separates:

| Responsibility | Modules |
| --- | --- |
| Presentation | CLI, report presenter, HTML templates, report publication |
| Experiment services | Scenario runner, corruption, assertions, JSON Pointer helpers, five injectors |
| Process integration | Pipeline runner, output integrity, bounded process control |
| Artifact access | Filesystem, JSONL/JSON/YAML codecs, lifecycle management |
| External adapter | Optional bounded Kafka/Redpanda snapshot consumer |
| Domain | Strict Pydantic scenario, mutation, and report models |

The dependency direction is enforced with AST-based architecture tests. See [the architecture audit](docs/architecture/architecture-audit.md), [compliance matrix](docs/architecture/architecture-compliance-matrix.md), and [ADR-001](docs/decisions/0001-local-artifact-isolation.md).

## Safety and operational limits

- **Not a sandbox:** scenario-selected pipeline commands execute local code. Review scenario files and pipeline scripts before running them.
- **Environment inheritance:** pipeline environment inheritance is configurable. Set inherit_environment false when the pipeline does not need the caller's environment variables.
- **Shell mode:** shell false is the default. shell true is opt-in and should be used only with trusted scenario content.
- **Bounded input and artifacts:** supported budgets limit scenario size, JSONL record count, JSON output size, message size, and retained log tails. Fault composition is in-memory, not large-data streaming.
- **Sensitive output:** commands, file paths, logs, pipeline JSON, and reports may contain PII or secrets. Review artifacts before sharing them. HTML autoescaping is not data redaction.
- **Kafka is optional:** broker reachability and live integration are not assumed by the unit suite.
- **Local publication limits:** the report journal helps recover interrupted publication, but it is not a distributed transaction or protection from other programs writing to the same directory.

## Validation

The GitHub Actions workflow is designed to run:

- Python 3.11 and 3.12 quality jobs.
- Ruff lint and formatting checks.
- The offline pytest suite.
- Dependency advisory audit from the hashed CI requirements.
- Wheel and source-distribution builds.
- Installed-wheel smoke checks.

The repository includes a detailed local architecture audit and a P0 remediation record with Windows and WSL test evidence. **The latest README-triggered hosted run fails at package installation:** the workflow passes a hash-locked requirements file and an editable local install in the same pip command, which pip rejects because the editable project has no single file to hash. Ruff, tests, dependency audit, and wheel build are skipped after that step. Split the hash-pinned dependency install from the editable project install (and apply the same separation in the wheel smoke step) before treating hosted CI as verified. Check the [Actions page](https://github.com/MOHAMED-EL-HADDIOUI/DriftDungeon/actions) for subsequent runs.

## Development

    ruff check .
    ruff format --check .
    pytest -m "not integration"
    python -m build

The optional Kafka integration test is excluded from the default offline test run.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the fault-injector extension workflow.

## License

Apache-2.0 — see [LICENSE](LICENSE).

---

<div align="center">

**DriftDungeon** — make data assumptions visible before production does.

</div>
