# Remaining compliance completion plan

## Outcome

All locally actionable items below are implemented and verified on the available Windows and
WSL Linux environments. Final full-suite result: **83 passed, 1 deselected** on Windows 3.12,
Linux 3.11 and Linux 3.12. The fresh locked Windows wheel environment reports **80 passed,
3 skipped, 1 deselected** because symlink creation requires an unavailable Windows privilege;
those checks run on Linux. The rebuilt wheel/sdist and installed demos were verified, and a
local Redpanda bounded snapshot passed. The dedicated test broker was removed.

Remaining external guarantees are explicitly UNVERIFIED in the compliance documents: hosted
GitHub Actions for this uncommitted tree, current advisory resolution (the earlier isolated
audit passed but retries did not produce a usable report), TLS/SASL, DNS TTL/re-resolution,
production backup/restore, and sandboxing. No commit or push was made.

## Boundary

Finish locally actionable correctness, confidentiality, retention, and reproducibility work
without inventing a service, weakening tests, changing the five fault types, or altering the
survived/vulnerable/error exit codes. Trusted pipeline execution is not a sandbox. A local
filesystem cannot promise ACID transactions, backups, or distributed consistency.

## Tasks and acceptance evidence

1. **Publication safety**
   - Acquire an exclusive per-output-root lease for each run and report publication.
   - Replace report files through a reversible publication step; failure restores the prior
     pair and reports an error. Concurrent attempts fail rather than overwrite each other.
   - Verify failure injection, busy lease, and normal replacement on Windows and Linux.

2. **Evidence lifecycle**
   - Add an explicit `clean` command for the caller-selected run ID or `--all-runs` evidence.
   - Preserve stable reports unless explicitly requested; never recursively delete arbitrary
     paths, follow run-directory symlinks, or delete source input.
   - Test preview, confirmation, single/all selection, missing IDs, symlink rejection, and
     source/outside-file preservation.

3. **External runtime verification**
   - Use installed WSL Ubuntu Python 3.11 and 3.12 to run locked installs and offline suites.
   - Execute Linux subprocess-tree timeout tests and a two-process publication test.
   - Use an isolated local Redpanda/Kafka broker only if available without production access
     or destructive external changes. Otherwise retain precise UNVERIFIED adapter limitations.

4. **Final proof**
   - Rebuild and inspect the final wheel/sdist, smoke installed demo outside the checkout,
     audit the resolved dependencies, run Ruff and tests on available interpreters.
   - Reconcile ADR, architecture matrix, 20-concept statuses, README, and implementation
     summary to actual final results. No remote repository, commit, push, or secret access.

## Non-goals

No HTTP endpoints, application database, user authentication, distributed queue framework,
cache, load balancer, or UI redesign. No claim that untrusted commands are safely sandboxed,
that artifacts are encrypted, or that report publication is a filesystem transaction.
