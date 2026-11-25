# P0 remediation sprint

## Scope and invariants

This sprint remediates H1–H5 and M3 without adding an injector or changing the existing public fault-option schemas. The five injectors remain `duplicate`, `late_arrival`, `timezone_shift`, `schema_mutation`, and `null_injection`. Strict YAML/Pydantic validation and CLI exits `0` (success/survived), `1` (vulnerable), and `2` (error/inconclusive experiment) are preserved. Zero effective mutation is the existing `error` classification, not a new outcome. No commit or push was made.

## Implemented remediation

| ID | Implementation | Regression evidence |
|---|---|---|
| H1 | Record selection, application, optional skips, no-ops, and distinct changed original records are measured across fault composition. A zero-effective-mutation experiment does not execute the corrupted pipeline and cannot report `survived`; CLI returns `2`. Publication also rejects a resilience result without effective mutation. | `test_mutation_evidence.py`, `test_evidence_integration.py` |
| H2 | The wheel smoke captures the demo's intentional `1` in an `if` condition and validates it without allowing Bash `errexit` to abort the step. Unexpected statuses are diagnostic failures on stderr. The test substitutes a status-generating executable into the actual workflow script and executes it with real Bash. | `test_ci_workflow.py` under WSL Bash |
| H3 | POSIX cleanup signals the isolated process group with bounded TERM/grace/KILL and excludes Linux zombies. Windows launches a suspended root, assigns a kill-on-close job before resume, owns a duplicated job handle, verifies tracked process identities after closure, and releases the handle after normal completion with no remaining job members. The legacy `Popen` fallback uses native tree inspection even after root exit, verifies each PID and creation time before and after opening a termination handle, and retains `taskkill` for a live root. Cleanup failure supplements the original timeout. | `test_process_control.py`: real parent/child/two-grandchild, owned and legacy root-exited orphans, normal-completion handle counts, and `run_pipeline` timeout tests on Windows and Linux |
| H4 | The exact bounded output bytes parsed for assertions are SHA-256 hashed, rechecked before scenario completion, and rehashed at publication. Successful resilience publication requires the correct statuses, mutation evidence, retained output paths, evaluation digests, and final rehash. Missing/unreadable/changed evidence blocks publication; expected nonzero failures without parsed JSON remain pipeline failures. | `test_output_integrity.py`, `test_evidence_integration.py` |
| H5 | JSON and HTML are rendered privately and published under a lease with hash-journaled old/new generations, JSON-before-HTML swaps, durable terminal states, deterministic recovery, and retained diagnostic copies. Completed and failed recovery retain evidence; verified terminal journals are historical records and cannot be re-applied over later valid publications. Unrecognized or corrupt evidence blocks recovery. POSIX directory fsync is used; Windows directory fsync is explicitly best-effort. | `test_report_recovery.py`, `test_publication.py`, `publication_crash_helper.py`: real `os._exit` crash/restart boundaries, idempotent recovery, sequential publications with retained journals, persistent first-JSON failure |
| M3 | JSON reports are loaded with `RunReport.model_validate_json`, restoring strict nested `Path` fields instead of relying on Python-dict coercion. | `test_report_roundtrip.py` and installed-wheel JSON load/republish/load smoke |

## Execution record

The following commands were executed against the final implementation tree. Historical audit results in other documentation are not substituted for this run.

### Windows

- Python 3.12.10.
- Full `tests` run with `coverage --branch` and JSON coverage output: **162 passed, 4 skipped**, 79% combined line/branch coverage (2,163 statements, 600 branches). Skips are real Bash, two POSIX-only process tests, and the unconfigured external Kafka integration test.
- Ruff source/test lint, formatting check, and `compileall`: passed.
- Built the wheel, installed it into a new offline virtual environment, and ran `pip check`: passed.
- Installed-wheel demo from an isolated directory: exit `1`, `vulnerable`, both JSON and HTML artifacts produced.
- Installed-wheel `load_report` → `write_reports` → `load_report`: complete strict model equality, matching evaluation/final hashes, successful republish.

### Linux / WSL

- Ubuntu WSL, Python 3.12.3.
- Real process cleanup, actual Bash fail-fast, and real publication crash/restart focused tests: **26 passed, 3 platform skips**. System runtime: Pydantic 2.12.5, pytest 9.1.1, PyYAML 6.0.1.
- Full suite: **160 passed, 6 skipped**, 73% combined line/branch coverage. Linux coverage uses the Python tracer because the cached coverage wheel has no Linux C tracer. Warnings are from multiprocessing resource-tracker reentrant cleanup in the delayed-writer test; no test failed. Skips are five Windows-only process tests and the unconfigured external Kafka integration test. The persistent virtual environment uses Typer 0.29.2, Pydantic 2.12.5, PyYAML 6.0.1, Polars 1.44.2, DuckDB 1.2.2, confluent-kafka 2.4.0, and pytest 9.1.1. These are project-compatible resolved versions, not exact `requirements-ci.txt` lock parity.

### Independent review

Independent read-only reviewer `37c03694-cbc0-4e02-ad7c-82df04a7edb4` returned **PASS for H1, H2, H3, H4, H5, and M3**, with no production-readiness claim. It independently exercised the zero-mutation CLI, real Bash workflow harness, output-tampering and strict report round trips, real publication crashes, and Windows owned-job/fallback behavior.

The review identified and drove fixes for three concrete H3 defects: retained job handles after normal completion, surviving descendants of an exited legacy root, and stale-PID termination. Its final H3 recheck verified identity comparison before opening the process and again from the termination-capable handle. Both pre-open and post-open mismatches raise cleanup errors with zero termination calls; the mismatch handle closes exactly once. Final focused Windows process tests: **14 passed, 2 platform skips**. Its real fallback, owned-job, and handle-lifetime probes also passed after remediation.

The reviewer independently ran focused Windows (**116 passed, 3 skipped**) and WSL (**80 passed, 5 skipped**) suites before the final narrow H3 fix, then reran the affected process suite. It did not independently reproduce the orchestrator's full-suite totals, coverage percentages, complete wheel matrix, Python 3.11 matrix, hosted CI, or broker integration; those limitations remain distinct from the six focused verdicts.

## Remaining risks and limits

- No hosted GitHub Actions run was executed. The CI shell logic is tested under real local WSL Bash, and packaging smoke is local; this does not prove the hosted workflow or its Python 3.11 matrix.
- The Linux virtual environment resolves its own project-compatible dependencies, not the exact CI lock. No Kafka/Redpanda broker integration test is implied by the unit suite.
- POSIX descendants that deliberately escape their process group/session are outside the containment guarantee. Windows nested/pre-existing job policies, native permissions failures, and deliberately hostile process behavior require separate platform-specific validation.
- Publication is not an ACID filesystem transaction or protection from non-cooperating writers, filesystem corruption, or every power-loss case. Windows directory-entry durability is best-effort. Completed journals retain copies of reports and require operator retention management; `clean` deliberately preserves them.
- Coverage is evidence of executed paths, not a claim that every error, race, or hostile input has been tested.
- No production-readiness claim is made.
