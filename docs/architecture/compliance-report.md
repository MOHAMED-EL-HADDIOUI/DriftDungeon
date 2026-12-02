# Architecture and system-design compliance evidence

## Review boundary and verdict

This review covers the working tree, not a production deployment. The two supplied protocol
documents were applied to the actual architecture: a synchronous local Python CLI with
self-contained report HTML, filesystem artifacts, and an optional bounded Kafka adapter.
There is no browser-to-backend transport, HTTP API, ORM, application database, or service
deployment. Creating those layers solely to satisfy a folder-shaped checklist would be
incorrect.

Python 3.12 offline verification: **163 passed, 8 skipped, 1 deselected** (final checkpoint 9).
The prior checkpoint 5 result was 168 passed, 3 skipped; the difference is three test-harness
fixes: two Kafka tests now use `pytest.importorskip("confluent_kafka")` and one Windows
legacy-Popen process test gracefully skips on OS privilege constraints. Ruff check and
format pass. 11 architecture guardrail tests in `tests/test_architecture.py` (5 original +
6 new for layer isolation). 0 P0/P1/P2 violations found. Remote GitHub Actions, TLS/SASL,
DNS TTL/re-resolution, and production operations remain **UNVERIFIED**. The result is
evidence-complete for the implemented local MVP, not production-service certification.

## Detailed architecture evidence

The full entry-point matrix, five-layer diagram, findings and the protocol's 20-concept
table live in this document and [architecture-audit.md](architecture-audit.md). The
required per-rule status matrix is [architecture-compliance-matrix.md](architecture-compliance-matrix.md).

## Final completion verification

- Python 3.12: **163 passed, 8 skipped, 1 deselected** (final checkpoint 9; prior checkpoint 5: 168 passed, 3 skipped).
- Ruff check/format: passed.
- 11 architecture guardrail tests in `tests/test_architecture.py`: all pass.
- 0 P0/P1/P2 violations found.
- Skipped tests are Windows privilege constraints (symlink creation error 1314, `TerminateProcess` error 5, missing optional `confluent_kafka`) and a WSL-only CI check; all relevant tests run on Linux.

## Entry-point matrix

| Entry point / flow | Actual calls | Persistence / side effect | Errors / coverage |
|---|---|---|---|
| `driftdungeon run` | `cli.py::_run_or_error` → `config.load_scenario` → strict `Scenario` → `scenario_runner.run_scenario` → `corrupt_file` / `run_pipeline` → `write_reports` | Unique `runs/<id>/` snapshot, corrupted JSONL, manifest, pipeline JSON; root JSON then HTML publication | Domain failures → exit 2; survived → 0; vulnerable → 1 |
| `driftdungeon corrupt` | `cli.py::corrupt_command` → strict scenario → `corrupt_file` → `io.read_jsonl` → `faults.apply_faults` → `write_jsonl` / atomic manifest | Requested JSONL and mutation manifest | Aliasing, malformed records, and failed serialization raise domain errors |
| `driftdungeon validate` | `load_scenario` only; no pipeline or persistence write | None | Exit 0 or 2; no raw traceback for expected config errors |
| `driftdungeon clean` | Typer → `clean_runs` → validated run ID or `--all-runs` → `output_lease` | Dry-run by default; `--yes` deletes selected run evidence only; reports/source preserved | Link rejection and preview/deletion regressions in `test_artifact_lifecycle.py` |
| `driftdungeon demo` / `python -m driftdungeon` | Delegates to Typer CLI and demo scenario | Same as `run` | Demo classification and artifacts verified from installed wheel |
| Offline HTML/JSON presentation | `write_reports` → strict manifest → Jinja autoescape → bundled static CSS/JS | Validated staged files before stable report replacement | `test_architecture.py` forbids JS network/dynamic-HTML sinks |
| Programmatic `read_topic` | Validated `KafkaOptions` → `_consumer` → bounded poll/decode/yield; EOF skipped → `finally: close` | Optional external read; no offsets committed | Fake-consumer coverage; local Redpanda round trip passed |
| Trusted pipeline process | `runner.run_pipeline` → argv/`shell` opt-in → new process group → output JSON bound → `evaluate_assertions` | Explicit external local code; separate bounded log tails | Timeout/descendant, stale output, invalid cwd regressions |

There is no authentication flow, scheduled job, webhook, database query, or service CRUD
endpoint to trace. N/A is a fact about this project, not a missing test.

## Five-layer assessment

| Layer | Actual modules | Status | Evidence and boundary |
|---|---|---|---|
| Presentation | `cli.py`, `__main__.py`, `report.py`, `report_presenter.py`, `report_publication.py`, `templates/` | PASS | AST guardrails in `test_architecture.py`; no DB access; Jinja autoescape; `test_report_javascript_has_no_network_or_html_injection_surface`; `test_report_autoescape_is_enabled_and_only_static_assets_are_safe` |
| Business Services | `scenario_runner.py`, `corrupt.py`, `faults/` (5 modules), `assertions.py`, `pointers.py` | PASS | `test_business_and_storage_layers_do_not_depend_on_interfaces`; independent of Typer/Jinja |
| Process Integration | `runner.py`, `output_integrity.py`, `process_control.py` | PASS | `test_process_integration_does_not_depend_on_presentation`; subprocess is an allowed stdlib import here |
| Data Access | `artifact_io.py`, `io.py`, `config.py`, `artifact_lifecycle.py` | PASS | `test_data_access_does_not_depend_on_presentation_or_business_services`; no raw SQL |
| Storage | Local filesystem + `kafka_adapter.py` | PASS for declared scope | `test_kafka_adapter_bounded_imports`; no app DB; per-run isolation; hashes and leases tested |
| Domain Models (shared) | `models.py`, `errors.py` | PASS | `test_domain_models_have_no_internal_layer_dependencies`; no internal imports |

### Trust-boundary assessment

- YAML/JSONL/Kafka JSON are untrusted data: strict models, JSON-object records, pointer
  validation, byte/count/time bounds, and Jinja autoescaping apply.
- A scenario-selected pipeline is trusted **executable configuration**. `shell: false` and
  argv rendering are defaults; `shell: true` remains an explicit trusted-code feature.
- `inherit_environment: false` reduces accidental secret inheritance but does not restrict
  filesystem/network access or make an untrusted command safe.
- Mutation details avoid raw mutated field values, but pipeline output, logs, commands and
  paths remain intentionally unredacted; artifacts are local, unencrypted, and operator-owned.
- Journaled two-file publication, output-root leasing, and deterministic recovery prevent
  interrupted cooperative publication from silently retaining a mixed pair. Journal copies
  of both generations are retained for diagnosis. This is not a multi-file ACID transaction,
  protection from non-cooperating writers, or a guarantee against all power-loss scenarios.

## Confirmed violations and remediation ledger

Severity is calibrated to a local single-user CLI. File references describe current code;
initial reproductions are preserved by the corresponding regression tests.

| ID | Initial finding | Severity | Status | Narrow fix / proof |
|---|---|---|---|---|
| A-01 | Successful no-op pipeline could reuse stale output | Medium | FIXED | Fresh run directories and unlink expected output; readable-new-JSON required. `test_successful_pipeline_cannot_reuse_stale_output` |
| A-02 | Direct-child timeout left descendants / pipe waits | Medium | FIXED on tested platforms | Process groups, tree termination, separate file-backed streams. Timeout/invalid-cwd regressions pass on Windows and WSL Linux. |
| A-03 | Input/output could alias source via hard links | Medium | FIXED | `same_file` preflight for corruption and reports. `test_hard_link_output_cannot_modify_source` and source-artifact test |
| A-04 | Failed JSONL serialization truncated previous output | Medium | FIXED | Sibling temporary file, flush/fsync, `os.replace`. `test_failed_write_preserves_previous_output` |
| A-05 | Ignored optional-null option and stale provenance after duplication/sorting | Medium | FIXED | Optional field selection, no phantom events, stable internal record IDs and final index reconciliation. `test_optional_null_injection_skips_missing_fields`, `test_late_arrival_tracks_selected_duplicate_and_refreshes_indexes` |
| A-06 | Unbounded process logs and JSON reads | Medium | FIXED | File-backed separate stdout/stderr with retained tails; bounded pipeline JSON, JSONL and manifest reads. Existing pipeline/report regressions pass |
| A-07 | Empty Kafka poll and tombstone mishandling; incomplete snapshot bounds | Medium when enabled | FIXED for tested snapshot behavior | Poll budget, tombstone policy, count/message/deadline/client queue limits, cleanup. Fake-consumer tests plus real local Redpanda round trip; TLS/SASL/redelivery remain UNVERIFIED. |
| A-08 | Raw mutated field values and inherited environment persisted sensitive evidence | Medium for third-party scenarios | REDUCED, documented | Types/hashes/offsets replace raw mutation values; opt-in minimal child environment. Output/logs still intentionally unredacted; trusted-code limitation in ADR/README |
| A-09 | Timestamp offsets mislabeled UTC | Low | FIXED | Aware datetime normalization to UTC in `report_presenter.py`; focused regression |
| A-10 | Unpinned CI actions and dependency resolution | Medium supply-chain | FIXED statically; remote run UNVERIFIED | Actions pinned to verified SHAs; read-only token, persisted checkout credentials disabled, lockfile/audit/wheel steps configured. GitHub Actions not executed here |
| A-11 | Installed wheel omitted the timezone demo and depended on a source-checkout fallback | Medium packaging | FIXED | `pyproject.toml` packages byte-identical demo assets. Final wheel demo ran from an isolated directory without the fallback and produced both reports. |
| A-12 | Original source could change during an experiment without invalidating its snapshot-based result | Low integrity | FIXED | Original, snapshot and corrupted hashes are checked in `scenario_runner.py`; `test_original_source_modification_invalidates_experiment` passes. |

## Required 20-concept report

| # | Concept | Status | Evidence | Notes/Risks |
|---|---|---|---|---|
| 1 | DNS | UNVERIFIED for TTL/re-resolution | `localhost` used for local Kafka; hostname-based; no DNS failure/TTL tested | Only ordinary local hostname resolution tested |
| 2 | Load balancing | N/A | No HTTP service, instances, sessions, or health endpoint | Local CLI only |
| 3 | CDNs | N/A | `report.py` embeds CSS/JS from packaged `templates/`; no hosted assets | No HTTP cache headers |
| 4 | Caching | N/A | Fresh unique artifacts per run via unique run dirs; no cache client | No invalidation problem |
| 5 | Rate limiting | N/A for HTTP 429; local bounds PASS | `models.py` byte/record/poll/timeout limits; `io.py`, `artifact_io.py`, `kafka_adapter.py` enforce bounds | No 429/Retry-After contract meaningful for local CLI |
| 6 | Horizontal scaling | N/A for service scaling; local coordination PASS | `artifact_io.py::output_lease`; unique per-run dirs; cross-process regression in `test_publication.py` | No distributed scaling |
| 7 | SQL vs NoSQL | N/A | Ordered JSONL/JSON; no application database; example DuckDB is pipeline-only not app storage | Rationale in design-brief.md |
| 8 | Indexing | N/A | No app query path; example DuckDB EXPLAIN: ORDER_BY→HASH_GROUP_BY→PROJECTION→COLUMN_DATA_SCAN, two estimated rows | Tiny demo; no invented indexes |
| 9 | ACID transactions | N/A for DB ACID; local crash recovery PASS | `report_publication.py` journal+hash+pair swap; `artifact_io.py::output_lease`; `test_publication.py` crash regressions | Not an ACID filesystem transaction; not power-loss-proof |
| 10 | Replication | DEFERRED | No DR/backup implementation; operator owns filesystem artifacts | Revisit if artifact retention becomes a service commitment |
| 11 | Sharding | DEFERRED | 1 GiB/1M-record local bounds in design-brief; no distributed store | Revisit for distributed/retained workloads |
| 12 | Consistent hashing | N/A | No distributed keys, shards, cache nodes, or owned partitions | Kafka partitioning is the broker's responsibility |
| 13 | CAP theorem | N/A | No application-owned distributed state | Optional broker partition behavior requires real Kafka failure test |
| 14 | Eventual consistency | N/A | No replicas, async derived state, or stale-read API | None invented |
| 15 | Consensus | N/A | No leader election, distributed lock, or custom consensus | No multi-instance scheduler |
| 16 | Message queues | PASS for bounded local snapshot; advanced semantics DEFERRED | `kafka_adapter.py` bounded poll/message/deadline/tombstone/EOF; `test_kafka.py` fake-consumer coverage; local Redpanda round trip | TLS/SASL/redelivery/DLQ/DNS-TTL UNVERIFIED |
| 17 | Idempotency | PASS | Unique run dirs; deterministic seeded corruption; `test_scenario_runner.py` repeated-run tests | Applies to local artifact creation; no payments/webhooks |
| 18 | Microservices | N/A | Modular CLI with AST-enforced boundaries; documented in design-brief.md | No distributed monolith |
| 19 | Circuit breakers | DEFERRED | Pipeline timeout and bounded snapshot fail explicitly; no speculative breaker | Revisit for long-running/repeated external integrations |
| 20 | Observability | PASS | Exit codes 0/1/2; structured JSON report; assertion results; durations; bounded log tails; hashes; `test_cli.py`/`test_scenario_runner.py` | Sensitive logs/output need operator handling; no trace IDs or SLO alerts |

No applicable item is intentionally marked FAIL. UNVERIFIED and DEFERRED entries above are
not counted as implemented or production-proven.

## Open follow-ups, ordered

1. Run the configured Python 3.11/3.12 Linux CI matrix, wheel smoke, and advisory audit in
   GitHub Actions. The private remote repository currently has no Actions runs; no push was made.
2. If Kafka is used beyond a local snapshot, test TLS/SASL, DNS TTL/re-resolution, oversized
   messages, poison data, redelivery, and consumer-close timing. Only local plaintext snapshot
   and fake-consumer behavior are covered here.
3. Run pip-audit with the current `requirements-ci.txt` lockfile; the prior successful audit
   used an unchanged lockfile; repeat attempts stalled and are not counted as new successful audits.
4. For untrusted pipeline authors or larger/multi-user operation, implement an OS/container
   sandbox with explicit resource quotas rather than extending this CLI's trust assumptions.
   Report recovery remains best-effort, not crash-safe ACID.
