# Architecture audit

## Verdict

**PASS for the declared local-CLI architecture, with explicit operational limits.** This is
not a five-tier web application and must not be assessed as one. The meaningful mapping is
presentation / external CLI → experiment services → artifact I/O → local filesystem, with
Kafka as an optional adapter. There are no HTTP controllers, frontend-to-API calls, ORM,
application database, migrations, accounts, or multi-tenant authorization paths.

Full conceptual and operational status is in
[compliance-report.md](compliance-report.md). Per-rule status is in
[architecture-compliance-matrix.md](architecture-compliance-matrix.md). The decision and its
trade-offs are recorded in [ADR-001](../decisions/0001-local-artifact-isolation.md).

## Actual module map

| Layer / responsibility | Actual files | May depend on | Must not depend on |
|---|---|---|---|
| Presentation and external interface | `cli.py`, `__main__.py`, `report.py`, `report_presenter.py`, `templates/` | Models, application orchestration, validated manifest data | Direct SQL/database driver, subprocess, fault implementation, privileged browser API |
| Business / application services | `scenario_runner.py`, `corrupt.py`, `faults/`, `assertions.py`, `pointers.py` | Typed models, artifact I/O, process adapter | Typer, Jinja, browser code, database driver |
| Process integration | `runner.py` | Pipeline spec, assertions, bounded artifact reads | Typer/Jinja; automatic retry of unknown side effects |
| Data access | `artifact_io.py`, `io.py`, `config.py`; persistence responsibilities in `corrupt.py` and `report.py` | Filesystem, JSON/YAML codecs, typed models | Presentation and CLI control flow |
| Storage / external input | Local JSONL/JSON artifacts; `kafka_adapter.py` for optional snapshot | OS filesystem or confluent-kafka | Application database, service discovery, global ordering/exactly-once claims |

The package remains flat. Automated AST checks, not directory names, enforce the dependency
rules. Each injector registers itself in `faults/`; both composition functions use one registry.
Import-time registration cycles are avoided by loading implementations only on first use.

## Permitted dependencies and representative flow

```mermaid
flowchart TD
    U[Local operator] --> C[CLI: cli.py / __main__.py]
    C --> V[Validation: config.py + strict models]
    V --> S[Experiment service: scenario_runner.py]
    S --> F[Corruption: corrupt.py + five injectors]
    S --> P[Process adapter: runner.py]
    F --> I[Artifact I/O: artifact_io.py + io.py]
    P --> A[Assertions: assertions.py + pointers.py]
    P --> I
    S --> R[Presentation: report.py + Jinja templates]
    R --> I
    I --> FS[(Local filesystem)]
    K[Optional kafka_adapter.py] --> Q[(Kafka / Redpanda snapshot)]
    K --> I
    X[Trusted scenario-selected local pipeline] <--> P
    X --> XO[Pipeline JSON output]

    R -. no HTTP request .-> B[Offline HTML in local browser]
    R --> J[Portable JSON report]
```

A normal `run` copies the clean source to `runs/<unique-id>/clean-snapshot.jsonl`, applies the
configured fault chain, records its manifest, runs the clean pipeline, then runs the same
pipeline and assertions on the corrupted input only when the baseline passes. `report.py`
loads the manifest, binds its scenario/seed/hashes to the report, renders both report files,
and publishes them under the output-root lease with best-effort rollback. `corrupt` stops
after JSONL/manifest creation; `validate` performs no writes. `clean` previews or explicitly
deletes selected retained run evidence while preserving stable reports and source input.
There are no service CRUD requests or authenticated operations to trace.

## Confirmed findings and applied fixes

The findings below were confirmed in the pre-remediation tree. Their regression tests execute
the current implementation and would fail if the relevant protection were removed.

| ID | Severity | Initial confirmed defect / impact | Applied remediation and evidence |
|---|---|---|---|
| A-01 | Medium | Reused `baseline-output.json` could turn a successful no-op pipeline into a false pass. | `runner.py` deletes expected output; `scenario_runner.py` uses unique run directories. `test_successful_pipeline_cannot_reuse_stale_output`. |
| A-02 | Medium | `subprocess.run` did not bound the entire process tree or inherited pipe wait. | `runner.py::_terminate_tree`, process group/session, file-backed separate streams. Timeout/invalid-cwd regressions pass on Windows and WSL Linux 3.11/3.12. |
| A-03 | Medium | Hard-link aliases could overwrite source input or a previous artifact on failed serialization. | `artifact_io.same_file` preflights and atomic sibling-file writes. `test_hard_link_output_cannot_modify_source`, `test_failed_write_preserves_previous_output`. |
| A-04 | Medium | No explicit source/output resource budgets; pipeline logs were retained before truncation. | Bounded line-at-a-time JSONL, source/record/JSON/manifest/scenario limits, separate file-backed log tails. Offline suite and bounded-I/O regressions. |
| A-05 | Medium | Optional null injection ignored its option; duplicate/late composition emitted inaccurate event locations. | Correct optional handling, persistent private record IDs, final position reconciliation. Focused optional-null and chain-provenance tests; private IDs are excluded from JSON. |
| A-06 | Medium when enabled | First empty Kafka poll stopped the snapshot; tombstone crashed; payload/deadline bounds were incomplete. | `read_topic` uses configured poll budget, skips tombstones, enforces message/deadline/count/client queue bounds, and always closes. Fake-consumer regressions plus a real local Redpanda round trip on Python 3.11/3.12; TLS/SASL/redelivery remain unverified. |
| A-07 | Medium for third-party scenarios | Raw mutated field values and full inherited environment could disclose sensitive data through artifacts/logs. | Metadata/hashes/offsets in event details; `inherit_environment: false` option. Pipeline JSON, paths, commands and logs remain intentionally unredacted; trusted-scenario documentation is mandatory. |
| A-08 | Low | Aware timestamps could be labeled UTC without offset normalization. | `report_presenter.format_date` normalizes to UTC; focused test. |
| A-09 | Medium supply chain | CI dependency ranges and mutable actions weakened reproducibility and token hygiene. | SHA-pinned checkout/setup-python, read-only permissions, no persisted checkout credentials, hash-locked requirements, audit/build/wheel steps. Static config verified; Actions not run. |
| A-10 | Low | Duplicate injector registry and circular imports were runtime-mitigated in two functions. | One self-registration registry shared by `apply_fault`/`apply_faults`; current complete offline suite passes on Windows and Linux 3.11/3.12. |
| A-11 | Medium packaging | The wheel omitted the demo and silently relied on the source-checkout fallback. | `pyproject.toml:49-57` packages byte-identical scenario, pipeline, and JSONL assets. Final wheel demo ran from an isolated directory and generated both reports. |
| A-12 | Low integrity | A copied snapshot alone did not detect modification of the original source during a run. | `scenario_runner.py:34-36,91-103` compares original/snapshot/manifest hashes; `test_original_source_modification_invalidates_experiment` passes. |

Total documented findings: **12** — **0 Critical, 0 High, 10 Medium, 2 Low** under the local
trust model. The confirmed implementation defects are remediated; external-runtime and
confidentiality limitations are not falsely converted into passes. No findings were closed by
removing a negative test. One new provenance test's incorrect index/selection assumptions
were corrected after inspecting deterministic behavior; its final-index and mutation checks
remain enforced.

## Commands and actual results — final completion pass

| Command | Result |
|---|---|
| `python -m pytest -m "not integration"` | **83 passed, 1 deselected** on Windows Python 3.12.10 |
| Linux WSL Python 3.11.15 / 3.12.3 `pytest -m "not integration"` | **83 passed, 1 deselected** on each interpreter; includes POSIX process-tree and link-safety tests |
| `python -m ruff check .` and `python -m ruff format --check .` | Passed; 94 files already formatted |
| `python -m build` | Final wheel and sdist built successfully, including packaged demo assets |
| Fresh locked Windows wheel install, `pip check`, offline tests | No broken requirements; **80 passed, 3 skipped, 1 deselected** because Windows denied test symlink creation (error 1314); Linux executes those tests |
| Fresh locked Linux 3.11 wheel install, `pip check`, offline tests | No broken requirements; **83 passed, 1 deselected** |
| Installed-wheel demo on Windows/Linux | `vulnerable`, intentional exit 1; HTML/JSON written. No source fallback required |
| Real isolated Redpanda `v25.3.9` bounded snapshot | Passed on Python 3.11 and 3.12; produced a test JSON object, consumed it through `read_topic`, and verified `localhost` DNS-based connection. No TLS/SASL/redelivery/TTL claim |
| GitHub Actions inspection | Existing private `MOHAMED-EL-HADDIOUI/DriftDungeon` repository has no Actions runs. No commit, push, or remote change made |

## Completion addendum

- **Publication ownership:** `output_lease` coordinates cooperating DriftDungeon processes
  through an OS-backed file lock. `test_publication.py` proves a second process is rejected.
- **Report recovery:** `_publish_reports` renders into a private staging directory;
  `report_publication.py` journals both old and new generations and replaces JSON before HTML.
  A crash boundary is recovered to a complete hash-matching new pair or restored old pair.
  Completed and failed transactions retain their journal copies and backups for diagnosis;
  unrecognized or corrupt evidence blocks recovery. Real `os._exit` crash/restart regressions
  exercise each swap boundary. This is not an ACID or power-loss-proof filesystem transaction.
- **Retention:** `clean` defaults to preview and requires `--yes` for deletion. It accepts
  exactly one validated run ID or `--all-runs`, rejects linked roots/directories, and preserves
  stable reports/source input. External backups remain outside its scope.
- **Linux portability:** `{python}` resolves to the current interpreter while `{input}` and
  `{output}` remain mandatory. The demo uses DuckDB parameterized insertion instead of an
  undeclared pandas/pyarrow conversion path. Both Linux versions now produce vulnerable reports.
- **Kafka partition EOF:** live Redpanda exposed `_PARTITION_EOF` as a nonfatal event. It is now
  ignored by code while actual broker errors still raise and close the consumer; fake regressions
  cover both paths. Polling deadlines do not bound library close duration.

## Earlier verification history

| Command | Result |
|---|---|
| `python -m pytest -m "not integration"` | **69 passed, 1 deselected** on Windows / Python 3.12.10; same result in the locked installed environment |
| `python -m ruff check .` | Passed |
| `python -m ruff format --check .` | Passed; 90 files already formatted |
| `python -m build` | Final wheel and sdist built successfully with SPDX license metadata |
| `python -m driftdungeon demo --output-dir audit-demo-output` | `vulnerable`, intentional exit 1; HTML/JSON written |
| `uv pip install --python .venv-wheel/Scripts/python.exe dist/driftdungeon-0.1.0-py3-none-any.whl` | Wheel and 21 runtime packages installed in fresh venv |
| `.venv-wheel/Scripts/python.exe -m driftdungeon --version` | `driftdungeon 0.1.0` from installed wheel |
| `.venv-wheel/Scripts/python.exe -m driftdungeon demo --output-dir wheel-demo-output` | `vulnerable`, exit 1; both report files exist |
| `.venv-wheel/Scripts/python.exe -m pip check` | No broken requirements |
| `uv run --isolated --no-project --with pip-audit pip-audit --path .venv-wheel/Lib/site-packages` | No known vulnerabilities after upgrading bundled pip from 25.0.1 to 26.3 |
| `uv pip compile pyproject.toml --extra dev --extra kafka --generate-hashes --universal` | Resolved 51 packages; `requirements-ci.txt` generated with hashes |
| `uv pip install --python .venv-ci312/Scripts/python.exe --require-hashes -r requirements-ci.txt` | Fresh Python 3.12.10 environment installed all 51 locked packages successfully |
| `.venv-ci312/Scripts/python.exe -m driftdungeon demo` from an isolated workspace directory | Final wheel, no source fallback: `vulnerable`, exit 1; both report files exist |
| `.venv-ci312/Scripts/python.exe -m pip check` | No broken requirements |
| Local DuckDB `EXPLAIN` for example aggregation | `ORDER_BY → HASH_GROUP_BY → PROJECTION → COLUMN_DATA_SCAN`; estimated two rows |

Two pip-based venv attempts stalled before installing and were stopped. An initial offline
`--no-index` install incorrectly treated pip's HTTP cache as a wheel directory and failed to
find Typer. These attempts are **not** counted as successful package verification. A compound
command's `.exe` launches were blocked by Windows application control; its later zero exit is
not counted as success. The subsequent explicit Python-module wheel checks above passed.
The first audit's 12 findings applied solely to the fresh venv's bundled pip 25.0.1, not an
installed DriftDungeon runtime package. A duplicate `pip-audit --local` invocation stalled and
was stopped; it is not counted as an additional successful audit. The isolated audit above
completed successfully.

## Manual / external checks still required

- GitHub Actions on Linux with Python 3.11 and 3.12, including a fresh hash-enforced install
  from `requirements-ci.txt` and console-script smoke test. Local WSL equivalents pass, but
  the existing private remote repository has no Actions runs and no push was made.
- Kafka/Redpanda TLS/SASL, poison data, oversized messages, redelivery and DNS TTL/re-resolution.
  A local plaintext snapshot, normal hostname resolution, and partition EOF were verified.
- Filesystem backup/restore and report-sharing review for real sensitive data. Run cleanup is
  implemented; stable reports and recovery artifacts are preserved, not automatically erased.
- An OS/container sandbox if untrusted scenario authors become a supported use case. Current
  scenario commands intentionally execute with local user permissions.
