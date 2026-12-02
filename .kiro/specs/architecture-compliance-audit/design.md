# Design Document: Architecture Compliance Audit

## Overview

Perform a fresh end-to-end architecture compliance audit of the DriftDungeon Python CLI tool,
applying both the Five-Layer Architecture Compliance Audit protocol and the System Design
Compliance Protocol (20-concept table). The audit reads every source module with fresh eyes,
re-runs all verifiable checks, produces three updated evidence documents, extends the existing
AST-based guardrail test suite, and applies narrow safe refactors for any confirmed P0/P1
violations discovered during the audit.

This is not a web application audit. The correct five-layer mapping for this CLI is:
Presentation → Business Services → Process Integration → Data Access → Storage/External Adapters.
Every compliance decision must be grounded in evidence from the actual source tree, not
projected from a web-service template.

---

## Architecture

### Actual Module Map (as of current working tree)

```mermaid
graph TD
    subgraph Presentation["Presentation / External Interface"]
        CLI["cli.py + __main__.py\n(Typer commands, exit codes)"]
        RPT["report.py\n(Jinja HTML + JSON rendering)"]
        RPR["report_presenter.py\n(Jinja filters)"]
        RPB["report_publication.py\n(atomic pair swap, recovery)"]
        TPL["templates/\n(report.html, report.css, report.js)"]
    end

    subgraph Business["Business Services"]
        SR["scenario_runner.py\n(full experiment orchestration)"]
        CRP["corrupt.py\n(fault composition driver)"]
        FLT["faults/\n(5 injectors: duplicate, late_arrival,\ntimezone, schema, null_injection)"]
        ASS["assertions.py\n(JSON Pointer evaluation)"]
        PTR["pointers.py\n(RFC 6901 pointer resolution)"]
    end

    subgraph Process["Process Integration"]
        RNR["runner.py\n(subprocess launch, timeout, log capture)"]
        OI["output_integrity.py\n(post-eval rehash)"]
        PC["process_control.py\n(cross-platform process tree termination)"]
    end

    subgraph DataAccess["Data Access"]
        AIO["artifact_io.py\n(bounded reads, atomic write, OS lease)"]
        IO["io.py\n(JSONL read/write, SHA-256)"]
        CFG["config.py\n(YAML scenario loading + Pydantic validation)"]
        ALC["artifact_lifecycle.py\n(run evidence cleanup)"]
    end

    subgraph Storage["Storage / External Adapters"]
        FS[("Local filesystem\nJSONL, JSON, YAML, HTML artifacts")]
        KA["kafka_adapter.py\n(optional bounded Kafka/Redpanda snapshot)"]
        KF[("External Kafka/Redpanda broker")]
    end

    subgraph Domain["Domain Models"]
        MDL["models.py\n(Pydantic StrictModel hierarchy)\nerrors.py (domain error hierarchy)"]
    end

    CLI --> CFG
    CLI --> SR
    CLI --> CRP
    CLI --> RPT
    CLI --> ALC
    SR --> CRP
    SR --> RNR
    SR --> RPT
    SR --> OI
    CRP --> FLT
    CRP --> IO
    RNR --> ASS
    RNR --> OI
    RNR --> PC
    RPT --> RPR
    RPT --> RPB
    RPT --> AIO
    AIO --> FS
    IO --> AIO
    IO --> FS
    CFG --> AIO
    KA --> IO
    KA --> KF
```

### Dependency Direction Rules

```
Presentation  ──→  Business Services  ──→  Data Access  ──→  Storage
                   Process Integration ──→  Data Access
Presentation  ──→  Data Access (report artifact reads only)
Domain Models: depended upon by all layers; depends on nothing internal
```

**Forbidden cross-layer imports** (enforced by AST guardrails in `test_architecture.py`):
- Business/Process/Data-Access modules must not import `typer`, `jinja2`, `driftdungeon.cli`, `driftdungeon.report`
- Presentation modules must not import `driftdungeon.faults.*`, `subprocess` (directly), `driftdungeon.io` (from CLI)
- Templates JavaScript must not contain `fetch(`, `XMLHttpRequest`, `innerHTML`, `eval(`, or any network/privileged DOM API
- Source-wide: `yaml.load` (bare), `eval`, `exec` are forbidden

---

## Components and Interfaces

### Component 1: Five-Layer Compliance Checker (audit process)

**Purpose**: Discover which modules belong to which layer, trace dependencies against the
permitted direction map, and produce a verdict per rule in the 31-rule matrix.

**Interface** (the audit itself executes this process):
```python
def audit_layer_compliance(source_root: Path) -> ComplianceMatrix:
    """
    For each module in source_root:
      - classify into one of 5 layers by known module-to-layer assignment
      - parse imports with ast.parse + ast.walk
      - for each import, check against forbidden cross-layer rules
      - classify result: PASS | FAIL | NOT_APPLICABLE | UNKNOWN | UNVERIFIED
    Returns: row per ARCH-NNN rule with status, evidence, severity, remediation
    """
```

**Responsibilities**:
- Read every `.py` in `src/driftdungeon/` including `faults/` subdirectory
- Parse with `ast.parse`; collect `ast.Import` and `ast.ImportFrom` module names
- Apply the layer assignment table to each importer and imported module
- Compare against the dependency direction rules
- Produce evidence strings quoting actual file/line references

---

### Component 2: AST Guardrail Tests (automated enforcement)

**Purpose**: Enforce dependency-direction rules, browser security, and serialization safety
as executable regression tests in `tests/test_architecture.py`.

**Current coverage** (5 existing tests):
1. `test_business_and_storage_layers_do_not_depend_on_interfaces` — forbids `typer`, `jinja2`, `driftdungeon.report`, `driftdungeon.cli` in non-presentation modules
2. `test_presentation_does_not_bypass_domain_services` — forbids direct fault/subprocess imports in CLI/report; forbids `driftdungeon.io` in CLI
3. `test_report_javascript_has_no_network_or_html_injection_surface` — 10 forbidden browser patterns
4. `test_report_autoescape_is_enabled_and_only_static_assets_are_safe` — Jinja autoescape + Markup usage
5. `test_source_has_no_unsafe_deserialization_or_shell_default` — forbids `yaml.load`, `eval`, `exec`

**Gaps to fill in this audit** (new tests to add):
- `test_data_access_does_not_depend_on_presentation_or_business_services` — `artifact_io.py`, `io.py`, `config.py`, `artifact_lifecycle.py` must not import from presentation or business-service modules
- `test_process_integration_does_not_depend_on_presentation` — `runner.py`, `output_integrity.py`, `process_control.py` must not import `typer`/`jinja2`/CLI/report
- `test_domain_models_have_no_internal_layer_dependencies` — `models.py`, `errors.py` must not import any other `driftdungeon.*` module
- `test_kafka_adapter_does_not_import_presentation_or_business_services` — `kafka_adapter.py` limited to `io.py`, `models.py`, `errors.py`, `artifact_io.py`
- `test_all_public_fault_injectors_are_registered` — the five injectors in `faults/` each call `register_injector` exactly once
- `test_no_shell_true_default_in_pipeline_spec` — `models.py` PipelineSpec must not set `shell=True` as default
- `test_error_hierarchy_completeness` — every module raises only subclasses of `DriftDungeonError` (not bare `Exception`, `ValueError`, `OSError` escaping the boundary)

---

### Component 3: 31-Rule Compliance Matrix

**Purpose**: Provide a per-rule status table covering all discovered architectural rules.

**Rule categories**:
- Dependency and interface rules (ARCH-001 through ARCH-010)
- Security and trust boundary rules (ARCH-011 through ARCH-020)
- Data integrity and concurrency rules (ARCH-021 through ARCH-025)
- Operational and packaging rules (ARCH-026 through ARCH-031)

**Status vocabulary**:
- `PASS` — current source evidence shows the rule is met; a relevant test exists or check ran
- `FAIL` — confirmed unresolved violation with specific file/line evidence
- `NOT_APPLICABLE` — the rule does not apply; architectural reason stated
- `UNKNOWN` — the check requires an external runtime not available here
- `UNVERIFIED` — the code is correct but the claim requires a CI/runtime run to confirm

---

### Component 4: 20-Concept System Design Report

**Purpose**: Assess every concept from the System Design Compliance Protocol against the actual
CLI architecture with real evidence.

**Concept mapping** (applying protocol to actual CLI, not a web service):

| # | Concept | CLI disposition |
|---|---|---|
| 1 | DNS | Applies to Kafka adapter only; `localhost` resolution verified with real Redpanda |
| 2 | Load balancing | N/A — no server, instances, or health endpoint |
| 3 | CDNs | N/A — self-contained local HTML; no hosted assets |
| 4 | Caching | N/A — fresh unique artifacts per run; no application cache |
| 5 | Rate limiting | N/A for HTTP 429; local bounds apply (byte/record/poll/timeout limits) |
| 6 | Horizontal scaling | N/A for service scaling; local OS lease coordinates cooperating local publishers |
| 7 | SQL vs NoSQL | N/A as app storage; JSONL/JSON rationale documented; example DuckDB is pipeline-only |
| 8 | Indexing | N/A for app paths; demo DuckDB EXPLAIN produces ORDER_BY→HASH_GROUP_BY→PROJECTION→COLUMN_DATA_SCAN |
| 9 | ACID transactions | N/A for DB ACID; local crash recovery via journal+hash+pair swap applies |
| 10 | Replication | DEFERRED — no DR/backup implementation; operator owns filesystem backups |
| 11 | Sharding | DEFERRED — 1 GiB/1M-record local bounds; no distributed store |
| 12 | Consistent hashing | N/A — no distributed keys or owned partitions |
| 13 | CAP theorem | N/A — no application-owned distributed state |
| 14 | Eventual consistency | N/A — no replicas or stale-read API |
| 15 | Consensus | N/A — no leader election or distributed lock |
| 16 | Message queues | PASS for bounded local snapshot; advanced semantics DEFERRED |
| 17 | Idempotency | PASS — repeated-run determinism, unique run dirs, no pipeline retry |
| 18 | Microservices | N/A — modular CLI with AST-enforced boundaries |
| 19 | Circuit breakers | DEFERRED — explicit timeout+fail is sufficient for single bounded runs |
| 20 | Observability | PASS — exit codes, structured JSON report, durations, assertion results, bounded log tails, hashes |

---

## Data Models

### Audit Evidence Record

```python
class RuleStatus:
    id: str                  # e.g. "ARCH-001"
    description: str         # human-readable rule statement
    status: Literal["PASS", "FAIL", "NOT_APPLICABLE", "UNKNOWN", "UNVERIFIED"]
    severity: Literal["P0", "P1", "P2"]
    evidence: str            # file:line references or "N/A" with reason
    remediation: str         # applied fix or "N/A"
```

### Concept Assessment Record

```python
class ConceptAssessment:
    number: int              # 1-20
    concept: str             # e.g. "DNS"
    status: Literal["PASS", "N/A", "DEFERRED", "UNVERIFIED"]
    evidence: str            # source reference or architectural reason
    notes_risks: str         # operational caveats
```

---

## Algorithmic Pseudocode

### Main Audit Algorithm

```pascal
ALGORITHM run_full_audit(source_root, test_file, docs_dir)
INPUT: source_root = Path("src/driftdungeon/")
       test_file = Path("tests/test_architecture.py")
       docs_dir = Path("docs/architecture/")
OUTPUT: Updated docs_dir/*.md and test_file

BEGIN
  // Phase 1: Discover real structure
  modules ← list all .py files under source_root
  FOR each module IN modules DO
    layer ← classify_module(module.name)
    deps ← extract_imports_via_ast(module)
  END FOR

  // Phase 2: Check dependency direction rules
  violations ← []
  FOR each (importer, imported) IN all_import_pairs DO
    IF violates_direction_rules(importer.layer, imported.layer) THEN
      violations.append(Finding(importer, imported, severity))
    END IF
  END FOR

  // Phase 3: Run existing test suite to establish baseline
  ASSERT pytest_offline_suite_passes()
  baseline_count ← count_passing_tests()

  // Phase 4: Extend AST guardrail tests for identified gaps
  FOR each gap_test IN identified_new_guardrails DO
    write_test_function(test_file, gap_test)
  END FOR

  // Phase 5: Run security checks
  FOR each path IN source_root.rglob("*.py") DO
    check_no_yaml_load(path)
    check_no_eval_exec(path)
    check_no_shell_default_true(path)
  END FOR
  FOR JS file IN templates DO
    check_no_network_dom_sinks(JS_file)
  END FOR

  // Phase 6: Apply safe refactors for confirmed P0/P1 violations
  FOR each violation IN violations WHERE severity IN {"P0", "P1"} DO
    apply_narrow_refactor(violation)
    write_regression_test(violation)
  END FOR

  // Phase 7: Re-run full test suite — all pre-existing tests must still pass
  ASSERT pytest_offline_suite_passes()
  ASSERT count_passing_tests() >= baseline_count

  // Phase 8: Produce compliance documents
  write_architecture_audit_md(docs_dir, findings, evidence)
  write_compliance_matrix_md(docs_dir, rule_statuses)
  write_compliance_report_md(docs_dir, concept_assessments, five_layer_table)

  RETURN all_documents_updated AND all_tests_pass
END
```

**Preconditions**:
- Working tree is on a known commit; `pytest -m "not integration"` currently passes (83 tests)
- `ruff check .` and `ruff format --check .` pass
- No external Kafka broker required for core audit

**Postconditions**:
- All pre-existing offline tests still pass
- New guardrail tests pass
- Docs reflect fresh evidence (no stale copy-paste from prior audit)
- Any P0/P1 violation has a regression test and narrow fix

**Loop Invariants**:
- Each module is assigned exactly one layer
- Each rule receives exactly one status value
- No finding is closed by removing a negative test

---

### Module Layer Classification Algorithm

```pascal
ALGORITHM classify_module(module_name)
INPUT: module_name: str
OUTPUT: layer: Layer

BEGIN
  MATCH module_name WITH
    | "cli" | "__main__" | "report" | "report_presenter" |
      "report_publication" | templates/*         → RETURN Presentation
    | "scenario_runner" | "corrupt" | "assertions" |
      "pointers" | faults/*                      → RETURN BusinessServices
    | "runner" | "output_integrity" | "process_control" → RETURN ProcessIntegration
    | "artifact_io" | "io" | "config" |
      "artifact_lifecycle"                        → RETURN DataAccess
    | "kafka_adapter"                             → RETURN ExternalAdapter
    | "models" | "errors"                         → RETURN DomainModels
    | OTHERWISE                                   → RETURN UNKNOWN (flag for review)
  END MATCH
END
```

---

### Import Extraction Algorithm

```pascal
ALGORITHM extract_imports_via_ast(path)
INPUT: path: Path to .py file
OUTPUT: deps: set[str] of imported module names

BEGIN
  tree ← ast.parse(path.read_text(encoding="utf-8"))
  deps ← {}
  FOR each node IN ast.walk(tree) DO
    IF node IS ast.Import THEN
      deps.update(alias.name FOR alias IN node.names)
    ELSE IF node IS ast.ImportFrom AND node.module IS NOT NULL THEN
      deps.add(node.module)
    END IF
  END FOR
  RETURN deps
END
```

---

## Key Functions with Formal Specifications

### Function: `audit_layer_compliance`

**Preconditions**:
- `source_root` is a readable directory containing `.py` files
- All files are valid Python 3.11+ syntax

**Postconditions**:
- Every module in `source_root` appears in exactly one layer bucket
- Every ARCH-NNN rule has a status of PASS|FAIL|NOT_APPLICABLE|UNKNOWN|UNVERIFIED
- FAIL status appears only when a specific file+line evidence string is provided

**Loop Invariants**:
- After processing each module, `len(classified) == modules_seen`
- No module is classified into more than one layer

---

### Function: `write_regression_test_for_violation`

**Preconditions**:
- A confirmed FAIL finding exists with file+line evidence
- The violation is P0 or P1 severity

**Postconditions**:
- A new test function exists in `tests/test_architecture.py`
- The test currently fails only if the violation is re-introduced
- The existing 83 passing tests are unaffected

---

### Function: `apply_narrow_refactor`

**Preconditions**:
- Violation is confirmed P0 or P1 with specific file+line reference
- The refactor does not change public function signatures visible to callers
- The fix does not add new external dependencies

**Postconditions**:
- The specific violation is resolved
- All pre-existing tests pass
- The regression test for this violation now passes
- No new FAIL findings are introduced

---

## Example Usage

```python
# Running the audit verification pass (what the implementation task does)

import ast
from pathlib import Path

SOURCE = Path("src/driftdungeon")

# 1. Extract imports from each module
def imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    result: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            result.add(node.module)
    return result

# 2. Example new guardrail test
def test_data_access_does_not_depend_on_presentation_or_business_services() -> None:
    data_access = {"artifact_io.py", "io.py", "config.py", "artifact_lifecycle.py"}
    forbidden = {
        "typer", "jinja2",
        "driftdungeon.cli", "driftdungeon.report", "driftdungeon.report_presenter",
        "driftdungeon.report_publication",
        "driftdungeon.scenario_runner", "driftdungeon.corrupt",
        "driftdungeon.assertions", "driftdungeon.runner",
    }
    for path in SOURCE.glob("*.py"):
        if path.name in data_access:
            deps = imports(path)
            for dep in forbidden:
                assert dep not in deps, f"{path.name} illegally imports {dep}"

# 3. Run the full offline test suite as a gate
# python -m pytest -m "not integration" --tb=short
# Expected: N passed (>= 83 pre-existing + new guardrail tests), 1 deselected
```

---

## Error Handling

### Error Scenario 1: New guardrail test discovers an existing violation

**Condition**: A new AST-based test fails against the current source tree
**Response**: The new test is evidence of a real violation; the fix must be a narrow source
change, not weakening the test
**Recovery**: Apply minimal refactor to remove the illegal import; re-run full suite

### Error Scenario 2: Pre-existing test broken by a refactor

**Condition**: One of the 83 currently passing tests fails after a source change
**Response**: The refactor is incorrect; revert the change
**Recovery**: Re-examine the violation; if the fix requires a larger change, scope it carefully
and document the trade-off

### Error Scenario 3: Check cannot be run in this environment

**Condition**: A rule requires a live Kafka broker, GitHub Actions, or OS sandbox
**Response**: Mark the rule status as `UNKNOWN` or `UNVERIFIED` with the specific environment requirement stated
**Recovery**: Document as an open follow-up; do not fabricate evidence or mark PASS without a real check

### Error Scenario 4: Ruff check or format fails after a code change

**Condition**: `ruff check .` or `ruff format --check .` reports issues
**Response**: Fix the formatting/lint issue before treating the task as complete
**Recovery**: Run `ruff format .` and `ruff check --fix .` where safe; never suppress rules

---

## Testing Strategy

### Unit Testing Approach

Each new guardrail test function must:
- Reference the specific module or file being checked
- Use the existing `imports()` helper already defined in `test_architecture.py`
- Assert the specific forbidden dependency is absent (not just "no forbidden imports exist")
- Include a comment citing the ARCH-NNN rule it enforces

Specific example-based tests:
- Verify `models.py` imports contain no `driftdungeon.*` modules other than `errors`
- Verify `artifact_lifecycle.py` imports do not include `typer` or `driftdungeon.report`
- Verify `faults/__init__.py` registers exactly five fault types

### Property-Based Testing Approach

**Property Test Library**: `hypothesis` (already a transitive dev dependency; can be added to `dev` extras if not present)

**Property 1: Layer classification is exhaustive**
*For any* `.py` file in `src/driftdungeon/`, the `classify_module` function must return a non-UNKNOWN layer. All current modules are accounted for.

**Property 2: Import extraction is a pure function**
*For any* valid Python source file, `extract_imports_via_ast(path)` returns the same set on repeated calls (no side effects, deterministic).

**Property 3: Dependency direction is antisymmetric**
*For any* two distinct layers A and B in the permitted direction map, if A may import B then B must not import A (no circular layer dependencies are permitted).

### Integration Testing Approach

The complete audit gate is:
```bash
python -m pytest -m "not integration" --tb=short
python -m ruff check .
python -m ruff format --check .
```
All three must pass before any audit task is marked complete.

---

## Performance Considerations

- AST-based checks parse files at most once per test run; for ~18 modules this is negligible
- The offline test suite currently completes in well under 10 seconds on the target hardware
- No new runtime dependencies should be added for the audit tooling itself

---

## Security Considerations

The audit itself is security-critical because it validates the tool's own security properties:

- **No fabricated evidence**: Every PASS status requires a verifiable source reference or test name
- **No test weakening**: A failing guardrail test must never be fixed by relaxing the assertion
- **Template JS audit**: The 10 currently-forbidden browser patterns must remain forbidden; the audit may add new patterns if new template code is introduced
- **Secret leakage check**: Confirm no Kafka credentials, pipeline secrets, or environment values appear in report templates, model serializations, or test fixtures
- **Shell injection surface**: Confirm `PipelineSpec.shell` default is `False`; `shell=True` requires explicit opt-in
- **Unsafe deserialization**: `yaml.load` (bare), `eval`, `exec` must remain absent from the entire source tree

---

## Dependencies

**Runtime** (already declared in `pyproject.toml`):
- Python 3.11+
- `typer`, `pydantic`, `PyYAML`, `Jinja2`, `polars`, `duckdb`, `tzdata`

**Dev/audit** (already declared):
- `pytest>=8`, `ruff>=0.6`, `confluent-kafka` (optional), `build`, `pip-audit`

**No new dependencies** are required for the audit tasks. All audit tooling uses stdlib `ast`,
`pathlib`, `hashlib`, and the existing `pytest` runner.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Layer classification is complete and disjoint

*For any* `.py` file in `src/driftdungeon/`, the module classifier assigns exactly one layer,
and no module appears in more than one layer bucket.

**Validates: Requirements 1.1, 1.3**

### Property 2: Dependency direction rules hold for every module in each layer

*For any* module in Business_Services, Process_Integration, Data_Access, or External_Adapters,
its AST import set contains no module from a higher layer (Presentation) and no forbidden
cross-layer pairing. This property is expressed as the complete set of new Guardrail_Tests:
`test_data_access_does_not_depend_on_presentation_or_business_services`,
`test_process_integration_does_not_depend_on_presentation`,
`test_domain_models_have_no_internal_layer_dependencies`,
`test_kafka_adapter_bounded_imports`.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 3.1, 3.2, 3.3, 3.4**

### Property 3: Import extraction is deterministic

*For any* valid `.py` file, repeated calls to the AST import extraction function return the
same set of module name strings (pure function, no side effects).

**Validates: Requirements 1.3**

### Property 4: Fault injector registry is complete and non-duplicate

*For any* of the five known fault types (duplicate, late_arrival, timezone_shift,
schema_mutation, null_injection), exactly one file in `faults/` calls `register_injector`
for that type, and no type is registered more than once.

**Validates: Requirements 3.5**

### Property 5: PipelineSpec shell default is False for all current and future definitions

*For any* definition of `PipelineSpec` in `models.py`, the `shell` field default value is
`False`, never `True`.

**Validates: Requirements 3.6, 7.4**

### Property 6: Offline test suite is non-regressive under any audit refactor

*For any* Narrow_Refactor applied during the audit, the Offline_Suite passes all pre-existing
tests (count ≥ 83) and also passes every new Guardrail_Test added in the same audit.

**Validates: Requirements 3.7, 3.8, 5.2, 5.3, 8.1, 8.3**

### Property 7: Every confirmed P0/P1 violation has a named regression test

*For any* Finding with severity P0 or P1 that is resolved by a Narrow_Refactor, there exists
a named test in `tests/test_architecture.py` or the relevant test module whose assertion would
fail if the specific violation were re-introduced into the source tree.

**Validates: Requirements 5.1, 5.3**
