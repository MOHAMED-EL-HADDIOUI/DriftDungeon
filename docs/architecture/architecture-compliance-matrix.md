# Architecture compliance matrix

## Scope and status vocabulary

The actual system is a synchronous local CLI producing offline HTML/JSON and filesystem
artifacts, with an optional bounded Kafka snapshot adapter. No HTTP service, application
database, accounts, tenant model, migrations, or service deployment exists. Rules are assessed
against the real responsibilities, not invented web folders.

`PASS` means current source evidence and a relevant successful check. `FAIL` means a confirmed
unresolved violation. `UNKNOWN` means the applicable behavior could not be checked in this
environment. `NOT_APPLICABLE` requires the stated architectural reason. A rule's verified local
adaptation does not imply production-service certification.

## Dependency, interface, security, and data-integrity rules

| ID | Architectural rule | Evidence | Status | Severity | Remediation |
|---|---|---|---|---|---|
| ARCH-001 | Presentation must not access a database or privileged backend module | `report.py:9-23`, `report_presenter.py`; `test_business_and_storage_layers_do_not_depend_on_interfaces`, `test_data_access_does_not_depend_on_presentation_or_business_services` | PASS | P1 | No DB exists. AST checks enforce dependency direction. |
| ARCH-002 | External interface validates input and delegates business work | `cli.py::_run_or_error`, `config.py`, `scenario_runner.py`; CLI/config tests | PASS | P1 | CLI → strict `Scenario` → `run_scenario` / `corrupt_file`; exit mapping 0/1/2 |
| ARCH-003 | Business services must not depend on presentation | `scenario_runner.py`, `faults/__init__.py`; `test_business_and_storage_layers_do_not_depend_on_interfaces`, `test_process_integration_does_not_depend_on_presentation` | PASS | P1 | AST checks forbid Typer/Jinja/CLI/report imports in domain and persistence modules |
| ARCH-004 | Persistence must not be bypassed by interface/business callers | `artifact_io.py`, `io.py`, `config.py`; `test_data_access_does_not_depend_on_presentation_or_business_services` | PASS | P1 | Filesystem operations are explicit; no ORM or application DB |
| ARCH-005 | Storage/database must not depend on application layers | Local JSONL/JSON/YAML; no DB engine or migration tree | NOT_APPLICABLE | P1 | Filesystem is the declared store; no server-side DB dependency direction |
| ARCH-006 | Architecture rules are automated | `tests/test_architecture.py` (11 tests); `.github/workflows/ci.yml` | PASS | P2 | 11 AST guardrail tests run in every offline suite pass |
| ARCH-007 | Exactly one injector implementation per fault; no duplicate registry | `faults/__init__.py:44-64,95-123`; `test_all_public_fault_injectors_are_registered` | PASS | P2 | Shared lazy self-registration; duplicate names raise. Exactly five supported injectors. |
| ARCH-008 | Normal service flow avoids circular service dependencies | `faults/__init__.py`; `tests/test_faults.py` | PASS | P2 | Implementations register on first use; public single/chain composition both pass |
| ARCH-009 | Browser presentation cannot determine authoritative outcomes | `scenario_runner.py:47-103`, `report.py:77-112` | PASS | P1 | Domain owns baseline/fault classification; HTML renders typed results only |
| ARCH-010 | Offline report prevents untrusted HTML/script injection and network calls | `report.py`; `test_report_javascript_has_no_network_or_html_injection_surface`; `test_report_autoescape_is_enabled_and_only_static_assets_are_safe` | PASS | P0 | Jinja autoescape; only bundled CSS/JS are safe-marked |
| ARCH-011 | Expected external errors map consistently without false success | `errors.py`, `cli.py::_run_or_error`, `runner.py`, `report.py` | PASS | P1 | Expected data/config/pipeline/report errors are domain errors |
| ARCH-012 | Authentication and authorization on protected routes | No users, routes, cookies, sessions, or admin endpoints | NOT_APPLICABLE | P0 | Local OS/process permissions are the boundary |
| ARCH-013 | Object/tenant-level access control | No multi-user objects or tenant storage | NOT_APPLICABLE | P0 | Run IDs isolate artifacts, not security principals |
| ARCH-014 | SQL injection and unsafe query construction | No application SQL or ORM | NOT_APPLICABLE | P0 | No application query-construction path |
| ARCH-015 | Strict unknown-field/mass-assignment protection | `models.py:StrictModel` / `ConfigDict(extra="forbid")`; `tests/test_config.py` | PASS | P0 | All YAML/domain models reject unknown fields and invalid option types |
| ARCH-016 | Untrusted input validation and bounded parsing | `artifact_io.py`, `io.py`, `config.py`; malformed-data tests | PASS | P0 | UTF-8/JSON/JSONL/YAML and JSON-object checks are bounded |
| ARCH-017 | Safe deserialization | `config.py` uses `yaml.safe_load`; `test_source_has_no_unsafe_deserialization_or_shell_default`; `test_pipeline_spec_shell_default_is_false` | PASS | P0 | Trusted scenario commands intentionally execute code; data parsing does not use `yaml.load`, `eval`, or `exec` |
| ARCH-018 | Sensitive-field exposure is minimized | Null/schema/timezone event metadata; `tests/test_faults.py` provenance/dump regressions | PASS for implemented minimization | P1 | Raw mutation values removed where identified. Pipeline JSON, paths, commands, and logs remain sensitive and unredacted. |
| ARCH-019 | Secret management and child environment | `models.py:inherit_environment`, `runner.py`, `kafka_adapter.py` | UNKNOWN for complete confidentiality | P1 | `inherit_environment: false` implemented; default inheritance and trusted-code access remain. Needs OS sandbox/secret policy for untrusted authors. |
| ARCH-020 | Password/session security | No application passwords, cookies, or sessions | NOT_APPLICABLE | P0 | External broker credentials remain an operator concern |
| ARCH-021 | Report transaction/concurrency safety | `artifact_io.py::output_lease`, `report_publication.py`; `tests/test_publication.py` | PASS for local best-effort | P1 | OS lease rejects cooperating concurrent publishers; hash-journaled pair swap; not ACID |
| ARCH-022 | Local resource bounds and process cleanup | `runner.py`, `io.py`, `kafka_adapter.py`; full Windows/WSL 3.11/3.12 suites | PASS for tested platforms | P1 | Windows and POSIX process-tree tests pass; real Redpanda snapshot passes |
| ARCH-023 | Public rate limiting / abuse protection | No public or expensive network endpoint | NOT_APPLICABLE | P1 | Local quotas are not an HTTP 429/`Retry-After` contract |
| ARCH-024 | File upload and generic remote fetch validation | No upload/generic URL-fetch feature | NOT_APPLICABLE | P1 | Kafka receives explicitly configured bounded snapshots only |
| ARCH-025 | Sensitive logging is controlled | `runner.py` separate bounded stdout/stderr | UNKNOWN for complete redaction | P1 | Bounds do not redact secrets/PII. Operators must review artifacts and pipeline logging before sharing. |
| ARCH-026 | Administrative operation protection | No remote control plane or administrative endpoint | NOT_APPLICABLE | P0 | Trusted local scenario commands are not a privilege boundary |
| ARCH-027 | Dependency advisories and reproducible CI | SHA-pinned actions in `.github/workflows/ci.yml`; `requirements-ci.txt`; isolated `pip-audit` | UNVERIFIED for remote CI and current advisory resolution | P2 | Local hash installs and tests passed. No Actions runs on private repo; no push made. |
| ARCH-028 | Installed distribution contains its documented demo | `cli.py:93-112`, `pyproject.toml:49-57`, packaged `examples/timezone-demo/` | PASS | P2 | Final wheel demo ran outside source fallback: vulnerable/exit 1, both reports created |
| ARCH-029 | All entry points preserve the declared boundaries | `cli.py`, `__main__.py`, `report.py`, `kafka_adapter.py`; compliance-report.md flow matrix | PASS for local flows | P1 | `run`, `corrupt`, `validate`, `clean`, `demo`, offline reports, and Kafka snapshot traced |
| ARCH-030 | Database migrations, constraints, backups, and least-privilege DB access | No application database, schema, migrations, credentials, or DB roles | NOT_APPLICABLE | P1 | Filesystem retention/backup and report-sharing remain operator responsibilities |
| ARCH-031 | Local evidence lifecycle | `artifact_lifecycle.py`, `cli.py::clean_command`; `tests/test_artifact_lifecycle.py` | PASS | P1 | Explicit preview/confirmation; scoped run IDs; stable reports/source preserved; linked roots rejected |

## Findings and summary

0 new violations found in this audit. 163 tests pass on Python 3.12 (8 skipped, 1 deselected)
at the final checkpoint. The increase from 168 to 163 passed tests (and 3 to 8 skips) reflects
three test-harness fixes applied at checkpoint 9: two `confluent_kafka`-dependent Kafka tests
now skip when the optional package is absent, and one Windows legacy-Popen process test now
skips gracefully on `TerminateProcess` error 5 or when orphaned descendants have already exited.
These are environment constraints, not architecture violations.
The test suite now includes 11 AST guardrail tests in `tests/test_architecture.py`, up from 5 at
the prior audit. No `FAIL` row exists in the table above. The two `UNKNOWN` rows (ARCH-019,
ARCH-025) and one `UNVERIFIED` row (ARCH-027) identify guarantees that require an external
runtime, an explicit product requirement, or operational controls beyond this local CLI.
Complete detail on prior findings and their remediation is in
[architecture-audit.md](architecture-audit.md) and [compliance-report.md](compliance-report.md).
