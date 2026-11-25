# Architecture compliance matrix

## Scope and status vocabulary

The actual system is a synchronous local CLI producing offline HTML/JSON and filesystem
artifacts, with an optional bounded Kafka snapshot adapter. No HTTP service, application
database, accounts, tenant model, migrations, or service deployment exists. Rules are assessed
against the real responsibilities, not invented web folders.

`PASS` means current source evidence and a relevant successful check. `FAIL` means a confirmed
unresolved violation. `UNKNOWN` means the applicable behavior could not be checked in this
environment. `NOT APPLICABLE` requires the stated architectural reason. A rule's verified local
adaptation does not imply production-service certification.

## Dependency, interface, security, and data-integrity rules

| ID | Architectural rule | Evidence | Status | Severity | Remediation |
|---|---|---|---|---|---|
| ARCH-001 | Presentation must not access a database or privileged backend module | `report.py:9-23`, `report_presenter.py`; `tests/test_architecture.py:31-67` | PASS | P1 | No DB exists. AST checks reject subprocess/fault shortcuts and unsafe report rendering. |
| ARCH-002 | External interface validates input and delegates business work | `cli.py::_run_or_error`, `config.py:20`, `scenario_runner.py:15`; CLI/config tests | PASS | P1 | CLI → strict `Scenario` → `run_scenario` / `corrupt_file`; exit mapping remains 0/1/2. |
| ARCH-003 | Business services must not depend on presentation | `scenario_runner.py:1-12`, `faults/__init__.py:5-10`; `tests/test_architecture.py:20-28` | PASS | P1 | AST checks forbid Typer/Jinja/CLI/report imports in domain and persistence modules. |
| ARCH-004 | Persistence must not be bypassed by interface/business callers | `artifact_io.py:14-69`, `io.py:17-45`, `config.py:20`; `tests/test_architecture.py:31-41` | PASS | P1 | Filesystem operations are explicit; no ORM/repository or application DB exists. |
| ARCH-005 | Storage/database must not depend on application layers | Local JSONL/JSON/YAML; no DB engine or migration tree; `docs/architecture/design-brief.md` | NOT APPLICABLE | P1 | Filesystem is the declared store; there is no server-side DB dependency direction. |
| ARCH-006 | Architecture rules are automated | `tests/test_architecture.py:20-77`; `.github/workflows/ci.yml:29-37` | PASS | P2 | Forbidden imports, browser sinks, and unsafe deserialization run in the offline suite. |
| ARCH-007 | Exactly one injector implementation per fault; no duplicate registry | `faults/__init__.py:44-64,95-123`; five `register_injector` calls in injector modules | PASS | P2 | Shared lazy self-registration; duplicate names raise. Exactly five supported injectors. |
| ARCH-008 | Normal service flow avoids circular service dependencies | `faults/__init__.py:54-64,95-123`; `tests/test_faults.py` | PASS | P2 | Implementations register on first use; public single/chain composition both pass. |
| ARCH-009 | Browser presentation cannot determine authoritative outcomes | `scenario_runner.py:47-103`, `report.py:77-112` | PASS | P1 | Domain owns baseline/fault classification; HTML renders typed results only. |
| ARCH-010 | Offline report prevents untrusted HTML/script injection and network calls | `report.py:86-103`; `tests/test_architecture.py:44-67`; report escaping regression | PASS | P0 | Jinja autoescape; only bundled CSS/JS are safe-marked. Autoescape is not confidentiality. |
| ARCH-011 | Expected external errors map consistently without false success | `errors.py`, `cli.py::_run_or_error`, `runner.py:65-159`, `report.py:37-52` | PASS | P1 | Expected data/config/pipeline/report errors are domain errors. Arbitrary OS kill failures are not guaranteed recoverable. |
| ARCH-012 | Authentication and authorization on protected routes | No users, routes, cookies, sessions, or admin endpoints; local entry points in `cli.py` | NOT APPLICABLE | P0 | Local OS/process permissions are the boundary, not an application auth system. |
| ARCH-013 | Object/tenant-level access control | No multi-user objects or tenant storage; `scenario_runner.py:23-24` unique runs | NOT APPLICABLE | P0 | Run IDs isolate artifacts, not security principals. |
| ARCH-014 | SQL injection and unsafe query construction | No application SQL or ORM; example DuckDB code is external pipeline configuration | NOT APPLICABLE | P0 | No application query-construction path exists. |
| ARCH-015 | Strict unknown-field/mass-assignment protection | `models.py:StrictModel` / `ConfigDict(extra="forbid")`; `tests/test_config.py` | PASS | P0 | All YAML/domain models reject unknown fields and invalid option types. |
| ARCH-016 | Untrusted input validation and bounded parsing | `artifact_io.py:26-47`, `io.py:13-45`, `config.py:13-20`; malformed-data tests | PASS | P0 | UTF-8/JSON/JSONL/YAML and JSON-object checks are bounded. Retained fault state remains memory-intensive near limits. |
| ARCH-017 | Safe deserialization | `config.py:20` `yaml.safe_load`; stdlib JSON; `tests/test_architecture.py:70-77` | PASS | P0 | Trusted scenario commands intentionally execute code; data parsing does not use `yaml.load`, `eval`, or `exec`. |
| ARCH-018 | Sensitive-field exposure is minimized | Null/schema/timezone event metadata; `tests/test_faults.py` provenance/dump regressions | PASS for implemented minimization | P1 | Raw mutation values removed where identified. Pipeline JSON, paths, commands, and logs remain sensitive and unredacted. |
| ARCH-019 | Secret management and child environment | `models.py:176`, `runner.py:92-97`, `kafka_adapter.py:11-44`; ADR/README | UNKNOWN for complete confidentiality | P1 | `inherit_environment: false` is implemented, but default inheritance and trusted-code access remain. Needs an OS sandbox/secret policy for untrusted authors. |
| ARCH-020 | Password/session security | No application passwords, cookies, or sessions; optional Kafka SASL configuration only | NOT APPLICABLE | P0 | External broker credentials remain an operator concern. |
| ARCH-021 | Report transaction/concurrency safety | `artifact_io.py::output_lease`, `report.py::_publish_reports`, `tests/test_publication.py` | PASS for local best-effort guarantees | P1 | OS lease rejects cooperating concurrent publishers; recoverable pair-replacement failure restores prior reports and first-publication rollback removes partial files. Not ACID or protection from external writers. |
| ARCH-022 | Local resource bounds and process cleanup | `runner.py`, `io.py`, `kafka_adapter.py`; full Windows/WSL 3.11/3.12 suites | PASS for tested platforms | P1 | Windows and POSIX process-tree tests pass; real local Redpanda snapshot passes. Broker/client close duration remains library-controlled. |
| ARCH-023 | Public rate limiting / abuse protection | No public or expensive network endpoint; local bounds in ARCH-016/022 | NOT APPLICABLE | P1 | Local quotas are not an HTTP 429/`Retry-After` contract. |
| ARCH-031 | Local evidence lifecycle | `artifact_lifecycle.py`, `cli.py::clean_command`, `tests/test_artifact_lifecycle.py`, CLI tests | PASS | P1 | Explicit preview/confirmation and scoped run IDs/all-runs; stable reports/source preserved; linked roots rejected. POSIX link checks pass; Windows skips only when link creation is denied. |
| ARCH-024 | File upload and generic remote fetch validation | No upload/generic URL-fetch feature; optional topic adapter only | NOT APPLICABLE | P1 | Kafka receives explicitly configured bounded snapshots, not arbitrary uploads. |
| ARCH-025 | Sensitive logging is controlled | `runner.py:101-139` separate bounded stdout/stderr; ADR/README warnings | UNKNOWN for complete redaction | P1 | Bounds do not redact secrets/PII. Operators must review artifacts and pipeline logging before sharing. |
| ARCH-026 | Administrative operation protection | No remote control plane or administrative endpoint | NOT APPLICABLE | P0 | Trusted local scenario commands are not a privilege boundary. |
| ARCH-027 | Dependency advisories and reproducible CI | SHA-pinned actions/read-only token in `.github/workflows/ci.yml`; `requirements-ci.txt`; isolated `pip-audit` | UNVERIFIED for remote CI and current advisory resolution | P2 | Windows/WSL Python 3.11/3.12 hash installs and local tests passed. An earlier isolated audit of the unchanged lockfile returned no known vulnerabilities; later attempts stalled or returned no report. Private GitHub repository has no Actions runs; no push was made. |
| ARCH-028 | Installed distribution contains its documented demo | `cli.py:93-112`, `pyproject.toml:49-57`, packaged `examples/timezone-demo/` | PASS | P2 | Final wheel demo ran outside the source fallback: vulnerable/exit 1, both reports created. |
| ARCH-029 | All entry points preserve the declared boundaries | `compliance-report.md` flow matrix; `cli.py`, `__main__.py`, `report.py`, `kafka_adapter.py` | PASS for local flows | P1 | `run`, `corrupt`, `validate`, `clean`, `demo`, offline reports, and programmatic Kafka snapshots traced. No auth/CRUD/scheduled endpoint exists. |
| ARCH-030 | Database migrations, constraints, backups, and least-privilege DB access | No application database, schema, migrations, credentials, or DB roles | NOT APPLICABLE | P1 | Filesystem retention/backup and report-sharing remain operator responsibilities, not DB features. |

## Findings and summary

Twelve confirmed implementation/release findings are recorded and remediated in
[architecture-audit.md](architecture-audit.md). No unresolved confirmed architectural rule is
marked PASS. `UNKNOWN` rows identify guarantees that require an external runtime, an explicit
product requirement, or operational controls beyond this local CLI. The complete system-design
statuses and prioritized follow-ups are in [compliance-report.md](compliance-report.md).
