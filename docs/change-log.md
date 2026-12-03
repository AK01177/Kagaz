# Project change log

This document records changes made during project tasks, including their purpose, affected files, verification, and remaining work. New entries appear first. Dates identify when an entry was recorded; retrospective entries are labelled explicitly.

The [authorization audit](authorization-audit.md) contains the detailed access rules, role matrix, and endpoint inventory. This log records changes to that implementation and links to the audit for its current security limitations.

## 2026-12-03 — Establish ongoing change documentation

### Request and changes

The user requested a document of changes whenever the project is changed.

| File | Change |
| --- | --- |
| `AGENTS.md` | Added repository instructions requiring a dated change-log entry for each task that modifies project files, with actual verification results and follow-up work. |
| `docs/change-log.md` | Created this log and recorded the recent security work below. |

### Verification and impact

Reviewed the existing authorization audit and current security diff to prepare the retrospective entry. Checked the new documents for formatting errors and valid local links. Application tests were not rerun for this documentation-only task. This entry introduces no application behavior, database schema, dependency, or deployment changes.

## 2026-12-03 — Recent security fixes (retrospective)

This entry documents the preceding security task in this conversation. The fixes are present in the current working tree; this entry does not establish that they have been committed or deployed. Test results below were reported during that task and were not rerun while creating this log. It is not an inventory of every earlier authorization change.

### Purpose

Address relevant findings in the supplied security review: inaccessible policy results leaking through legacy validation, document access relying on metadata, reprocessing finalized documents, weak invitation codes, token caching beyond expiry, and unrestricted processing attempts.

The selected document visibility remains: submitters see their own documents; reviewers and approvers see assigned documents or their eligible unassigned queue items; administrators, compliance users, and auditors have no document visibility under the selected rules.

### Implementation changes

| File | Change and resulting behavior |
| --- | --- |
| `backend/api/documents.py` | Added a shared database-record authorization helper for document access. Organization and visibility checks use the canonical record; unavailable database access returns 503, a missing record returns 404, and failed visibility checks return 403. File downloads authorize before obtaining storage or opening files. Metadata responses omit inaccessible legacy validation results, and direct validation reads deny access to those results. Classification, classification correction, and extraction reject already approved or rejected documents with 409. Processing routes invoke the shared rate limiter. |
| `backend/services/validation.py` | Legacy validation selects active policies within the actor's organization, domain, and readable classifications. An explicitly supplied policy from another organization or an unreadable classification is rejected. The document endpoint passes the authenticated actor's role. |
| `backend/services/policy_visibility.py` | Added a shared visibility check for saved legacy validation. It verifies the referenced policy's organization and classification. Results without a policy reference are exposed only when their evidence identifies the known default baseline and passes the additional baseline checks. |
| `backend/services/workflow.py` | Passed the viewing actor's role into workflow response construction. Inaccessible legacy validation is omitted from workflow summaries and review detail. |
| `backend/app/api/routes/admin.py` | Replaced the previous short invitation codes with codes containing 128 random bits, encoded with a `KGZ-` prefix and Base32. New codes fit the existing 32-character database column. |
| `backend/api/auth.py` | Applied invitation redemption limits after authentication and email confirmation. Increased the raw input length limit from 32 to 128 characters; the code is still trimmed and normalized before lookup. |
| `backend/services/token_cache.py` | Bound cache lifetime by both the configured TTL and the token's remaining lifetime. Expired tokens and tokens without a usable expiry bypass the cache. Decoding the expiry does not authenticate the token; verification still uses the authentication provider. |
| `backend/services/rate_limit.py` | Added request buckets using an atomic Redis script when Redis is available and an in-process fallback otherwise. Processing shares limits of 120 requests per user and 600 per organization per 60 seconds. Invitation redemption uses 10 per user and 1,000 globally per 60 seconds. Exceeding a bucket returns 429 with `Retry-After`. |
| `backend/app/api/routes/policies.py` | Applied processing limits to policy ingestion and failed-version retries. |
| `backend/app/api/routes/policy_validation.py` | Applied processing limits after document access checks and before running policy validation. |
| `docs/authorization-audit.md` | Updated verification results and outstanding security work while retaining the detailed access-policy structure. |

### Test changes

| File | Coverage or fixture update |
| --- | --- |
| `backend/tests/security/test_security_regressions.py` | Added checks for legacy policy-result visibility across document, workflow, and review responses; readable policy selection; finalized-document processing guards; authorization before file storage access; invitation code format; token expiry; and local invitation limits. An adversarial-question test checks that restricted policy evidence does not reach the model and that the workflow state is not changed. |
| `backend/tests/security/test_tenant_isolation.py` | Updated orphaned-document expectations to 404 because the canonical database record is missing. |
| `backend/tests/test_review_approval_apis.py` | Added the policy reference to a validation fixture so evidence visibility can be verified against its policy. |
| `backend/tests/test_token_cache_and_health.py` | Replaced opaque mock token strings with JWT fixtures containing expiry claims. This module was not run because `fakeredis` was unavailable. |

### Recorded verification

| Check from the security task | Recorded result and scope |
| --- | --- |
| Focused security and related API suite | **234 passed**, using isolated SQLite and a fake authentication provider. Included admin endpoints, legacy validation, policy access, assistant APIs, document visibility, and policy validation. S3 document-flow and identity-cache modules were explicitly excluded. |
| Additional workflow and assistant suite | **32 passed** across workflow state-machine, review/approval API, status-reset guard, and assistant-answer tests. |
| Python compilation | `compileall` completed successfully. |
| Earlier broader backend run | Stopped after 15 failures; the focused results do not establish that the full suite passes. |
| External-service verification | Live PostgreSQL, S3, and Redis behavior was not verified. The configured database could not be reached, and relevant Python test dependencies were unavailable. |

### Remaining work and rollout considerations

- Coordinate approval and processing within database transactions. The finalized-status guard rejects documents already finalized when checked, but does not close the race with a concurrent approval.
- Review previously issued invitations. New code generation does not strengthen existing codes; optional expiry and usage limits and plaintext storage remain.
- Verify distributed rate limits with Redis. The fallback counts requests within each process; request limits do not provide concurrency limits or comprehensive cost controls.
- Review revocation requirements for cached authentication. An otherwise unexpired token may remain accepted until its cache entry expires after revocation.
- Complete external-service and broader regression testing. The adversarial-question regression verifies the tested evidence boundary, not general immunity to prompt injection or incorrect model output.

See [Verification and outstanding work](authorization-audit.md#verification-and-outstanding-work) for the detailed security audit status. These fixes do not establish complete security or production readiness.
