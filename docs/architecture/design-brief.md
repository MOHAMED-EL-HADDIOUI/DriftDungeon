# Design brief — compliance audit

## Scope and assumptions

DriftDungeon is a local, single-user Python CLI. It executes explicitly configured local
pipeline commands, mutates JSON-object records deterministically, and writes JSONL, JSON,
and self-contained HTML artifacts. There is no HTTP server, multi-tenant control plane,
relational database, browser-to-backend transport, deployment manifest, or scheduled job.

Working design assumptions, not measured capacity claims:

- One local operator; cooperating DriftDungeon processes publishing to one output directory
  are serialized by an OS-backed file lease. Non-cooperating writers are outside that contract.
- Experiments are normally no larger than 1 GB or 1 million JSONL records; duplication can
  multiply memory use. Large-input streaming is not promised by this MVP.
- Local artifact availability is the operator's filesystem's responsibility. No QPS,
  multi-instance availability, read/write ratio, or uptime target exists.
- A scenario and its pipeline command are trusted executable configuration, not a safe way to
  run untrusted code. Kafka credentials may be supplied through the programmatic options
  model or environment variables by the caller, never through the HTML report.

## Five-layer mapping that fits the actual application

| Intended layer | DriftDungeon boundary | Dependency direction |
| --- | --- | --- |
| Presentation / external interface | `templates/`, `report_presenter.py`; `cli.py` and `__main__.py` | May depend on typed models and application use cases, never on storage internals or fault implementations. |
| Business services | `scenario_runner.py`, `corrupt.py`, `assertions.py`, `faults/`, `pointers.py` | Own deterministic transformations, assertions, classifications, and experiment workflow. No Typer or Jinja dependency. |
| Data access | `io.py`, `config.py`, report artifact reads/writes | Own JSON/YAML/JSONL encoding, file writes, hashes, and validated manifest reads. No injector or Typer dependency. |
| Storage | Local filesystem; optional external Kafka topic snapshot | No database or ORM. DuckDB exists only inside the explicitly launched example pipeline, not as application storage. |
| External adapter | `kafka_adapter.py` | Returns typed records. Network dependency is lazy and optional; no business classification or UI code. |

The flat package remains in place for compatibility. Architecture tests inspect actual AST
imports and public-service call boundaries rather than inferring compliance from directories.

## Twenty-concept design disposition before remediation

| # | Concept | Disposition | Reason / planned evidence |
| --- | --- | --- | --- |
| 1 | DNS | APPLIES to Kafka; N/A elsewhere | Bootstrap names are caller configuration. Kafka client owns connection/DNS lifecycle. Static source check; no live DNS claim. |
| 2 | Load balancing | N/A | No server, instances, sessions, health endpoint, or load balancer. |
| 3 | CDNs | N/A | Self-contained local HTML is not web-hosted and has no CDN/API responses. |
| 4 | Caching | N/A for current MVP | Small local deterministic computation has no application cache. No unverified cache behavior to add. |
| 5 | Rate limiting | N/A for CLI; adapter bounds APPLY | No public endpoints. Kafka snapshot count/polls and pipeline timeout provide local work bounds. |
| 6 | Horizontal scaling | N/A for service scaling; local lease APPLIES | Unique runs and a filesystem lease coordinate local CLI publishers, not distributed instances. Parallel writes by other programs are outside the contract. |
| 7 | SQL vs NoSQL | APPLIES as file-storage rationale | JSONL preserves record order and auditability; JSON manifests/reports are portable. Example-only DuckDB query is not a production datastore. |
| 8 | Indexing | N/A for application; EXPLAIN applies to demo | No application query planner or hot database paths. Run `EXPLAIN` for the small demo aggregation; no invented indexes. |
| 9 | Migrations | APPLIES for artifact compatibility | Typed schema version and tolerant report loading require tests; filesystem artifacts need no migrations. |
| 10 | Connection pooling | N/A | Short-lived bounded Kafka consumer; no HTTP client or database pool. |
| 11 | Timeouts & retries | APPLIES | Pipeline and Kafka timeouts already exist; inspect failure paths and retry safety. |
| 12 | Circuit breakers | DEFERRED | One bounded local run does not need a breaker. Revisit for long-running/repeated broker ingestion; risk is repeated dependency failure in a future service. |
| 13 | Async & queues | N/A / adapter APPLIES | Synchronous CLI; optional Kafka is an input snapshot, not application-owned queue delivery. |
| 14 | Idempotency | APPLIES | Repeated corruption should be byte-identical; writes should not expose partial artifacts. Check and remediate with regression tests. |
| 15 | Transactions | APPLIES to local artifacts | No DB transaction. Validate artifact replacement, best-effort report-pair rollback, and explicit rollback errors; do not pretend multi-file ACID guarantees exist. |
| 16 | Backup & DR | N/A for service DR; artifact integrity APPLIES | User owns filesystem backups. Source immutability and hashes must be tested; no restore/RPO/RTO claim. |
| 17 | Encryption | APPLIES to optional Kafka | SASL_SSL supports CA configuration. No at-rest encryption service or key management exists; local artifacts may contain sensitive pipeline data and are not encrypted by the tool. |
| 18 | AuthN/AuthZ | N/A for local CLI; Kafka auth APPLIES | No user accounts, routes, tenants, or RBAC. Validate SASL options without exposing credentials. OS filesystem/pipeline trust remains explicit. |
| 19 | Secrets handling | APPLIES | Audit source and reports for credential leakage; no live credential test. Local environment is inherited by the explicitly configured pipeline. |
| 20 | Observability | APPLIES locally | Machine-readable results, exit codes, durations, stdout/stderr and hashes exist. Distributed traces, SLO alerts, health endpoints, and production metrics are N/A. |

## Acceptance boundary

1. All entry points and critical paths have inspected evidence and coverage classification.
2. Confirmed correctness/security defects have a failing regression test before a narrow fix.
3. A stdlib AST guardrail enforces the documented dependency direction and scans browser JS
   for privileged imports, unsafe dynamic HTML, and network APIs.
4. No speculative HTTP service, ORM, cache, deployment stack, or retry framework is added.
5. `ruff check .`, `ruff format --check .`, non-broker pytest, demo, and wheel build run.
   Windows and WSL Python 3.11/3.12 are exercised where available; live Redpanda is opt-in.
   DNS TTL behavior, production restore, TLS/SASL, and remote GitHub Actions remain explicitly
   UNVERIFIED or N/A with their required environment stated.
