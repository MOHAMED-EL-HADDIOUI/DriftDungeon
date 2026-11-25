# ADR-001: Isolate local experiment artifacts and execute trusted scenarios

## Status

Accepted

## Date

2026-11-24

## Context

DriftDungeon is a local CLI, not an HTTP service. A scenario deliberately specifies an
executable local pipeline. That command can access the same user permissions as its parent;
Python configuration validation is not a sandbox. Reused artifact paths previously made
stale pipeline output look like a successful result. Experiments also need a stable source
while their external pipeline runs.

Reports may contain pipeline commands, local paths, arbitrary JSON output, and captured
stdout/stderr. Kafka configuration supports credentials, but the HTML report must not
receive them.

## Decision

- Write each experiment under `runs/<unique-run-id>/`; publish `report.html` and
  `report.json` at the requested output root only after both have rendered and validated.
  Require at least one effective record value, position, or multiplicity change before a
  resilience result is classified `survived` or `vulnerable`. Zero effective changes remain
  the existing `error`/exit-2 classification, with selected, applied, skipped, noop, and
  failed accounting retained in the manifest and report.
- Copy source bytes to a per-run clean snapshot, hash it, and check the snapshot and
  corrupted-file hashes after pipeline execution. Hash the exact bounded JSON bytes parsed
  for assertions, then rehash those bytes before scenario completion and report publication.
  Missing, unreadable, or changed evaluated output invalidates successful evidence; an
  expected nonzero pipeline failure without parsed JSON remains a pipeline failure.
- Reject input/output/manifest/report filesystem aliases before destructive writes.
- Use temporary sibling files and `os.replace` for single-file atomic replacement. A
  nonblocking OS-backed lease coordinates cooperating DriftDungeon processes for one output
  root. Publication stages both report files and records their hashes, old/new generations,
  and swap progress under `.report-journal/<generation>/`, with durable `PREPARED`,
  `COMMITTED`, or `ROLLED_BACK` states. Recovery commits only a complete hash-matching new
  pair or restores the old pair. JSON is replaced before HTML; an intermediate mixed pair
  is never silently accepted. Completed and failed recovery preserve journal copies of
  both generations; unrecognized or corrupt evidence blocks recovery rather than being
  deleted. POSIX directories are fsynced; Windows directory fsync is best-effort.
  This is not an ACID filesystem transaction and cannot control non-cooperating writers.
- Execute pipelines in an isolated POSIX process group with bounded TERM/grace/KILL cleanup,
  filtering Linux zombies when verifying termination. On Windows, assign a suspended root
  to a kill-on-close job before resuming it, and verify tracked job members after cleanup,
  including when the root exits first. Cleanup failures supplement rather than replace the
  original timeout diagnostic. Deliberately escaped POSIX process groups and kernel or
  permissions failures remain outside this containment guarantee.
- Keep `shell: false` as the default. `inherit_environment: false` supplies only PATH and
  SYSTEMROOT (where present), plus the deterministic `PYTHONHASHSEED`; this is an optional
  reduction in accidental secret inheritance, not a security sandbox.
- Keep raw mutated field values out of mutation-event details. Preserve field pointers,
  types, and hashes for null injection, types for schema changes, and offsets for timezone
  changes. Pipeline JSON and logs are still unredacted by design.
- Use a bounded optional Kafka snapshot, not a streaming delivery framework. Normal partition
  EOF notifications are skipped, while broker errors remain fatal. DNS TTL behavior, TLS/SASL
  handshakes, and continuous/redelivery semantics require separately configured verification.
- Offer `clean <run-id>` for dry-run preview, `--yes` for explicit deletion, and `--all-runs`
  for complete retained-evidence selection. Stable reports and source input are preserved.
  Linked run roots/directories are rejected; deletion is not a backup-erasure guarantee.
- Support the optional `{python}` placeholder, resolved to the running interpreter, alongside
  the required `{input}` and `{output}`. The packaged demo uses it for Python 3.11/3.12 on
  Windows and Linux.

## Alternatives considered

- **Operating-system sandbox for pipelines:** valuable but platform- and policy-specific;
  not silently substituted for this MVP's trusted-scenario contract.
- **Database-backed run history or distributed artifact locking:** unnecessary for a local
  CLI. An OS file lease provides local process coordination without introducing a service.
- **Streaming all fault transformations:** rejected for this small bounded design because
  deterministic composition and late-arrival sorting need retained record state. Byte,
  record, JSON, log, and poll budgets limit the retained workload.
- **Claiming reports are safe to share because HTML is escaped:** rejected. Autoescaping
  addresses HTML/script injection, not confidentiality.

## Consequences

Experiments retain per-run inputs and evidence until the operator explicitly deletes them
through `clean` or normal filesystem controls. Reports can contain sensitive output even after
run evidence is removed. Parallel DriftDungeon runs have isolated work directories and the
lease rejects overlapping publishers to the same root; other software is not coordinated.
Journal recovery constrains interrupted publication to a verified new or restored old pair,
but a power loss, filesystem corruption, unsupported Windows directory-fsync behavior, or
persistent I/O failure can still leave evidence that needs manual inspection. A fresh unique
run directory and separate `corrupt` command remain evidence-preserving alternatives. The
cleanup protocol covers the launched POSIX group or Windows job, not every possible descendant
that escapes containment, and cleanup failure is surfaced rather than reported as success.
