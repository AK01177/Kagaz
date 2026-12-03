# Backend authorization audit

This document describes the selected authorization policy, the current role-permission definitions, and the principal endpoint checks. The code remains the source of truth, and the endpoint descriptions below are an audit aid, not proof that all paths are secure.

## Identity and organization

- Supabase access tokens are verified in `backend/api/auth.py`; the backend resolves the active Kagaz user, organization membership, and role. Client-supplied roles or permissions do not grant authority.
- `require_permission` enforces the role-permission matrix. Organization, document ownership, assignment, and workflow state checks are additional requirements. Frontend navigation is not an authorization boundary.
- Authorization errors are generally returned as `{"error": {"code": "...", "message": "..."}}`; unauthenticated requests receive 401, forbidden requests typically 403, and some cross-organization workflow and assistant lookups return 404.
- The permission helper also accepts explicit server-verified grants in the identity object; client-supplied grants must not be trusted. Such a grant is not a substitute for document visibility or tenant checks.

## Document visibility policy

| Role | Selected document visibility |
| --- | --- |
| SUBMITTER | Documents they uploaded. |
| REVIEWER | Documents assigned to them and unassigned documents in the submitted review queue. |
| APPROVER | Documents assigned to them and unassigned documents in the pending approval queue. |
| ORG_ADMIN, SYSTEM_ADMIN, COMPLIANCE, AUDITOR | No document visibility under the selected rules. |

`backend/services/document_access.py` implements this rule for document reads. Document lists and counts apply equivalent filters. Metadata and file routes deny requests when ownership or assignment cannot be verified. Document-specific workflow, review, audit, validation and assistant operations require applicable object checks in addition to the capability below. An active organization boundary applies to every role. A capability grant alone does not establish access to any particular record.

## Role-permission matrix

This table is generated from `ROLE_PERMISSIONS` in `backend/app/core/permissions.py`. Yes means the role has the named endpoint capability; it does **not** bypass document visibility, tenant, assignment, state, or policy-classification checks. Compliance and auditor roles therefore have some document-related capabilities but cannot read a document under the selected visibility policy. Administrators do not have document capabilities in the current matrix.

| Permission | SUBMITTER | REVIEWER | APPROVER | COMPLIANCE | AUDITOR | ORG_ADMIN | SYSTEM_ADMIN |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `documents:upload` | Yes | - | - | - | - | - | - |
| `documents:read` | Yes | Yes | Yes | Yes | Yes | - | - |
| `documents:classify` | - | Yes | - | - | - | - | - |
| `documents:correct_classification` | - | Yes | - | - | - | - | - |
| `documents:read_extraction` | - | Yes | Yes | Yes | Yes | - | - |
| `documents:run_extraction` | - | Yes | - | - | - | - | - |
| `documents:validate` | Yes | Yes | - | Yes | - | - | - |
| `documents:validate_policy` | Yes | Yes | Yes | Yes | - | - | - |
| `policies:read` | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| `policies:admin` | - | - | - | - | - | Yes | Yes |
| `workflow:submit` | Yes | - | - | - | - | - | - |
| `workflow:resubmit` | Yes | - | - | - | - | - | - |
| `workflow:view_reviewers` | Yes | Yes | Yes | - | - | - | - |
| `workflow:view_status` | Yes | Yes | Yes | Yes | Yes | - | - |
| `workflow:review_queue` | - | Yes | Yes | - | - | - | - |
| `workflow:approval_queue` | - | - | Yes | - | - | - | - |
| `workflow:assign_reviewer` | - | Yes | - | - | - | - | - |
| `workflow:request_changes` | - | Yes | Yes | - | - | - | - |
| `workflow:submit_for_approval` | - | Yes | - | - | - | - | - |
| `workflow:review_detail` | Yes | Yes | Yes | Yes | Yes | - | - |
| `workflow:review_comment` | - | Yes | Yes | - | - | - | - |
| `workflow:decide` | - | - | Yes | - | - | - | - |
| `audit:read` | Yes | Yes | Yes | Yes | Yes | - | - |
| `assistant:query` | Yes | Yes | Yes | Yes | Yes | - | - |
| `notifications:read` | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| `admin:org_read` | - | - | - | - | - | Yes | Yes |
| `admin:users_read` | - | - | - | - | - | Yes | Yes |
| `admin:users_manage` | - | - | - | - | - | Yes | Yes |
| `admin:orgs_manage` | - | - | - | - | - | - | Yes |

## Reviewer and approver responsibilities

| Responsibility | Reviewer | Approver |
| --- | --- | --- |
| View own assigned work or eligible unassigned queue work | Yes, review queue | Yes, approval queue |
| Assign reviewer; classify, correct or re-extract | Yes, subject to workflow and document checks | No capability |
| Request changes and comment | Yes, subject to state and assignment | Yes, subject to state and assignment |
| Submit for approval | Yes, subject to state and assignment | No capability |
| Approve or reject | No capability | Yes, subject to state and assignment |
| Manage policies or organization members | No | No |

## Endpoint access overview

The role matrix above defines capability grants; the following lists the primary dependencies and intended scope. More than one condition can apply. See the named route and service before relying on an entry; tests do not yet establish complete coverage of every path.

| Endpoint or group | Capability / dependency | Additional checks |
| --- | --- | --- |
| `GET /api/health`, `GET /api/health/ready` | Public | Health responses only. |
| `GET /api/auth/me`, `GET /api/auth/memberships` | Verified identity | Active membership and resolved organization context. |
| `POST /api/auth/organizations`, `POST /api/auth/invites/redeem` | Verified identity | Organization creation or invite-specific checks; consult route for membership prerequisites. |
| `GET /api/documents`, `GET /api/documents/count` | `documents:read` | Active organization and role-specific visibility; roles without visibility receive no records. |
| `POST /api/documents` | `documents:upload` | Organization and uploader come from verified identity. |
| `GET /api/documents/{id}`, `GET /api/documents/{id}/file` | `documents:read` | Organization and verified owner or reviewer/approver assignment/queue visibility. |
| `POST /api/documents/{id}/classify` | `documents:classify` | Document organization and reviewer visibility. |
| `PATCH /api/documents/{id}/classification` | `documents:correct_classification` | Document organization and reviewer visibility. |
| `GET /api/documents/{id}/extract` | `documents:read_extraction` | Organization and document visibility. |
| `POST /api/documents/{id}/extract` | `documents:run_extraction` | Organization and document visibility. |
| `POST /api/documents/{id}/validate` | `documents:validate` | Organization and document visibility. |
| `GET /api/documents/{id}/validate` | `documents:read` | Organization and document visibility. |
| `POST /api/documents/{id}/validate-policy` | `documents:validate_policy` | Organization and document visibility; returned findings use policy visibility checks. |
| `GET /api/policies`, `GET /api/policies/{id}` | `policies:read` | Active organization and readable policy classification. |
| `POST /api/policies/retrieve` | `policies:read` | Organization, readable classification and applicable policy/version filters in retrieval. |
| `POST /api/policies`, `PUT /api/policies/{id}`, `DELETE /api/policies/{id}` | `policies:admin` | Active organization; policy changes are scoped to that organization. |
| `POST /api/policies/ingest` | `policies:admin` | Active organization and ingestion scope. |
| `GET /api/policies/{id}/versions` | `policies:admin` | Policy belongs to the active organization. |
| `POST /api/policies/{id}/versions/{version_id}/retry` | `policies:admin` | Policy, version and any source document must belong to the active organization; failed versions only. |
| `GET /api/documents/workflow/review-queue` and `/count` | `workflow:review_queue` | Organization, role, status and assignment/queue filters. |
| `GET /api/documents/workflow/approval-queue` and `/count` | `workflow:approval_queue` | Organization, pending-approval status and assignment/queue filters. |
| `GET /api/documents/workflow/reviewers` | `workflow:view_reviewers` | Eligible active reviewer memberships within the organization. |
| `GET /api/documents/{id}/workflow` | `workflow:view_status` | Organization and document visibility. |
| `POST /api/documents/{id}/submit`, `/resubmit` | `workflow:submit`, `workflow:resubmit` | Organization, submitter ownership and transition checks. |
| `POST /api/documents/{id}/assign` | `workflow:assign_reviewer` | Organization, assignment eligibility and workflow guards. |
| `POST /api/documents/{id}/request-changes`, `/submit-for-approval` | `workflow:request_changes`, `workflow:submit_for_approval` | Organization, assignment and workflow state guards. |
| `GET /api/documents/{id}/review` | `workflow:review_detail` | Organization and document visibility; saved policy findings are filtered. |
| `POST /api/documents/{id}/comments`, `/approve`, `/reject` | `workflow:review_comment` or `workflow:decide` | Organization, assignment, role and state guards. |
| `GET /api/audit/{id}` | `audit:read` | Organization and document visibility. |
| `POST /api/documents/{id}/assistant/query` and `/assistant`; `GET .../assistant/insights` | `assistant:query` | Organization and document visibility; retrieved policies are classification-filtered. |
| `GET /api/notifications` | `notifications:read` | Filtered by recipient and active organization. |
| `PATCH` or `POST /api/notifications/{id}/read`; `POST /api/notifications/read-all` | `notifications:read` | Recipient and active organization. |
| `GET /api/admin/organization` | `admin:org_read` | Active organization only. |
| `GET /api/admin/users`, `GET /api/admin/invites` | `admin:users_read` | Active organization only. |
| `POST /api/admin/users`, `PUT /api/admin/users/{id}` | `admin:users_manage` | Active organization and role escalation guards. |
| `POST /api/admin/invites`, `DELETE /api/admin/invites/{id}` | `admin:users_manage` | Active organization; system-admin invites require system-admin role. |
| `GET` or `POST /api/admin/organizations` | `admin:orgs_manage` | System-admin capability. |

## Policy classification and assistant retrieval

Policy search uses `PolicyScope` in `backend/services/policy_retrieval.py` for tenant, active state, classification and version filters. Public and internal policies are available to recognized members; reviewer-only policies to reviewers, approvers, compliance, auditors and admins; confidential policies to compliance, auditors and admins; restricted policies to admins. Missing and unknown roles have no readable classifications. Vector and keyword searches apply these scope filters.

The assistant checks access to the selected document before retrieving its fields and authorized policy evidence. Questions and retrieved content are untrusted input. The assistant does not execute user-supplied SQL. Stored validation results are filtered for the viewer's policy visibility.

## Verification and outstanding work

- A focused security and related API run passed 234 tests using isolated SQLite and a fake authentication provider; 32 additional workflow and assistant tests passed. An earlier frontend lint and production build passed.
- A broader earlier backend run stopped after 15 failures; some tests assume earlier auditor access or allow reviewer operations without a verifiable database record. Not every failure has been investigated.
- The configured database could not be reached from the test environment. PostgreSQL tenant isolation, database account privileges and deployment-specific row-level security remain unverified. The repository review did not find PostgreSQL row-level security policies.
- S3 and cache test modules were not collected because their Python dependencies were unavailable. No production login, live workflow or deployment-specific storage access was verified.
- User input must be bound through SQLAlchemy expressions or parameters; dynamic identifiers need an allowlist. The keyword-search injection regression test is one test, not proof against every injection path.
- Existing finalized documents cannot be reclassified or re-extracted through the processing endpoints. This status check is not yet atomic with an approval in another transaction: concurrent approval and processing still need transaction-level coordination and PostgreSQL tests.
- New invite codes contain 128 random bits and redemption attempts are rate-limited. Previously issued codes retain their previous strength; expiration and usage limits can still be optional and codes are stored in plaintext. Review existing invites before deployment.
- Processing and invite attempts use shared Redis rate-limit buckets when Redis is available, with per-process fallback otherwise. The fallback is not a distributed quota; concurrency limits, comprehensive cost controls and production rate-limit behavior still need verification.
- Token cache entries are capped by the token expiry, but a cached token may continue to be accepted until the cache expires following revocation. Cache revocation and deployment requirements should be reviewed.
- Legacy validation only selects policies readable by the actor and filters saved results. The assistant's regression tests verify isolation of restricted evidence, but do not prove model-generated claims are correct or prevent every prompt-injection attempt.

## Previously recorded audit findings

The following findings were recorded in the earlier audit. They are retained as project history and have not all been independently re-audited in the latest test run.

1. **`POST /api/documents/{document_id}/classify` lacked a role dependency**: Previously accepted `get_active_organization_id`, allowing any authenticated role (`SUBMITTER`, `AUDITOR`, `APPROVER`) to trigger reclassification. Tightened to `require_classifier` (`Permission.DOCUMENTS_CLASSIFY`).
2. **Coarse `require_workflow_actor` on all workflow/assistant/notification routes**: Previously relied solely on deep service checks after entering route handlers. Replaced with per-route `require_permission(Permission.<CAP>)` dependencies so unauthorized calls fail immediately at FastAPI dependency resolution with consistent `403` payloads.
3. **Policy CRUD endpoints (`backend/api/policies.py`)**: `POST`/`PUT`/`DELETE` previously accepted `require_reviewer` (allowing reviewers/approvers to delete or modify org policies) while `GET` only accepted `require_submitter` (blocking `REVIEWER`/`APPROVER`/`AUDITOR` from listing/reading policies via `/api/policies`). Fixed to `require_policy_admin` for mutations/version-admin and `require_policy_reader` for reads.
4. **Submission/Review/Approval role overlap**: Removed `APPROVER` from `ASSIGN_REVIEWER_CALLER_ROLES` and `POST /api/documents/{id}/extract` from `require_submitter`, tightened `GET /api/documents/{id}/extract` to `require_extraction_reader`, restricted `SUBMITTER` read/download/validate operations to documents uploaded by that submitter, and prevented read-only `AUDITOR` accounts from mutating validation runs via `POST /api/documents/{id}/validate-policy`.
5. **Organization-scoped Admin APIs (`backend/app/api/routes/admin.py`)**: Added tenant-isolated admin endpoints protected by `Permission.ADMIN_*`, ensuring reviewers/submitters/approvers receive `403` and admins cannot inspect or modify memberships in any other organization.
