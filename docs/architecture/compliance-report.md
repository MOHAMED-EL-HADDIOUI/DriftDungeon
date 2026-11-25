# Architecture and system-design compliance evidence

## Review boundary and verdict

This review covers the working tree, not a production deployment. The two supplied protocol
documents were applied to the actual architecture: a synchronous local Python CLI with
self-contained report HTML, filesystem artifacts, and an optional bounded Kafka adapter.
There is no browser-to-backend transport, HTTP API, ORM, application database, or service
deployment. Creating those layers solely to satisfy a folder-shaped checklist would be
incorrect.

Windows Python 3.12.10 and WSL Linux Python 3.11.15/3.12.3 offline verification: **83
passed, 1 deselected on each interpreter**. Ruff lint and format checks pass. The final wheel
and sdist build, installed-wheel demo, and bounded local Redpanda round trip pass. An isolated
local dependency audit previously returned **No known vulnerabilities found** for the unchanged
lockfile. Remote GitHub Actions, TLS/SASL, DNS TTL/re-resolution, and production operations
remain **UNVERIFIED**. The result is evidence-complete for the implemented local MVP, not
production-service certification.

## Detailed architecture evidence

The full entry-point matrix, five-layer diagram, findings and the protocol's 20-concept
table live in this document and [architecture-audit.md](architecture-audit.md). The
required per-rule status matrix is [architecture-compliance-matrix.md](architecture-compliance-matrix.md).

## Final completion verification

- Windows Python 3.12.10, Linux 3.11.15 and Linux 3.12.3: **83 passed, 1 deselected** each.
- Ruff check/format: passed; 94 files formatted. Final wheel/sdist: built successfully.
- Fresh locked Linux 3.11 wheel install: `pip check` clean; **83 passed, 1 deselected**.
- Fresh locked Windows wheel install: `pip check` clean; **80 passed, 3 skipped, 1 deselected**.
  Only symlink-creation tests skip because Windows denies that privilege; all run on Linux.
- Installed-wheel demos: vulnerable/exit 1 with both reports on Windows and Linux.
- Live local Redpanda v25.3.9: real produce/bounded-consume round trip passed on 3.11/3.12;
  hostname-based `localhost` connection also passed. No TLS/SASL/redelivery/TTL guarantee.
- Existing private GitHub repository has no Actions runs; no commit, push, or remote change.
- The earlier explicit isolated `pip-audit` result was **No known vulnerabilities found** after
  upgrading bundled pip. Repeat lockfile invocations stalled or returned no report text and
  are not counted as new successful audits. Full commands/results: [architecture-audit.md](architecture-audit.md).

## Earlier verification ledger

- `python -m pytest -m "not integration"`: **69 passed, 1 deselected**, Python 3.12.10.
- `python -m ruff check .`: passed. `python -m ruff format --check .`: passed; 90 files formatted.
- `python -m build`: final wheel and sdist built successfully with SPDX license metadata.
- Source-tree demo: `vulnerable`, exit 1 as designed; JSON and HTML artifacts generated.
- Fresh wheel installed into `.venv-wheel` with `uv pip install`; `pip check`: no broken
  requirements. Windows application control blocked the generated console `.exe`; this is
  explicitly not counted as a successful launch. Use the Python module smoke result below.
- `uv run --isolated --no-project --with pip-audit pip-audit --path .venv-wheel/Lib/site-packages`:
  after upgrading bundled pip 25.0.1 to 26.3, **No known vulnerabilities found**. The initial
  12 advisories applied to pip itself, not a DriftDungeon runtime dependency.
- `uv pip compile pyproject.toml --extra dev --extra kafka --generate-hashes --universal`:
  resolved 51 packages into `requirements-ci.txt`.
- `uv pip install --python .venv-ci312/Scripts/python.exe --require-hashes -r requirements-ci.txt`:
  all 51 locked packages installed successfully in a fresh Python 3.12.10 venv.
- The final wheel installed into that environment; `pip check` reported no broken requirements.
  Its Python-module demo ran from an isolated workspace directory with no source fallback,
  returned the intentional vulnerable exit 1, and created both reports. The same locked
  environment passed **69 tests, 1 deselected**.

| Entry point / read or write flow | Actual calls and validation | Persistence / external side effect | Errors / coverage |
|---|---|---|---|
| `driftdungeon run` | `cli.py::_run_or_error` → `config.load_scenario` → strict `Scenario` → `scenario_runner.run_scenario` → `corrupt_file` / `run_pipeline` → `write_reports` | Unique `runs/<id>/` snapshot, corrupted JSONL, manifest, pipeline JSON; root JSON then HTML publication | Domain failures → exit 2; survived → 0; vulnerable → 1. `test_cli.py`, `test_scenario_runner.py` |
| `driftdungeon corrupt` | `cli.py::corrupt_command` → strict scenario → `corrupt_file` → `io.read_jsonl` → `faults.apply_faults` → `write_jsonl` / atomic manifest | Requested JSONL and mutation manifest | Aliasing, malformed records, and failed serialization raise domain errors. `test_corrupt.py`, `test_config.py`, `test_faults.py` |
| `driftdungeon validate` | `load_scenario` only; no pipeline or persistence write | None | Exit 0 or 2; no raw traceback for expected configuration errors. `test_cli.py`, `test_config.py` |
| `driftdungeon clean` | Typer → `clean_runs` → validated run ID or explicit `--all-runs` → `output_lease` | Dry-run by default; `--yes` deletes selected run evidence only; reports/source preserved | Exit 0/2; link rejection and preview/deletion regressions in `test_artifact_lifecycle.py`, `test_cli.py` |
| `driftdungeon demo`, `python -m driftdungeon` | Both delegate to the Typer CLI and demo scenario; same pipeline and assertions run on clean/corrupted snapshots | Same as `run` | Demo classification and artifacts verified from source and final installed wheel without source fallback |
| Offline HTML/JSON presentation | `write_reports` → strict manifest → identity binding → Jinja autoescape → bundled static CSS/JS | Validated staged files before stable report replacement | No network API. `test_architecture.py` forbids JS network/dynamic-HTML sinks; report escaping tests |
| Programmatic `read_topic` | Validated `KafkaOptions` → `_consumer` → bounded poll/decode/yield; partition EOF skipped → `finally: close` | Optional external read; no offsets committed | Fake-consumer coverage for empty polls, tombstones, parse errors, limits, EOF and real errors; local Redpanda round trip passed |
| Trusted pipeline process | `runner.run_pipeline` → argv/`shell` opt-in → new process group → output JSON bound → `evaluate_assertions` | Explicit external local code; separate bounded log tails | Timeout/descendant, stale output, invalid cwd, JSON failure and assertion regressions in `test_scenario_runner.py` |

There is no authentication flow, scheduled job, webhook, database query, or service CRUD
endpoint to trace. N/A is a fact about this project, not a missing test.

## Five-layer assessment

| Layer | Actual responsibility | Status | Evidence and boundary |
|---|---|---|---|
| Presentation | Jinja HTML, bundled CSS/JS, presentation filters; Typer CLI is the external command interface | PASS (local adaptation) | `report.py`, `report_presenter.py`, `templates/`; no browser imports of backend modules. Static AST guardrails reject network and unsafe DOM sinks. Classification is calculated in `scenario_runner.py`, not JS. |
| API / external interface | CLI parsing, strict scenario validation, exit mapping | PASS (local adaptation); HTTP N/A | `cli.py` delegates to services; `config.py` validates untrusted YAML. No HTTP route/auth contract exists. Trusted local scenarios intentionally execute code and are not sandboxed. |
| Business services | Corruption composition, seeded RNG, JSON Pointer assertions, baseline/fault classification, process orchestration | PASS | `scenario_runner.py`, `corrupt.py`, `faults/`, `assertions.py`, `runner.py`; independent of Typer/Jinja. `tests/test_architecture.py` enforces this dependency direction. |
| Data access | UTF-8 JSONL/JSON/YAML encoding, file identity, atomic writes, hashes, manifest binding | PASS | `artifact_io.py`, `io.py`, `config.py`, `corrupt.py`, `report.py`; bounded reads, no raw SQL/ORM. Filesystem errors are translated at documented boundaries. |
| Storage | Local filesystem; optional Kafka snapshot adapter | PASS for declared scope; local broker PASS | No application database, schema migration, SQL connection, or distributed state. Per-run isolation, hashes, leases and cleanup are tested. Backup/restore and external client/network policy remain operator responsibilities. |

### Trust-boundary assessment

- YAML/JSONL/Kafka JSON are untrusted data: strict models, JSON-object records, pointer
  validation, byte/count/time bounds, and Jinja autoescaping apply.
- A scenario-selected pipeline is trusted **executable configuration**. `shell: false` and
  argv rendering are defaults; `shell: true` remains an explicit trusted-code feature.
- `inherit_environment: false` reduces accidental secret inheritance but does not restrict
  filesystem/network access or make an untrusted command safe.
- Mutation details avoid raw mutated field values, but pipeline output, logs, commands and
  paths can still contain sensitive data. Artifacts are local, unencrypted and operator-owned.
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
| A-02 | Direct-child timeout left descendants / pipe waits | Medium | FIXED on tested platforms | Process groups, tree termination, separate file-backed streams. Timeout/invalid-cwd regressions pass on Windows and WSL Linux 3.11/3.12. |
| A-03 | Input/output could alias source via hard links | Medium | FIXED | `same_file` preflight for corruption and reports. `test_hard_link_output_cannot_modify_source` and source-artifact test |
| A-04 | Failed JSONL serialization truncated previous output | Medium | FIXED | Sibling temporary file, flush/fsync, `os.replace`. `test_failed_write_preserves_previous_output` |
| A-05 | Ignored optional-null option and stale provenance after duplication/sorting | Medium | FIXED | Optional field selection, no phantom events, stable internal record IDs and final index reconciliation. `test_optional_null_injection_skips_missing_fields`, `test_late_arrival_tracks_selected_duplicate_and_refreshes_indexes` |
| A-06 | Unbounded process logs and JSON reads | Medium | FIXED | File-backed separate stdout/stderr with retained tails; bounded pipeline JSON, JSONL and manifest reads. Existing pipeline/report regressions pass |
| A-07 | Empty Kafka poll and tombstone mishandling; incomplete snapshot bounds | Medium when enabled | FIXED for tested snapshot behavior | Poll budget, tombstone policy, count/message/deadline/client queue limits, cleanup. Fake-consumer tests plus real local Redpanda round trip; TLS/SASL/redelivery remain UNVERIFIED. |
| A-08 | Raw mutated field values and inherited environment persisted sensitive evidence | Medium for third-party scenarios | REDUCED, documented | Types/hashes/offsets replace raw mutation values; opt-in minimal child environment. Output/logs still intentionally unredacted; trusted-code limitation in ADR/README |
| A-09 | Timestamp offsets mislabeled UTC | Low | FIXED | Aware datetime normalization to UTC in `report_presenter.py`; focused regression |
| A-10 | Unpinned CI actions and dependency resolution | Medium supply-chain | FIXED statically; remote run UNVERIFIED | Actions pinned to verified SHAs; read-only token, persisted checkout credentials disabled, lockfile/audit/wheel steps configured. GitHub Actions not executed here |

| A-11 | Installed wheel omitted the timezone demo and depended on a source-checkout fallback | Medium packaging | FIXED | `pyproject.toml:49-57` packages byte-identical demo assets. Final wheel demo ran from an isolated directory without the fallback and produced both reports. |
| A-12 | Original source could change during an experiment without invalidating its snapshot-based result | Low integrity | FIXED | Original, snapshot and corrupted hashes are checked in `scenario_runner.py:34-36,91-103`; `test_original_source_modification_invalidates_experiment` passes. |

## Required 20-concept report

| # | Concept | Status | Evidence | Notes/Risks |
|---|---|---|---|---|
| 1 | DNS | UNVERIFIED for TTL/re-resolution | `localhost` was resolved and used for a real local Redpanda connection on Linux. | Only ordinary local hostname resolution was tested. No DNS failure/TTL/re-resolution or external broker claim. |
| 2 | Load balancing | N/A | No HTTP service, instances, sessions, or health endpoint. | Local CLI only. |
| 3 | CDNs | N/A | `write_reports` embeds packaged CSS/JS. | No hosted assets or HTTP cache headers. |
| 4 | Caching | N/A | No cache client or shared cache in the inspected source. | Fresh unique artifacts avoid a cache invalidation problem. |
| 5 | Rate limiting | N/A | No public endpoint exists; local timeout/byte/record/poll limits are implemented in `models.py`, `io.py`, and `kafka_adapter.py`. | No 429 contract is meaningful for a local CLI. Large retained fault state is still memory-bound. |
| 6 | Horizontal scaling | N/A for service scaling; local coordination PASS | Unique per-run directories; OS-backed lease in `artifact_io.py::output_lease`; cross-process regression. | Cooperating local publishers serialize. No distributed scaling or protection from other software. |
| 7 | SQL vs NoSQL | N/A | `design-brief.md` documents ordered JSONL records and portable JSON evidence; no application database exists. | DuckDB belongs only to the example pipeline, not app storage. |
| 8 | Indexing | N/A | No application query/index path; local DuckDB demo `EXPLAIN`: `ORDER_BY → HASH_GROUP_BY → PROJECTION → COLUMN_DATA_SCAN`, two estimated rows. | Tiny demo; no invented production indexes or performance claim. |
| 9 | ACID transactions | N/A for database ACID; local crash recovery exercised | Output lease, hash-journaled old/new pair copies, JSON-before-HTML replacement, deterministic recovery and real crash-boundary regressions. | No DB exists. Not an ACID filesystem transaction or a guarantee against all power-loss scenarios; recovery failures and retained evidence are surfaced. |
| 10 | Replication | DEFERRED | No application replication or backup implementation; local artifacts are operator-owned. | Restore drill and RPO/RTO are required if artifact retention becomes a service commitment. |
| 11 | Sharding | DEFERRED | 1 GiB / 1M-record local assumptions in `design-brief.md`; no distributed store. | Revisit for distributed/retained workloads, not speculative local scaling. |
| 12 | Consistent hashing | N/A | No distributed keys, shards, cache nodes, or owned partitions. | Kafka partitioning is the broker's responsibility. |
| 13 | CAP theorem | N/A | No application-owned distributed state. | Optional broker partition behavior requires a real Kafka/Redpanda failure test before making claims. |
| 14 | Eventual consistency | N/A | No replicas, asynchronous derived state, or stale-read API. | None invented. |
| 15 | Consensus | N/A | No leader election, distributed lock, or custom consensus. | No multi-instance scheduler. |
| 16 | Message queues | PASS for bounded local snapshot; advanced semantics DEFERRED | `read_topic` bounded poll/message/deadline, tombstones, partition EOF, no auto-commit; fake tests and local Redpanda round trip. | TLS/SASL/redelivery/DLQ/DNS-TTL behavior UNVERIFIED. Retry/backoff/DLQ/idempotent commits apply before continuous or side-effecting consumption. |
| 17 | Idempotency | PASS | Repeated-run and deterministic-corruption tests; unique run directories; no pipeline retry. | Applies to local artifact creation; payments/webhooks do not exist. A fresh Kafka snapshot may reread records; natural dedupe keys are needed before side-effecting consumption. |
| 18 | Microservices | N/A | Modular CLI boundaries in `design-brief.md`; AST guardrails. | No distributed monolith or service ownership claims. |
| 19 | Circuit breakers | DEFERRED | Pipeline timeout and bounded snapshot fail explicitly; no speculative breaker. | Revisit for long-running/repeated external integrations; broker-close duration remains client-controlled. |
| 20 | Observability | PASS | Local diagnostics: exit codes, structured report, assertion results, duration, separate bounded log tails, hashes; CLI/scenario tests. | Sensitive logs/output need operator handling. Trace IDs, SLOs, metrics service, and health endpoints are not applicable to this CLI. |

## Open follow-ups, ordered

1. Run the configured Python 3.11/3.12 Linux CI matrix, wheel smoke and advisory audit in
   GitHub Actions. The private remote repository currently has no Actions runs; no push was made.
2. If Kafka is used beyond a local snapshot, test TLS/SASL, DNS TTL/re-resolution, oversized
   messages, poison data, redelivery and consumer-close timing. Only local plaintext snapshot
   and fake-consumer behavior are covered here.
3. Choose a retention schedule appropriate for real/sensitive datasets and use the implemented
   `clean` preview/confirmation command. Review every stable report before sharing; cleanup
   does not erase stable reports, external backups, or sensitive logs embedded elsewhere.
4. For untrusted pipeline authors or larger/multi-user operation, use an OS/container sandbox,
   explicit resource quotas and a real deployment model rather than extending this CLI's trust
   assumptions. Report recovery remains best-effort, not crash-safe ACID.

No applicable item is intentionally marked FAIL. UNVERIFIED and DEFERRED entries above are
not counted as implemented or production-proven.
