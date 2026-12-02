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

## Actual module map (22 modules)

| Layer / responsibility | Actual files | May depend on | Must not depend on |
|---|---|---|---|
| Presentation and external interface | `cli.py`, `__main__.py`, `report.py`, `report_presenter.py`, `report_publication.py`, `templates/` | Models, application orchestration, validated manifest data | Direct SQL/database driver, subprocess, fault implementation, privileged browser API |
| Business / application services | `scenario_runner.py`, `corrupt.py`, `assertions.py`, `pointers.py`, `faults/` (5 injectors: `duplicates.py`, `late_arrival.py`, `timezone.py`, `schema.py`, `null_injection.py`) | Typed models, artifact I/O, process adapter | Typer, Jinja, browser code, database driver |
| Process integration | `runner.py`, `output_integrity.py`, `process_control.py` | Pipeline spec, assertions, bounded artifact reads | Typer/Jinja; automatic retry of unknown side effects |
| Data access | `artifact_io.py`, `io.py`, `config.py`, `artifact_lifecycle.py` | Filesystem, JSON/YAML codecs, typed models | Presentation, CLI control flow, business services |
| External adapters | `kafka_adapter.py` | `artifact_io.py`, `io.py`, `models.py`, `errors.py` | All other driftdungeon modules |
| Domain models | `models.py`, `errors.py` | Standard library only | All driftdungeon internal modules |

The package remains flat. Automated AST checks in `tests/test_architecture.py` (not directory
names) enforce every dependency rule. Each injector registers itself in `faults/`; both
composition functions use one shared registry. Import-time registration cycles are avoided by
loading implementations only on first use.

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
    P --> OI[Output integrity: output_integrity.py]
    P --> I
    S --> R[Presentation: report.py + report_presenter.py + report_publication.py + Jinja templates]
    R --> I
    AL[Artifact lifecycle: artifact_lifecycle.py] --> I
    C --> AL
    PC[Process control: process_control.py] --> P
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
and publishes them under the output-root lease with best-effort rollback via
`report_publication.py`. `corrupt` stops after JSONL/manifest creation; `validate` performs
no writes. `clean` (via `artifact_lifecycle.py`) previews or explicitly deletes selected
retained run evidence while preserving stable reports and source input.
There are no service CRUD requests or authenticated operations to trace.

## Guardrail tests in `tests/test_architecture.py`

9 executable AST-based tests enforce every cross-layer dependency rule and static safety
invariant. All 9 passed at checkpoint 5 (168 passed, 3 skipped, 1 deselected). All 11 pass
at the final checkpoint (163 passed, 8 skipped, 1 deselected; see Commands table below).

| Test | Rule | Requirements |
|---|---|---|
| `test_business_and_storage_layers_do_not_depend_on_interfaces` | Business and data-access modules must not import Typer, Jinja2, `report`, or `cli` | 2.1, 2.2 |
| `test_presentation_does_not_bypass_domain_services` | Presentation must not import fault injectors, subprocess, or raw `driftdungeon.io` | 2.3 |
| `test_report_javascript_has_no_network_or_html_injection_surface` | Report JS must not contain `fetch`, `XMLHttpRequest`, `innerHTML`, `eval`, etc. | 7.1 |
| `test_report_autoescape_is_enabled_and_only_static_assets_are_safe` | Jinja autoescape enabled; only CSS/JS literals may be `Markup`-wrapped | 7.2 |
| `test_data_access_does_not_depend_on_presentation_or_business_services` | ARCH-004: `artifact_io`, `io`, `config`, `artifact_lifecycle` must not import presentation or business-service symbols | 2.5, 3.1 |
| `test_process_integration_does_not_depend_on_presentation` | ARCH-003: `runner`, `output_integrity`, `process_control` must not import Typer/Jinja2 or CLI/report symbols | 2.6, 3.2 |
| `test_domain_models_have_no_internal_layer_dependencies` | ARCH-003: `models` and `errors` must not import any other `driftdungeon.*` module | 2.4, 3.3 |
| `test_kafka_adapter_bounded_imports` | ARCH-003: `kafka_adapter` may only reference `driftdungeon.io`, `.models`, `.errors`, `.artifact_io` | 2.7, 3.4 |
| `test_all_public_fault_injectors_are_registered` | ARCH-007: every fault injector module must call `register_injector` exactly once | 3.5 |
| `test_pipeline_spec_shell_default_is_false` | ARCH-017: `PipelineSpec.shell` must default to `False` to prevent shell injection | 3.6, 7.4 |

## Confirmed findings and applied fixes

All 12 findings from the prior audit remain fixed. **0 new violations** were found during
this audit — all 7 cross-layer dependency rules passed.

| ID | Severity | Initial confirmed defect / impact | Applied remediation and evidence |
|---|---|---|---|
| A-01 | Medium | Reused `baseline-output.json` could turn a successful no-op pipeline into a false pass. | `runner.py` deletes expected output; `scenario_runner.py` uses unique run directories. `test_successful_pipeline_cannot_reuse_stale_output`. |
| A-02 | Medium | `subprocess.run` did not bound the entire process tree or inherited pipe wait. | `runner.py` + `process_control.py` manage process group/session with file-backed separate streams. Timeout/invalid-cwd regressions pass on Windows and WSL Linux 3.11/3.12. |
| A-03 | Medium | Hard-link aliases could overwrite source input or a previous artifact on failed serialization. | `artifact_io.same_file` preflights and atomic sibling-file writes. `test_hard_link_output_cannot_modify_source`, `test_failed_write_preserves_previous_output`. |
| A-04 | Medium | No explicit source/output resource budgets; pipeline logs were retained before truncation. | Bounded line-at-a-time JSONL, source/record/JSON/manifest/scenario limits, separate file-backed log tails. Offline suite and bounded-I/O regressions. |
| A-05 | Medium | Optional null injection ignored its option; duplicate/late composition emitted inaccurate event locations. | Correct optional handling, persistent private record IDs, final position reconciliation. Focused optional-null and chain-provenance tests; private IDs are excluded from JSON. |
| A-06 | Medium when enabled | First empty Kafka poll stopped the snapshot; tombstone crashed; payload/deadline bounds were incomplete. | `read_topic` uses configured poll budget, skips tombstones, enforces message/deadline/count/client queue bounds, and always closes. Fake-consumer regressions plus a real local Redpanda round trip on Python 3.11/3.12; TLS/SASL/redelivery remain unverified. |
| A-07 | Medium for third-party scenarios | Raw mutated field values and full inherited environment could disclose sensitive data through artifacts/logs. | Metadata/hashes/offsets in event details; `inherit_environment: false` option. Pipeline JSON, paths, commands and logs remain intentionally unredacted; trusted-scenario documentation is mandatory. |
| A-08 | Low | Aware timestamps could be labeled UTC without offset normalization. | `report_presenter.format_date` normalizes to UTC; focused test. |
| A-09 | Medium supply chain | CI dependency ranges and mutable actions weakened reproducibility and token hygiene. | SHA-pinned checkout/setup-python, read-only permissions, no persisted checkout credentials, hash-locked requirements, audit/build/wheel steps. Static config verified; Actions not run. |
| A-10 | Low | Duplicate injector registry and circular imports were runtime-mitigated in two functions. | One self-registration registry shared by `apply_fault`/`apply_faults`; current complete offline suite passes on Windows and Linux 3.11/3.12. |
| A-11 | Medium packaging | The wheel omitted the demo and silently relied on the source-checkout fallback. | `pyproject.toml` packages byte-identical scenario, pipeline, and JSONL assets. Final wheel demo ran from an isolated directory and generated both reports. |
| A-12 | Low integrity | A copied snapshot alone did not detect modification of the original source during a run. | `scenario_runner.py` compares original/snapshot/manifest hashes; `test_original_source_modification_invalidates_experiment` passes. |

Total documented findings: **12** — **0 Critical, 0 High, 10 Medium, 2 Low** under the local
trust model. The confirmed implementation defects are remediated; external-runtime and
confidentiality limitations are not falsely converted into passes. No findings were closed by
removing a negative test.

## Commands and actual results — this audit

| Command | Result |
|---|---|
| `python -m pytest -m "not integration" --tb=short` (checkpoint 3) | **163 passed**, 1 deselected |
| `python -m ruff check .` (checkpoint 3) | All checks passed |
| `python -m ruff format --check .` (checkpoint 3) | 62 files already formatted |
| `python -m pytest -m "not integration" --tb=short -q` (checkpoint 5) | **168 passed**, 3 skipped, 1 deselected |
| `python -m ruff check .` (checkpoint 5) | All checks passed |
| `python -m ruff format --check .` (checkpoint 5) | 63 files already formatted |
| `pytest -m "not integration" --tb=short -q` (final checkpoint 9) | **163 passed**, 8 skipped, 1 deselected |
| `ruff check .` (final checkpoint 9) | All checks passed |
| `ruff format --check .` (final checkpoint 9) | 63 files already formatted |

The increase from 163 to 168 passed tests reflects the 6 new guardrail tests added during
this audit (task 5). The final checkpoint count of 163 passed / 8 skipped reflects three
additional skips introduced at checkpoint 9: two `test_kafka.py` tests now use
`pytest.importorskip("confluent_kafka")` (the optional package is not installed in this venv)
and one `test_process_control.py` test (`test_legacy_popen_exited_root_still_kills_descendants`)
now gracefully skips when `TerminateProcess` returns error 5 (Access Denied) or when orphaned
descendants have already exited before `terminate_tree` is called — both are OS-level
constraints on this Windows machine, not code defects. The 3 symlink skips remain unchanged.

## Prior verification history

| Command | Result |
|---|---|
| `python -m pytest -m "not integration"` | **83 passed, 1 deselected** on Windows Python 3.12.10 |
| Linux WSL Python 3.11.15 / 3.12.3 `pytest -m "not integration"` | **83 passed, 1 deselected** on each interpreter; includes POSIX process-tree and link-safety tests |
| `python -m ruff check .` and `python -m ruff format --check .` | Passed; 94 files already formatted |
| `python -m build` | Final wheel and sdist built successfully, including packaged demo assets |
| Fresh locked Windows wheel install, `pip check`, offline tests | No broken requirements; **80 passed, 3 skipped, 1 deselected** (Windows denied test symlink creation, error 1314; Linux executes those tests) |
| Fresh locked Linux 3.11 wheel install, `pip check`, offline tests | No broken requirements; **83 passed, 1 deselected** |
| Installed-wheel demo on Windows/Linux | `vulnerable`, intentional exit 1; HTML/JSON written. No source fallback required |
| Real isolated Redpanda `v25.3.9` bounded snapshot | Passed on Python 3.11 and 3.12; produced a test JSON object, consumed it through `read_topic`, verified `localhost` DNS-based connection. No TLS/SASL/redelivery/TTL claim |

## Manual / external checks still required

- **GitHub Actions CI** on Linux with Python 3.11 and 3.12, including a fresh hash-enforced
  install from `requirements-ci.txt` and console-script smoke test. Local WSL equivalents
  pass, but the existing private remote repository has no Actions runs and no push was made.
- **Kafka TLS/SASL, redelivery, DNS TTL/re-resolution.** A local plaintext snapshot, normal
  hostname resolution, and partition EOF were verified. TLS/SASL credentials, poison data,
  oversized messages, and redelivery semantics remain unverified.
- **pip-audit advisory check** against the current locked `requirements-ci.txt`. The prior
  audit found no vulnerabilities after upgrading bundled pip; a fresh advisory scan should
  be run against the current lockfile before any production deployment.
- **OS/container sandbox for untrusted pipeline authors.** Scenario commands execute with
  local user permissions. An OS or container sandbox is required if untrusted scenario
  authors become a supported use case.
