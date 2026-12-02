# Requirements Document

## Introduction

This document specifies the requirements for a full architecture compliance audit of the
DriftDungeon Python CLI tool. The audit applies two protocols: the Five-Layer Architecture
Compliance Audit and the System Design Compliance Protocol (20-concept table). It produces
updated evidence documents, extends the existing AST-based guardrail test suite in
`tests/test_architecture.py`, and applies narrow safe refactors for any confirmed P0/P1
violations. All existing offline tests (currently 83 passing) must remain passing after
every change.

---

## Glossary

- **AST_Checker**: The module-inspection functions and test functions in `tests/test_architecture.py` that use Python's `ast` module to enforce dependency-direction and security rules.
- **Audit_Protocol**: The combined application of the Five-Layer Architecture Compliance Audit and the System Design Compliance Protocol to the DriftDungeon source tree.
- **Compliance_Matrix**: The document `docs/architecture/architecture-compliance-matrix.md` containing one row per ARCH-NNN rule with status, evidence, severity, and remediation.
- **Compliance_Report**: The document `docs/architecture/compliance-report.md` containing the 20-concept system-design assessment and the five-layer status table.
- **Architecture_Audit**: The document `docs/architecture/architecture-audit.md` containing the full audit narrative, module map, flow diagram, findings table, and verification command results.
- **Layer**: One of the five architectural tiers — Presentation, Business_Services, Process_Integration, Data_Access, Storage — plus Domain_Models (shared) and External_Adapters.
- **Guardrail_Test**: A test function in `tests/test_architecture.py` that uses AST inspection to enforce a specific forbidden-import or security rule.
- **Finding**: A confirmed architectural rule violation with a file:line evidence reference and a severity label (P0 through P2).
- **Narrow_Refactor**: A source change that resolves one confirmed violation without altering public function signatures, adding external dependencies, or touching unrelated code.
- **Offline_Suite**: The test run executed as `python -m pytest -m "not integration"`, excluding tests that require a live Kafka/Redpanda broker.
- **PASS**: The rule is currently met; a verifiable source reference or named passing test exists.
- **FAIL**: A confirmed unresolved violation exists with specific file:line evidence.
- **NOT_APPLICABLE**: The rule does not apply to this architecture; the architectural reason is stated.
- **UNKNOWN**: The applicable behavior cannot be checked without an external runtime.
- **UNVERIFIED**: The source code is correct but the claim requires a CI or runtime run to confirm.

---

## Requirements

### Requirement 1: Module Discovery and Layer Classification

**User Story:** As an auditor, I want every source module classified into the correct architectural layer, so that dependency-direction checks are grounded in the actual code structure.

#### Acceptance Criteria

1. THE Audit_Protocol SHALL classify every `.py` file in `src/driftdungeon/` (including `faults/` subdirectory) into exactly one of: Presentation, Business_Services, Process_Integration, Data_Access, External_Adapters, or Domain_Models.
2. THE Audit_Protocol SHALL assign layers according to the module-to-layer table defined in the design document: `cli.py`, `__main__.py`, `report.py`, `report_presenter.py`, `report_publication.py`, and `templates/` to Presentation; `scenario_runner.py`, `corrupt.py`, `assertions.py`, `pointers.py`, and `faults/` to Business_Services; `runner.py`, `output_integrity.py`, and `process_control.py` to Process_Integration; `artifact_io.py`, `io.py`, `config.py`, and `artifact_lifecycle.py` to Data_Access; `kafka_adapter.py` to External_Adapters; `models.py` and `errors.py` to Domain_Models.
3. THE Audit_Protocol SHALL extract all import statements from each module by parsing its AST using `ast.parse` and `ast.walk`, collecting both `ast.Import` and `ast.ImportFrom` nodes.
4. WHEN a new `.py` file is found in `src/driftdungeon/` that does not match any known layer assignment, THE Audit_Protocol SHALL flag it as UNKNOWN and require an explicit layer decision before the audit is considered complete.

---

### Requirement 2: Dependency Direction Enforcement

**User Story:** As a maintainer, I want the actual import graph verified against permitted dependency directions, so that cross-layer violations are detected and not silently ignored.

#### Acceptance Criteria

1. THE Audit_Protocol SHALL verify that no module in Business_Services, Process_Integration, or Data_Access imports `typer`, `jinja2`, `driftdungeon.cli`, or `driftdungeon.report`.
2. THE Audit_Protocol SHALL verify that no module in Presentation imports `driftdungeon.faults`, `driftdungeon.faults.*` (any sub-module), or `subprocess` directly (except through `runner.py` which is Process_Integration).
3. THE Audit_Protocol SHALL verify that no Presentation module imports `driftdungeon.io` directly (the CLI delegates I/O through service modules, not directly).
4. THE Audit_Protocol SHALL verify that `models.py` and `errors.py` import no other `driftdungeon.*` module (domain models are a pure dependency root).
5. THE Audit_Protocol SHALL verify that `artifact_io.py`, `io.py`, `config.py`, and `artifact_lifecycle.py` import neither Presentation modules nor Business_Services modules.
6. THE Audit_Protocol SHALL verify that `runner.py`, `output_integrity.py`, and `process_control.py` import neither Presentation modules (`typer`, `jinja2`, `driftdungeon.cli`, `driftdungeon.report`) nor fault-specific implementation modules.
7. THE Audit_Protocol SHALL verify that `kafka_adapter.py` imports only from `driftdungeon.io`, `driftdungeon.models`, `driftdungeon.errors`, and `driftdungeon.artifact_io` within the `driftdungeon` namespace.
8. WHEN any dependency direction rule is violated, THE Audit_Protocol SHALL record it as a Finding with the specific importer file, imported module name, and severity.

---

### Requirement 3: AST Guardrail Test Extension

**User Story:** As a developer, I want automated AST-based tests that enforce every identified forbidden-import category, so that future changes cannot accidentally re-introduce layer violations.

#### Acceptance Criteria

1. THE AST_Checker SHALL contain a test function `test_data_access_does_not_depend_on_presentation_or_business_services` that verifies `artifact_io.py`, `io.py`, `config.py`, and `artifact_lifecycle.py` do not import from Presentation or Business_Services modules.
2. THE AST_Checker SHALL contain a test function `test_process_integration_does_not_depend_on_presentation` that verifies `runner.py`, `output_integrity.py`, and `process_control.py` do not import `typer`, `jinja2`, `driftdungeon.cli`, or `driftdungeon.report`.
3. THE AST_Checker SHALL contain a test function `test_domain_models_have_no_internal_layer_dependencies` that verifies `models.py` and `errors.py` import no other `driftdungeon.*` module.
4. THE AST_Checker SHALL contain a test function `test_kafka_adapter_bounded_imports` that verifies `kafka_adapter.py` imports no Presentation or Business_Services module within the `driftdungeon` namespace.
5. THE AST_Checker SHALL contain a test function `test_all_public_fault_injectors_are_registered` that verifies each of the five fault injector files in `faults/` calls `register_injector` exactly once.
6. THE AST_Checker SHALL contain a test function `test_pipeline_spec_shell_default_is_false` that verifies the default value of the `shell` field in `PipelineSpec` (in `models.py`) is `False`.
7. WHEN any new Guardrail_Test is added, THE Offline_Suite SHALL pass all pre-existing tests unchanged (the new tests are additive, not replacements).
8. WHEN a Guardrail_Test is added for a rule that has no current violation, THE Guardrail_Test SHALL pass immediately against the current source tree.

---

### Requirement 4: Compliance Matrix Update

**User Story:** As an auditor, I want the compliance matrix refreshed with current source evidence, so that it accurately reflects the present state of the codebase rather than a previous audit's findings.

#### Acceptance Criteria

1. THE Compliance_Matrix SHALL contain one row for each of the 31 ARCH-NNN rules (ARCH-001 through ARCH-031), with no rule omitted.
2. WHEN a rule's status is PASS, THE Compliance_Matrix SHALL include a specific file:line reference or named test function as evidence.
3. WHEN a rule's status is FAIL, THE Compliance_Matrix SHALL include the specific file, line, and import or construct that constitutes the violation.
4. WHEN a rule's status is NOT_APPLICABLE, THE Compliance_Matrix SHALL include the architectural reason (e.g., "No HTTP server exists; local CLI only").
5. WHEN a rule's status is UNKNOWN or UNVERIFIED, THE Compliance_Matrix SHALL state the specific external runtime or environment required to perform the check.
6. THE Compliance_Matrix SHALL reflect the actual source tree at the time of the audit run, not copy-pasted from a previous audit without re-verification.

---

### Requirement 5: Safe Refactoring of Confirmed Violations

**User Story:** As a maintainer, I want confirmed P0/P1 violations fixed narrowly, so that the architecture is correct without introducing unrelated changes or regressions.

#### Acceptance Criteria

1. WHEN a Finding with severity P0 or P1 is confirmed with file:line evidence, THE Audit_Protocol SHALL apply a Narrow_Refactor that resolves that specific violation.
2. WHEN a Narrow_Refactor is applied, THE Offline_Suite SHALL pass with at least as many tests as the pre-refactor baseline (83 tests as of the last verified run).
3. WHEN a Narrow_Refactor is applied, THE Audit_Protocol SHALL add a regression test to `tests/test_architecture.py` or the relevant test module that would fail if the violation were re-introduced.
4. THE Narrow_Refactor SHALL NOT change any public function signatures that are called from outside the modified module.
5. THE Narrow_Refactor SHALL NOT add any new external package dependencies not already declared in `pyproject.toml`.
6. WHEN no P0/P1 violations are found, THE Audit_Protocol SHALL document this explicitly in the Architecture_Audit with the evidence that was checked.

---

### Requirement 6: 20-Concept System Design Report

**User Story:** As a reviewer, I want all 20 system-design concepts assessed against the actual CLI architecture, so that the report reflects real trade-offs rather than a web-service template.

#### Acceptance Criteria

1. THE Compliance_Report SHALL assess all 20 system-design concepts from the protocol, with no concept omitted.
2. WHEN a concept is N/A for this architecture (e.g., Load balancing, CDNs, Consensus), THE Compliance_Report SHALL state the specific architectural reason (e.g., "No server, instances, or health endpoint").
3. WHEN a concept applies (e.g., Idempotency, Observability, Message queues), THE Compliance_Report SHALL include source file references and a status of PASS, DEFERRED, or UNVERIFIED.
4. WHEN a concept is DEFERRED, THE Compliance_Report SHALL describe the specific condition under which it becomes applicable (e.g., "Revisit if Kafka is used beyond local snapshots").
5. THE Compliance_Report SHALL not assert PASS for any concept that requires an external runtime check that was not actually run during this audit.
6. THE Compliance_Report SHALL include the five-layer compliance status table mapping each layer to its actual modules, status, and evidence boundary.

---

### Requirement 7: Security and Template Checks

**User Story:** As a security reviewer, I want all browser-facing templates and serialization paths verified against known unsafe patterns, so that the offline HTML report cannot be a vector for injection or data leakage.

#### Acceptance Criteria

1. THE AST_Checker SHALL verify that `templates/report.js` contains none of the following patterns: `fetch(`, `XMLHttpRequest`, `WebSocket(`, `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval(`, `new Function(`, `import(`.
2. THE AST_Checker SHALL verify that `report.py` calls `select_autoescape` and that only bundled static assets (`css`, `javascript`) are wrapped in `Markup()`, never user-supplied report data.
3. THE Audit_Protocol SHALL verify that no `.py` file in `src/driftdungeon/` contains `yaml.load` (without `Loader=`), `eval(`, or `exec(` as a bare call.
4. THE Audit_Protocol SHALL verify that `PipelineSpec` in `models.py` defaults `shell` to `False`.
5. WHEN the Audit_Protocol finds a Kafka credential field, THE Audit_Protocol SHALL verify that the field is not serialized into any report template or HTML output.

---

### Requirement 8: Verification Gate

**User Story:** As a CI engineer, I want a reproducible verification pass that confirms all checks pass, so that the audit result is trustworthy and repeatable.

#### Acceptance Criteria

1. THE Audit_Protocol SHALL run `python -m pytest -m "not integration"` and record the exact count of passing tests, deselected tests, and any failures.
2. THE Audit_Protocol SHALL run `python -m ruff check .` and `python -m ruff format --check .` and record whether both pass.
3. WHEN the Offline_Suite reports fewer passing tests than the pre-audit baseline of 83, THE Audit_Protocol SHALL treat this as a blocking failure before updating any compliance document.
4. WHEN ruff check or format reports any issue, THE Audit_Protocol SHALL fix the issue before treating the audit as complete.
5. THE Architecture_Audit document SHALL include a commands-and-results table recording the actual output of every verification command run during the audit.
6. IF a check cannot be run in the current environment (e.g., live Kafka, GitHub Actions, OS sandbox), THE Architecture_Audit SHALL mark the corresponding rule UNKNOWN or UNVERIFIED with the specific environment requirement stated.
