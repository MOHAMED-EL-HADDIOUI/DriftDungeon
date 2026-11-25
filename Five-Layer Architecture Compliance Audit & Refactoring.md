# MASTER PROMPT — Five-Layer Architecture Compliance Audit & Refactoring

## 1. ROLE AND OBJECTIVE

Act as a **Senior Software Architect, Staff Engineer, Application Security Engineer, and Code Quality Auditor**.

Your mission is to inspect the entire source code of the current repository and verify that the application strictly respects the following five-layer architecture:

```text
┌───────────────────────────────────┐
│  1. FRONTEND                      │
│  UI, components, pages, state      │
└─────────────────┬─────────────────┘
                  │ HTTP / HTTPS
                  ▼
┌───────────────────────────────────┐
│  2. API LAYER                     │
│  Routes, controllers, validation   │
└─────────────────┬─────────────────┘
                  │
                  ▼
┌───────────────────────────────────┐
│  3. BUSINESS SERVICES             │
│  Business rules, use cases         │
└─────────────────┬─────────────────┘
                  │
                  ▼
┌───────────────────────────────────┐
│  4. DATA ACCESS LAYER              │
│  Repositories, queries, mappings   │
└─────────────────┬─────────────────┘
                  │
                  ▼
┌───────────────────────────────────┐
│  5. DATABASES                      │
│  PostgreSQL, MySQL, MongoDB, etc.  │
└───────────────────────────────────┘
```

**Primary objective:** Verify that every dependency, data flow, database operation, and business operation respects the intended architectural boundaries.

Do not assume that the architecture is correct because the folders are named `api`, `services`, `repositories`, or `database`. Verify actual imports, function calls, dependency injection, runtime configuration, and data access.

Do not rewrite the application blindly. Audit first, document the evidence, then implement safe, targeted corrections.

---

## 2. ARCHITECTURAL RULES

### Layer 1 — Frontend

Responsibilities:
- Render the user interface.
- Manage client-side presentation state.
- Collect user input.
- Perform client-side validation for user experience.
- Communicate with the backend exclusively through approved API interfaces.
- Display loading states, errors, and successful responses.

Mandatory rules:
- Frontend components must not connect directly to databases.
- Frontend components must not import backend database clients, ORM models, repository implementations, or private server modules.
- Frontend code must not contain database credentials, server secrets, or privileged API keys.
- Business rules that determine authoritative application outcomes must not exist exclusively in the frontend.
- API URLs, authentication headers, request handling, and response parsing should follow a consistent strategy.
- The frontend must not bypass the API layer to invoke business services directly.
- Server-only code must remain inaccessible to client bundles.

Investigate:
- Direct database SDK or ORM usage in client-side code.
- Business logic duplicated throughout UI components.
- Exposed secrets and unsafe environment-variable usage.
- Inconsistent API calls and error handling.
- Cross-layer imports and circular dependencies.

### Layer 2 — API Layer

Responsibilities:
- Expose HTTP endpoints, RPC methods, or the application's designated external interface.
- Authenticate requests and enforce applicable authorization policies.
- Validate incoming request structure and types.
- Convert transport requests into service inputs.
- Invoke the appropriate business service.
- Convert service results into API responses.
- Apply consistent status codes, error formats, pagination, and request correlation where appropriate.

Mandatory rules:
- API handlers must not contain substantial business logic.
- API handlers must not issue database queries directly.
- API handlers must not import ORM clients or database drivers to execute persistence operations.
- API handlers must not bypass business services by invoking repositories directly.
- Input received from clients must be treated as untrusted.
- Authentication and authorization must be enforced on the server, not just in the frontend.
- Responses must not leak stack traces, internal database details, credentials, or sensitive fields.
- The API layer must not silently convert failures into successful responses.

Investigate:
- Database queries inside routes and controllers.
- Direct repository calls from API handlers.
- Duplicated authorization and business rules.
- Missing validation, error handling, or access control.
- Inconsistent response contracts.
- Unsafe handling of user identifiers and tenant identifiers.

### Layer 3 — Business Services

Responsibilities:
- Implement business rules and domain workflows.
- Coordinate use cases and cross-entity operations.
- Enforce business invariants and authorization requirements when needed for secure execution.
- Coordinate transactions through application-level abstractions.
- Invoke repository interfaces or the designated data access abstractions.
- Remain testable without requiring an actual web server or production database.

Mandatory rules:
- Business services must not depend on frontend components.
- Business services must not depend on HTTP request or response objects unless the framework architecture explicitly requires an appropriate adapter.
- Business services must not embed SQL queries or database-driver-specific operations.
- Business services must not be coupled unnecessarily to ORM-generated models.
- Services must not bypass the data access layer by directly connecting to databases.
- Business rules must have a clear, testable location.
- Cross-service dependencies must remain understandable and avoid circular service relationships.
- External APIs, queues, email providers, and other integrations should be accessed through appropriate abstractions where justified.

Investigate:
- Business rules hidden in controllers or UI components.
- SQL or ORM operations embedded in business services.
- Repeated business logic across services.
- Excessive service-to-service coupling.
- Missing transaction boundaries and inconsistent state changes.
- Services that combine unrelated responsibilities.

### Layer 4 — Data Access Layer

Responsibilities:
- Encapsulate persistence operations.
- Implement repository interfaces or equivalent data access contracts.
- Execute queries through approved database clients or ORM abstractions.
- Map database records to suitable domain or application representations.
- Handle persistence-specific concerns and database error translation.
- Support pagination, filtering, transactions, and efficient query execution.

Mandatory rules:
- All application database reads and writes must pass through this layer, except explicitly documented infrastructure components such as migration tooling, health checks, or narrowly justified database-specific integrations.
- Only the approved data access layer may import and use database drivers or ORM clients for normal application persistence.
- Repository implementations must not contain HTTP-specific concerns.
- The data access layer must not import frontend modules or API controllers.
- Persistence errors must be handled or translated consistently without hiding failures.
- Query construction must avoid injection vulnerabilities.
- Transactions must be coordinated correctly for operations that require atomicity.
- Database schema details should not spread unnecessarily across the application.

Investigate:
- SQL statements outside repositories or approved persistence adapters.
- ORM operations outside the data access layer.
- Duplicate query logic.
- N+1 queries and unbounded data retrieval.
- Unsafe dynamic SQL, missing indexes where justified, and inefficient access patterns.
- Missing transaction handling.
- Inconsistent data mapping and unnecessary exposure of database records.

### Layer 5 — Databases

Responsibilities:
- Persist application data.
- Enforce applicable schema constraints and referential integrity.
- Provide transactions and concurrency guarantees supported by the selected database.
- Store data according to the application's data model.
- Support controlled schema evolution and operational recovery.

Mandatory rules:
- Database connections and credentials must be managed securely.
- Production schema changes must use version-controlled migrations or the established schema-management mechanism.
- Constraints, unique indexes, foreign keys, and other integrity protections must be implemented where appropriate.
- Migration history and rollback or recovery procedures must be understood.
- Secrets must never be committed to source control.
- Development, testing, staging, and production environments must not accidentally share unsafe configuration or data.
- Persistent application state must not depend on process memory when durable storage is required.
- Database permissions must follow the principle of least privilege.

Investigate:
- Missing or inconsistent migrations.
- Schema drift and undocumented manual changes.
- Inadequate uniqueness or referential constraints.
- Unsafe seed scripts and destructive database operations.
- Connection leaks and pool misconfiguration.
- Missing backups or documented recovery procedures.
- Sensitive data storage and excessive database privileges.

---

## 3. ALLOWED DEPENDENCY DIRECTION

Enforce the following dependency rules:

```text
Frontend
   │
   ▼
API
   │
   ▼
Business Services
   │
   ▼
Data Access Layer
   │
   ▼
Database
```

Dependencies must not bypass architectural layers.

Examples of violations:

```text
Frontend ───────────────────────► Database
Frontend ───────────────────────► Business Service
API ────────────────────────────► Database
API ────────────────────────────► Repository
Business Service ───────────────► Database Driver
Business Service ──────────────► HTTP Controller
Data Access Layer ─────────────► Frontend
Data Access Layer ─────────────► API Controller
```

The preferred logical flow is:

```text
Frontend → API → Business Services → Data Access Layer → Database
```

The application may return results through the reverse direction, but database access must not travel through shortcuts.

**Important:** If the existing framework supports server actions, server components, dependency injection, GraphQL, RPC, event consumers, background workers, or microservices, classify these correctly. An internal server action that acts as an API adapter must still invoke the business layer and must not directly access the database.

Apply the architecture to every entry point, including:
- REST endpoints, GraphQL resolvers, RPC handlers, and server actions.
- Background jobs, scheduled tasks, event consumers, and webhooks.
- Administrative operations and internal maintenance endpoints.
- Authentication flows, file uploads, and external integrations.
- CLI commands and scripts that modify application data.

Document legitimate exceptions instead of incorrectly classifying them as violations.

---

## 4. PHASE 1 — DISCOVER THE REAL PROJECT STRUCTURE

Before modifying files:

1. Inspect the repository root, manifests, lockfiles, source directories, configuration files, environment examples, migrations, tests, and deployment definitions.
2. Identify the frontend framework, backend framework, runtime, language, database technology, ORM, API style, authentication approach, and testing tools.
3. Identify all application entry points and all database connection points.
4. Determine the actual architectural boundaries from the source code.
5. Trace imports and function calls across the application.
6. Identify monorepo packages, shared modules, generated code, server-only modules, and external dependencies.

Create a project-specific map such as:

| Layer | Actual location | Responsibilities |
|---|---|---|
| Frontend | Discover from source | User interface |
| API | Discover from source | Transport and request handling |
| Business Services | Discover from source | Business rules and use cases |
| Data Access | Discover from source | Persistence operations |
| Database | Discover from source | Schema, migrations, connections |

Do not create artificial folders solely to make the structure look compliant. Base the audit on real responsibilities and dependencies.

---

## 5. PHASE 2 — TRACE REQUESTS END TO END

Select representative features and trace them from the user interface to persistent storage.

For each feature, document:

```text
UI Component
    ↓
API Request / Server Adapter
    ↓
Route / Controller / Handler
    ↓
Business Service / Use Case
    ↓
Repository / Data Access Adapter
    ↓
Database Query / Transaction
    ↓
Persistent Record
```

Then trace the response in reverse.

For every trace, record:
- Feature name.
- Entry point and exact file path.
- Function or method names.
- Relevant import relationships.
- Request validation and authorization.
- Business logic location.
- Persistence implementation.
- Error propagation.
- Transaction boundaries where applicable.
- Tests covering the flow.

Trace at least one read operation, one create/update/delete operation, one authenticated operation, and one complex business workflow if the application supports them.

Expand to additional flows wherever there is evidence of shared or risky code.

Do not invent function names, file paths, or evidence. Mark unverified paths explicitly.

---

## 6. PHASE 3 — FIND ARCHITECTURAL VIOLATIONS

Search the entire repository for:

1. Database client initialization outside approved infrastructure and data access modules.
2. Direct SQL, ORM queries, or database SDK calls outside the data access layer.
3. API handlers accessing repositories or databases without going through business services.
4. Frontend modules importing server-only code or database-related packages.
5. Business services depending on HTTP controllers, request objects, or frontend modules.
6. Cross-layer imports and circular dependencies.
7. Duplicate business logic across routes, services, and UI components.
8. Unvalidated request inputs and inconsistent data contracts.
9. Database models leaking directly into public API responses where inappropriate.
10. Missing transaction boundaries for multi-step operations.
11. Inconsistent error handling that hides infrastructure or business failures.
12. Hard-coded application data that should be persistent and configurable.
13. Environment-specific configuration or secrets embedded in source code.
14. Unprotected administrative endpoints and missing server-side authorization.
15. Incomplete migrations, seed scripts, and schema definitions.
16. Test files that bypass normal dependency boundaries in ways that mask production problems.
17. Dead code, unused repositories, duplicate service implementations, and circular dependencies.
18. Database operations originating from cron jobs, queues, webhooks, CLI commands, or other non-HTTP entry points that bypass the approved architecture.

Use static analysis, dependency graphs, targeted searches, existing linters, and the project's available architecture-testing tools.

Do not rely solely on text searches. Follow the code paths to confirm whether a suspicious result is a real violation.

---

## 7. PHASE 4 — SECURITY AND DATA INTEGRITY CHECKS

Perform a focused security audit alongside the architecture audit.

Verify:
- Server-side authentication and authorization.
- Object-level and tenant-level access controls where applicable.
- SQL injection and unsafe query construction.
- Mass assignment and unsafe update operations.
- Input validation and output serialization.
- Sensitive-field exposure.
- Secure secret management and environment configuration.
- Password and session handling where applicable.
- Transaction integrity and concurrency safety.
- Rate limiting and abuse protection on sensitive API endpoints where appropriate.
- File upload validation and access control where relevant.
- Logging that avoids secrets and sensitive personal data.
- Administrative operations protected against unauthorized access.

Never perform destructive database operations or expose secrets during the audit.

Do not connect to a production database, execute destructive migrations, or run live data modifications unless explicitly authorized and the action is demonstrably necessary. Prefer source inspection, isolated test databases, and non-destructive validation.

---

## 8. PHASE 5 — IMPLEMENT ARCHITECTURE GUARDRAILS

After identifying the existing architecture and violations, add enforceable controls appropriate to the project's stack.

Possible controls include:
- ESLint restrictions on forbidden imports.
- TypeScript project references or package boundaries.
- Dependency-cruiser, Nx boundary rules, or equivalent tools where suitable.
- Python import-linter or equivalent dependency checks.
- Java package-boundary rules or ArchUnit.
- Backend-only module safeguards and client/server import restrictions.
- Repository and service interfaces where they improve separation.
- Architecture tests in CI.
- Automated checks that prevent future database access from unauthorized layers.

Choose tools based on the discovered stack. Do not install every tool unnecessarily.

Enforce rules such as:

```text
Frontend       → API client only
API            → Business Services
Services       → Data Access abstractions
Repositories   → Database clients
Database       → No dependencies on application layers
```

Where appropriate, allow infrastructure-specific modules to initialize and inject database clients without becoming a loophole for arbitrary application code to bypass the data access layer.

If the codebase already uses a valid dependency-injection pattern or a domain-oriented architecture, preserve it rather than introducing unnecessary abstractions.

---

## 9. PHASE 6 — REFACTOR SAFELY

Fix confirmed violations in priority order:

**P0 — Critical**
- Exposed secrets.
- Unauthorized access to sensitive data.
- Severe database injection risks.
- Unrestricted administrative operations.
- Dangerous data corruption or destructive workflows.

**P1 — High**
- Direct database access from frontend or API handlers.
- Business services bypassing required persistence abstractions.
- Missing critical authorization or transaction safeguards.
- Architectural bypasses that create significant security or integrity risks.

**P2 — Medium**
- Duplicated business rules.
- Poor separation of concerns.
- Circular dependencies.
- Inconsistent error handling or data mapping.
- Missing architecture guardrails.

**P3 — Low**
- Naming inconsistencies.
- Minor structural improvements.
- Noncritical maintainability issues.

For every change:
1. Understand existing behavior before editing.
2. Make the smallest safe change.
3. Preserve API contracts and user-visible behavior unless a change is necessary and documented.
4. Avoid broad rewrites or unrelated redesigns.
5. Add or update unit, integration, and architecture tests.
6. Run relevant formatting, linting, type checking, builds, and test suites.
7. Review the final diff for accidental changes.
8. Document anything that remains unresolved.

Do not claim a fix is verified if the corresponding check was not run successfully.

---

## 10. PHASE 7 — TEST THE ARCHITECTURE

Add or improve tests for the following properties:

### Frontend tests
- Components call approved API interfaces.
- No client bundle includes database drivers, database credentials, or private backend modules.
- UI code does not implement authoritative business decisions.

### API tests
- Request inputs are validated.
- Authorization is enforced.
- Handlers delegate business operations to services.
- Handlers do not directly issue database queries.
- Response shapes and error handling are consistent.

### Business service tests
- Business rules can be tested independently of HTTP.
- Invalid domain operations are rejected.
- Important invariants are preserved.
- Failures are propagated or translated correctly.
- Multi-step operations preserve required transaction semantics.

### Data access tests
- Repositories perform the expected reads and writes.
- Queries are safely parameterized or built with safe abstractions.
- Filtering, pagination, constraints, and mappings behave correctly.
- Persistence failures are handled predictably.

### Database tests
- Migrations apply successfully to an isolated test database.
- Schema constraints protect data integrity.
- Transactions behave correctly.
- Rollback and recovery expectations are documented and tested where feasible.

### Architecture tests
- Forbidden dependency directions fail automated checks.
- Database access is restricted to approved modules.
- Circular dependencies are rejected where feasible.
- All exceptions are documented and narrowly scoped.

Use mocks or fakes for isolated unit tests and a real isolated database for meaningful persistence integration tests when available. Do not mistake mocked tests for proof that production database behavior is correct.

---

## 11. PHASE 8 — VERIFY THE FINAL RESULT

Run the checks supported by the actual repository:

- Formatting.
- Linting.
- Static type checking.
- Unit tests.
- Integration tests.
- Architecture tests.
- Production build.
- Migration validation using an isolated database when available.
- Security scans using existing or appropriate tools.
- Dependency and secret scanning where feasible.

Inspect the commands in the package manifests, build files, CI workflows, and project documentation before running them.

Do not assume a particular package manager or test command. Do not delete lockfiles, replace project configuration, or upgrade major dependencies without a clear justification.

If a check cannot run because of missing services, environment variables, credentials, dependencies, or unavailable infrastructure, report that limitation precisely.

---

## 12. REQUIRED DELIVERABLES

Produce the following results in the repository.

### A. `docs/architecture/architecture-audit.md`

Include:
- Architecture overview.
- Actual five-layer directory and module mapping.
- Dependency rules.
- Request and data-flow diagrams.
- Confirmed violations, with file paths and line references.
- Severity and practical impact of each violation.
- Legitimate exceptions and their justification.
- Fixes applied and remaining technical debt.
- Commands executed and their actual results.

### B. `docs/architecture/architecture-compliance-matrix.md`

Use this structure:

| ID | Architectural rule | Evidence | Status | Severity | Remediation |
|---|---|---|---|---|---|
| ARCH-001 | Frontend uses approved APIs | File and line reference | PASS/FAIL/UNKNOWN | Priority | Action |
| ARCH-002 | API delegates to services | File and line reference | PASS/FAIL/UNKNOWN | Priority | Action |
| ARCH-003 | Services use data abstractions | File and line reference | PASS/FAIL/UNKNOWN | Priority | Action |
| ARCH-004 | DB access is restricted | File and line reference | PASS/FAIL/UNKNOWN | Priority | Action |
| ARCH-005 | Architecture rules are automated | Test or CI evidence | PASS/FAIL/UNKNOWN | Priority | Action |

Add enough rows to cover every identified rule and entry point.

Use the following statuses:
- **PASS:** Verified by concrete source evidence or a successful relevant automated check.
- **FAIL:** A confirmed violation exists.
- **UNKNOWN:** Evidence is incomplete, or a necessary check could not be performed.
- **NOT APPLICABLE:** The rule genuinely does not apply, with a documented explanation.

Never mark an item PASS solely because you could not find an obvious violation.

### C. Automated architecture tests

Create or update tests that detect forbidden imports, unauthorized database access, and dependency-boundary violations using the project's actual technology stack.

### D. Implementation summary

Report:
- Total findings.
- Confirmed violations by severity.
- Files changed.
- Tests added or updated.
- Tests and builds executed, including failures.
- Remaining risks and unresolved issues.
- Any manual checks that are still required.

### E. Architecture diagram

Create a Mermaid diagram in the documentation showing:
- The five layers.
- Permitted dependencies.
- Representative request and response flows.
- Approved infrastructure exceptions.

Keep the diagram consistent with the real source code.

---

## 13. ACCEPTANCE CRITERIA

The audit is complete only when:

1. The full repository and all relevant entry points have been examined.
2. The actual implementation has been checked rather than inferred from folder names.
3. Database access paths are identified and verified.
4. Confirmed architectural violations are documented with concrete evidence.
5. Critical issues have been fixed where safely possible.
6. Architectural boundaries are enforced by automated tests or static analysis wherever feasible.
7. Relevant tests, lint checks, type checks, and production builds have been executed when available.
8. Remaining exceptions and limitations are documented honestly.
9. The final documentation matches the final code.
10. No successful verification is claimed for a check that was not run or did not pass.

**Do not optimize for making the compliance report look green. Optimize for architectural correctness, security, testability, maintainability, and reliable production behavior.**

---

## 14. EXECUTION INSTRUCTIONS

Begin by inspecting the current repository and understanding its stack.

Proceed autonomously through discovery, audit, traceability, testing, targeted refactoring, and documentation. Do not ask me to identify files that can be discovered from the repository.

Do not stop after producing recommendations. Implement safe, confirmed fixes and add regression protection where feasible.

Preserve existing functionality and avoid destructive actions.

At the end, provide a concise but evidence-based report stating:

1. Whether the application respects the five-layer architecture.
2. The most serious confirmed violations.
3. What you actually fixed.
4. The exact verification commands and their results.
5. What remains unverified or requires manual intervention.

**Final requirement:** Give me an honest, evidence-backed architecture compliance assessment—not just a code review checklist or a proposed ideal architecture.