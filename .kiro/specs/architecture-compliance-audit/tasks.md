# Implementation Plan: Architecture Compliance Audit

## Overview

Execute a fresh end-to-end architecture compliance audit of the DriftDungeon Python CLI.
The work proceeds in four phases: (1) fresh source discovery and verification, (2) extending
the AST guardrail test suite, (3) applying any confirmed P0/P1 narrow refactors, (4) updating
the three compliance documents with fresh evidence. All 83 pre-existing offline tests must
remain passing throughout.

## Tasks

- [x] 1. Establish audit baseline and re-read every source module
  - Run `python -m pytest -m "not integration" --tb=short` and record exact passing count
  - Run `python -m ruff check .` and `python -m ruff format --check .` and confirm both pass
  - Re-read (do not copy from prior docs) all 20 source modules in `src/driftdungeon/` including `faults/` subdirectory using fresh AST import extraction
  - Build the module-to-layer assignment table and verify every `.py` file is assigned to exactly one layer bucket per Requirement 1.1 and 1.2
  - Extract and record import sets for all modules; flag any cross-layer imports for investigation
  - _Requirements: 1.1, 1.2, 1.3, 8.1, 8.2_

- [x] 2. Extend AST guardrail tests in `tests/test_architecture.py`
  - [x] 2.1 Add `test_data_access_does_not_depend_on_presentation_or_business_services`
    - Checks `artifact_io.py`, `io.py`, `config.py`, `artifact_lifecycle.py` for forbidden imports from Presentation (typer, jinja2, driftdungeon.cli, driftdungeon.report, driftdungeon.report_presenter, driftdungeon.report_publication) and Business_Services (driftdungeon.scenario_runner, driftdungeon.corrupt, driftdungeon.assertions, driftdungeon.runner)
    - Use the existing `imports()` helper already defined in `test_architecture.py`
    - Add a comment citing ARCH-004 and Requirements 2.5, 3.1
    - _Requirements: 2.5, 3.1_
  - [x]* 2.2 Write property test for data-access layer isolation
    - **Property 2: Dependency direction rules hold for every module in each layer**
    - **Validates: Requirements 2.5, 3.1**
  - [x] 2.3 Add `test_process_integration_does_not_depend_on_presentation`
    - Checks `runner.py`, `output_integrity.py`, `process_control.py` for forbidden imports: `typer`, `jinja2`, `driftdungeon.cli`, `driftdungeon.report`, `driftdungeon.report_presenter`
    - Add a comment citing ARCH-003 and Requirements 2.6, 3.2
    - _Requirements: 2.6, 3.2_
  - [x]* 2.4 Write property test for process-integration layer isolation
    - **Property 2: Dependency direction rules hold for every module in each layer**
    - **Validates: Requirements 2.6, 3.2**
  - [x] 2.5 Add `test_domain_models_have_no_internal_layer_dependencies`
    - Checks `models.py` and `errors.py` import no other `driftdungeon.*` module
    - Add a comment citing ARCH-003 and Requirements 2.4, 3.3
    - _Requirements: 2.4, 3.3_
  - [x]* 2.6 Write property test for domain model isolation
    - **Property 2: Dependency direction rules hold for every module in each layer**
    - **Validates: Requirements 2.4, 3.3**
  - [x] 2.7 Add `test_kafka_adapter_bounded_imports`
    - Checks `kafka_adapter.py` imports only `driftdungeon.io`, `driftdungeon.models`, `driftdungeon.errors`, `driftdungeon.artifact_io` within the `driftdungeon` namespace
    - Add a comment citing ARCH-003 and Requirements 2.7, 3.4
    - _Requirements: 2.7, 3.4_
  - [x] 2.8 Add `test_all_public_fault_injectors_are_registered`
    - Parses each of the five injector files in `faults/` (duplicates.py, late_arrival.py, timezone.py, schema.py, null_injection.py) and verifies each calls `register_injector` exactly once using AST inspection
    - Add a comment citing ARCH-007 and Requirements 3.5
    - _Requirements: 3.5_
  - [x]* 2.9 Write property test for fault injector completeness
    - **Property 4: Fault injector registry is complete and non-duplicate**
    - **Validates: Requirements 3.5**
  - [x] 2.10 Add `test_pipeline_spec_shell_default_is_false`
    - Parses `models.py` and finds the `PipelineSpec` class definition; verifies the `shell` field has a default of `False` using AST inspection of keyword argument defaults
    - Add a comment citing ARCH-017 and Requirements 3.6, 7.4
    - _Requirements: 3.6, 7.4_
  - [x]* 2.11 Write property test for shell default safety
    - **Property 5: PipelineSpec shell default is False**
    - **Validates: Requirements 3.6, 7.4**

- [x] 3. Checkpoint — run full offline suite after guardrail extensions
  - Run `python -m pytest -m "not integration" --tb=short` and confirm all pre-existing tests still pass and all new guardrail tests pass
  - Run `python -m ruff check .` and `python -m ruff format --check .`
  - Record exact test count; it must be ≥ 83 + count of new non-optional tests added
  - Ensure all tests pass; ask the user if questions arise.
  - _Requirements: 3.7, 3.8, 8.1, 8.2, 8.3_

- [x] 4. Apply narrow refactors for any confirmed P0/P1 violations
  - [x] 4.1 Identify all FAIL findings from the import analysis in task 1
    - Review the cross-layer import sets found in task 1
    - Classify each violation as P0, P1, or P2 using the severity rubric from the design
    - Document each finding with specific file:line evidence
    - _Requirements: 2.8, 5.1_
  - [x] 4.2 Apply narrow refactor for each confirmed P0/P1 violation
    - For each P0/P1 finding: apply the minimum source change that removes the illegal import without changing public function signatures or adding external dependencies
    - Write a regression test in `tests/test_architecture.py` or the relevant test module that would fail if the violation were re-introduced
    - Re-run the full offline suite after each fix to confirm no regressions
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_
  - [x]* 4.3 Write property test confirming refactor non-regression
    - **Property 6: Offline test suite is non-regressive under any audit refactor**
    - **Validates: Requirements 5.2, 5.3, 8.1, 8.3**
  - [x]* 4.4 Write property test confirming regression tests cover violations
    - **Property 7: Every confirmed P0/P1 violation has a named regression test**
    - **Validates: Requirements 5.1, 5.3**

- [x] 5. Checkpoint — confirm violation fixes and final test baseline
  - Run `python -m pytest -m "not integration" --tb=short` and record final passing count
  - Run `python -m ruff check .` and `python -m ruff format --check .`
  - Confirm every P0/P1 violation has a regression test and is now PASS in the matrix
  - Ensure all tests pass; ask the user if questions arise.
  - _Requirements: 5.2, 5.3, 8.1, 8.2_

- [x] 6. Update `docs/architecture/architecture-audit.md` with fresh evidence
  - Update the module map table to reflect the current 20-module layout (including `artifact_lifecycle.py`, `output_integrity.py`, `process_control.py`, `report_publication.py`, `pointers.py`)
  - Update the Mermaid flowchart to match the current dependency graph
  - Update the findings table: mark resolved findings, add any new findings from this audit
  - Update the commands-and-results table with the actual outputs from tasks 1, 3, and 5
  - Write fresh evidence for every PASS claim; do not copy from the prior audit without re-verification
  - _Requirements: 4.1, 4.2, 4.6, 8.5, 8.6_

- [x] 7. Update `docs/architecture/architecture-compliance-matrix.md` with fresh status
  - Verify every one of the 31 ARCH-NNN rules against the current source tree (re-read the relevant modules; do not carry over prior status without checking)
  - For each rule with status PASS: include a specific file:line reference or named test function name from the current test run
  - For each rule with status FAIL: include the specific file, line, and import or construct that is the violation
  - For each rule with status NOT_APPLICABLE: include the architectural reason
  - For each rule with status UNKNOWN or UNVERIFIED: include the specific environment requirement for the check
  - Confirm row count equals 31 (ARCH-001 through ARCH-031)
  - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6_

- [x] 8. Update `docs/architecture/compliance-report.md` with fresh 20-concept assessment
  - Re-assess all 20 system-design concepts against the current source tree; do not copy prior assessments without re-verification
  - For every N/A concept: include the specific architectural reason
  - For every PASS concept: include source file references and evidence
  - For every DEFERRED concept: state the specific condition under which it becomes applicable
  - For every UNVERIFIED concept: state what runtime check is required
  - Update the five-layer compliance status table with current evidence
  - Ensure no concept is marked PASS without a verifiable source reference or test result from this audit
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_

- [x] 9. Final checkpoint — complete verification pass
  - Run `python -m pytest -m "not integration" --tb=short` and record exact final count
  - Run `python -m ruff check .` and `python -m ruff format --check .`
  - Verify all three compliance documents are updated and internally consistent (no contradictions between matrix, audit, and report)
  - Record the summary of: total tests passing, any new findings added, any findings resolved, any FAIL rules remaining
  - Ensure all tests pass; ask the user if questions arise.
  - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

## Notes

- Tasks marked with `*` are optional property-based tests and can be skipped for a faster audit run
- All non-optional tasks must be completed before updating any compliance document
- The pre-audit baseline is 83 passing offline tests; this count must not decrease at any checkpoint
- Do NOT fabricate evidence — if a check cannot run here, mark UNKNOWN/UNVERIFIED and state the requirement
- Do NOT copy from prior docs without re-reading and re-verifying the relevant source
- Narrow refactors (task 4.2) must each be followed immediately by a full offline suite run before the next refactor is started
- Property tests in this spec validate the audit tooling (the AST guardrail functions), not the production feature code

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "2.3", "2.5", "2.7", "2.8", "2.10"] },
    { "id": 2, "tasks": ["2.2", "2.4", "2.6", "2.9", "2.11"] },
    { "id": 3, "tasks": ["3"] },
    { "id": 4, "tasks": ["4.1"] },
    { "id": 5, "tasks": ["4.2"] },
    { "id": 6, "tasks": ["4.3", "4.4"] },
    { "id": 7, "tasks": ["5"] },
    { "id": 8, "tasks": ["6", "7", "8"] },
    { "id": 9, "tasks": ["9"] }
  ]
}
```
