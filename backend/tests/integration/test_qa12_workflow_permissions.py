"""QA-12 Integration Tests: Workflow Role Restrictions, Assignee Ownership & Tenant Isolation (Issue #135).

Covers:
- Parameterized role-permission matrix across all 7 canonical roles + unauthenticated requests
- Submitter document ownership enforcement on submit, resubmit, workflow, review, and audit
- Reviewer/approver assignee ownership & handoff restrictions
- Cross-organization isolation (404 anti-enumeration) without side effects
- Immunity to payload role/actor/org tampering and header spoofing
"""
from __future__ import annotations

import pytest

from app.models.document import Document, DocumentStatus
from app.models.notification import Notification
from app.models.workflow import AuditEvent, DocumentTransition
from tests.integration.qa12_fixtures import (
    WorkflowWorld,
    qa12_client,
    qa12_db,
    qa12_env,
    qa12_fake_supabase,
    qa12_session_factory,
    qa12_world,
)

# Role matrix for each workflow endpoint on an org-alpha document owned by submitter_1.
# Per app/core/permissions.py, ORG_ADMIN and SYSTEM_ADMIN manage people/orgs/policies
# and intentionally do not have workflow, document, or audit permissions.
# Each entry: (endpoint, method, start_status, payload, allowed_roles, forbidden_roles)
ROLE_WORKFLOW_MATRIX = [
    (
        "submit",
        "POST",
        DocumentStatus.EXTRACTED,
        {},
        {"submitter_1"},
        {"reviewer_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "assign",
        "POST",
        DocumentStatus.SUBMITTED,
        {},
        {"reviewer_1"},
        {"submitter_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "request-changes",
        "POST",
        DocumentStatus.IN_REVIEW,
        {"comment": "Needs correction"},
        {"reviewer_1"},
        {"submitter_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "resubmit",
        "POST",
        DocumentStatus.CHANGES_REQUESTED,
        {},
        {"submitter_1"},
        {"reviewer_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "submit-for-approval",
        "POST",
        DocumentStatus.IN_REVIEW,
        {"auto_route": True},
        {"reviewer_1"},
        {"submitter_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "comments",
        "POST",
        DocumentStatus.IN_REVIEW,
        {"comment": "Review check"},
        {"reviewer_1"},
        {"submitter_1", "approver_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "approve",
        "POST",
        DocumentStatus.PENDING_APPROVAL,
        {"reason": "Approved"},
        {"approver_1"},
        {"submitter_1", "reviewer_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
    (
        "reject",
        "POST",
        DocumentStatus.PENDING_APPROVAL,
        {"reason": "Rejected"},
        {"approver_1"},
        {"submitter_1", "reviewer_1", "compliance", "auditor", "org_admin", "system_admin"},
    ),
]


class TestWorkflowRoleRestrictions:
    @pytest.mark.parametrize(
        "endpoint,method,start_status,payload,allowed_roles,forbidden_roles",
        ROLE_WORKFLOW_MATRIX,
        ids=[row[0] for row in ROLE_WORKFLOW_MATRIX],
    )
    def test_role_matrix_allows_authorized_and_rejects_unauthorized(
        self,
        qa12_client,
        qa12_world: WorkflowWorld,
        endpoint: str,
        method: str,
        start_status: DocumentStatus,
        payload: dict,
        allowed_roles: set[str],
        forbidden_roles: set[str],
    ) -> None:
        """Every workflow endpoint rejects unauthenticated (401) and unauthorized roles (403) without mutating state."""
        # 1. Unauthenticated must return 401
        doc_unauth = qa12_world.seed_document(
            status=start_status,
            assigned_reviewer_id=qa12_world.reviewer_1.id if start_status == DocumentStatus.IN_REVIEW else None,
            assigned_approver_id=qa12_world.approver_1.id if start_status == DocumentStatus.PENDING_APPROVAL else None,
            revision_number=1,
        )
        unauth_res = qa12_client.request(method, f"/api/documents/{doc_unauth.id}/{endpoint}", json=payload)
        assert unauth_res.status_code == 401

        # 2. Forbidden roles must return 403 and create zero state/audit side effects
        for role_attr in sorted(forbidden_roles):
            doc = qa12_world.seed_document(
                status=start_status,
                assigned_reviewer_id=qa12_world.reviewer_1.id if start_status == DocumentStatus.IN_REVIEW else None,
                assigned_approver_id=qa12_world.approver_1.id if start_status == DocumentStatus.PENDING_APPROVAL else None,
                revision_number=1,
            )
            actor = getattr(qa12_world, role_attr)
            request_payload = {"reviewer_id": actor.id} if endpoint == "assign" else payload
            res = qa12_client.request(
                method,
                f"/api/documents/{doc.id}/{endpoint}",
                json=request_payload,
                headers=qa12_world.headers(actor),
            )
            assert res.status_code == 403, f"{role_attr} calling {endpoint} got {res.status_code}: {res.text}"
            assert "error" in res.json()

            with qa12_world.fresh_session() as fresh_db:
                assert fresh_db.get(Document, doc.id).status == start_status
                assert fresh_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).count() == 0
                assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).count() == 0
                assert fresh_db.query(Notification).filter(Notification.document_id == doc.id).count() == 0

        # 3. Allowed roles must succeed (200 or 201)
        for role_attr in sorted(allowed_roles):
            doc = qa12_world.seed_document(
                status=start_status,
                assigned_reviewer_id=qa12_world.reviewer_1.id if start_status == DocumentStatus.IN_REVIEW else None,
                assigned_approver_id=qa12_world.approver_1.id if start_status == DocumentStatus.PENDING_APPROVAL else None,
                revision_number=1,
            )
            actor = getattr(qa12_world, role_attr)
            request_payload = {"reviewer_id": actor.id} if endpoint == "assign" else payload
            res = qa12_client.request(
                method,
                f"/api/documents/{doc.id}/{endpoint}",
                json=request_payload,
                headers=qa12_world.headers(actor),
            )
            assert res.status_code in {200, 201}, f"{role_attr} calling {endpoint} failed {res.status_code}: {res.text}"

    def test_queue_and_audit_endpoint_role_restrictions(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Verify role checks on review-queue, approval-queue, reviewers, workflow, review, and audit endpoints."""
        doc = qa12_world.seed_document(
            status=DocumentStatus.PENDING_APPROVAL,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            assigned_approver_id=qa12_world.approver_1.id,
            revision_number=1,
        )

        # Unauthenticated
        assert qa12_client.get("/api/documents/workflow/review-queue").status_code == 401
        assert qa12_client.get("/api/documents/workflow/approval-queue").status_code == 401
        assert qa12_client.get("/api/documents/workflow/reviewers").status_code == 401
        assert qa12_client.get(f"/api/audit/{doc.id}").status_code == 401

        # Review queue: REVIEWER and APPROVER allowed; SUBMITTER, COMPLIANCE, AUDITOR, ORG_ADMIN, SYSTEM_ADMIN forbidden
        for attr in ("reviewer_1", "approver_1"):
            assert qa12_client.get("/api/documents/workflow/review-queue", headers=qa12_world.headers(getattr(qa12_world, attr))).status_code == 200
        for attr in ("submitter_1", "compliance", "auditor", "org_admin", "system_admin"):
            assert qa12_client.get("/api/documents/workflow/review-queue", headers=qa12_world.headers(getattr(qa12_world, attr))).status_code == 403

        # Approval queue: APPROVER allowed; SUBMITTER, REVIEWER, COMPLIANCE, AUDITOR, ORG_ADMIN, SYSTEM_ADMIN forbidden
        assert qa12_client.get("/api/documents/workflow/approval-queue", headers=qa12_world.headers(qa12_world.approver_1)).status_code == 200
        for attr in ("submitter_1", "reviewer_1", "compliance", "auditor", "org_admin", "system_admin"):
            assert qa12_client.get("/api/documents/workflow/approval-queue", headers=qa12_world.headers(getattr(qa12_world, attr))).status_code == 403

        # Document visibility is required even when a role has audit capability.
        for attr in ("submitter_1", "reviewer_1", "approver_1"):
            assert qa12_client.get(f"/api/audit/{doc.id}", headers=qa12_world.headers(getattr(qa12_world, attr))).status_code == 200
        for attr in ("submitter_2", "reviewer_2", "approver_2", "auditor", "compliance", "org_admin", "system_admin"):
            assert qa12_client.get(f"/api/audit/{doc.id}", headers=qa12_world.headers(getattr(qa12_world, attr))).status_code == 403


class TestAssigneeAndSubmitterOwnershipGuards:
    def test_submitter_cannot_submit_resubmit_or_inspect_other_submitters_document(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        doc_sub1 = qa12_world.seed_document(uploaded_by=qa12_world.submitter_1, status=DocumentStatus.EXTRACTED)
        sub2_hdr = qa12_world.headers(qa12_world.submitter_2)

        assert qa12_client.post(f"/api/documents/{doc_sub1.id}/submit", json={}, headers=sub2_hdr).status_code == 403
        assert qa12_client.get(f"/api/documents/{doc_sub1.id}/workflow", headers=sub2_hdr).status_code == 403
        assert qa12_client.get(f"/api/documents/{doc_sub1.id}/review", headers=sub2_hdr).status_code == 403
        assert qa12_client.get(f"/api/audit/{doc_sub1.id}", headers=sub2_hdr).status_code == 403

        # Put in CHANGES_REQUESTED -> submitter_2 still cannot resubmit
        doc_changes = qa12_world.seed_document(
            uploaded_by=qa12_world.submitter_1,
            status=DocumentStatus.CHANGES_REQUESTED,
            revision_number=1,
        )
        assert qa12_client.post(f"/api/documents/{doc_changes.id}/resubmit", json={}, headers=sub2_hdr).status_code == 403

    def test_unassigned_reviewer_and_unassigned_approver_are_blocked_from_assigned_documents(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        doc_review = qa12_world.seed_document(
            status=DocumentStatus.IN_REVIEW,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            revision_number=1,
        )
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)

        # Reviewer 2 cannot steal, comment, request changes, or submit-for-approval on Reviewer 1's doc
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_2.id},
            headers=rev2_hdr,
        ).status_code == 403
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/comments",
            json={"comment": "Hijack"},
            headers=rev2_hdr,
        ).status_code == 403
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/request-changes",
            json={"comment": "Hijack"},
            headers=rev2_hdr,
        ).status_code == 403
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/submit-for-approval",
            json={},
            headers=rev2_hdr,
        ).status_code == 403

        # Approver cannot request changes or comment while document is still IN_REVIEW
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/request-changes",
            json={"comment": "Too early"},
            headers=app1_hdr,
        ).status_code == 403
        assert qa12_client.post(
            f"/api/documents/{doc_review.id}/comments",
            json={"comment": "Too early"},
            headers=app1_hdr,
        ).status_code == 403

        # Document in PENDING_APPROVAL assigned to approver_1
        doc_pending = qa12_world.seed_document(
            status=DocumentStatus.PENDING_APPROVAL,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            assigned_approver_id=qa12_world.approver_1.id,
            revision_number=1,
        )
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app2_hdr = qa12_world.headers(qa12_world.approver_2)

        # Reviewer cannot request changes while pending approval
        assert qa12_client.post(
            f"/api/documents/{doc_pending.id}/request-changes",
            json={"comment": "Take back"},
            headers=rev1_hdr,
        ).status_code == 403

        # Unassigned Approver 2 cannot approve, reject, comment, or request changes on Approver 1's doc
        assert qa12_client.post(f"/api/documents/{doc_pending.id}/approve", json={"reason": "Steal"}, headers=app2_hdr).status_code == 403
        assert qa12_client.post(f"/api/documents/{doc_pending.id}/reject", json={"reason": "Steal"}, headers=app2_hdr).status_code == 403
        assert qa12_client.post(f"/api/documents/{doc_pending.id}/comments", json={"comment": "Steal"}, headers=app2_hdr).status_code == 403
        assert qa12_client.post(f"/api/documents/{doc_pending.id}/request-changes", json={"comment": "Steal"}, headers=app2_hdr).status_code == 403


class TestCrossOrganizationAndTamperingProtection:
    def test_cross_organization_users_cannot_access_or_mutate_workflow_or_audit(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """All workflow & audit operations reject cross-org callers with 404 anti-enumeration and zero mutations."""
        doc_alpha = qa12_world.seed_document(
            status=DocumentStatus.PENDING_APPROVAL,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            assigned_approver_id=qa12_world.approver_1.id,
            revision_number=1,
        )
        for beta_user in (
            qa12_world.beta_submitter,
            qa12_world.beta_reviewer,
            qa12_world.beta_approver,
            qa12_world.beta_auditor,
        ):
            hdr = qa12_world.headers(beta_user)
            assert qa12_client.get(f"/api/documents/{doc_alpha.id}/workflow", headers=hdr).status_code == 404
            assert qa12_client.get(f"/api/documents/{doc_alpha.id}/review", headers=hdr).status_code == 404
            assert qa12_client.get(f"/api/audit/{doc_alpha.id}", headers=hdr).status_code == 404
            assert qa12_client.post(f"/api/documents/{doc_alpha.id}/approve", json={"reason": "Cross-org"}, headers=hdr).status_code in {403, 404}
            assert qa12_client.post(f"/api/documents/{doc_alpha.id}/reject", json={"reason": "Cross-org"}, headers=hdr).status_code in {403, 404}
            assert qa12_client.post(f"/api/documents/{doc_alpha.id}/request-changes", json={"comment": "Cross-org"}, headers=hdr).status_code in {403, 404}

        beta_adm_hdr = qa12_world.headers(qa12_world.beta_admin)
        assert qa12_client.get(f"/api/documents/{doc_alpha.id}/workflow", headers=beta_adm_hdr).status_code == 403
        assert qa12_client.get(f"/api/audit/{doc_alpha.id}", headers=beta_adm_hdr).status_code == 403

        with qa12_world.fresh_session() as fresh_db:
            persisted = fresh_db.get(Document, doc_alpha.id)
            assert persisted.status == DocumentStatus.PENDING_APPROVAL
            assert persisted.assigned_approver_id == qa12_world.approver_1.id
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc_alpha.id).count() == 0

    def test_payload_and_header_tampering_cannot_escalate_privileges_or_switch_org(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Supplying forged role/actor/org fields in JSON body or headers cannot bypass authorization."""
        doc = qa12_world.seed_document(
            status=DocumentStatus.PENDING_APPROVAL,
            assigned_approver_id=qa12_world.approver_1.id,
            revision_number=1,
        )
        spoofed_headers = {
            **qa12_world.headers(qa12_world.submitter_1),
            "X-User-Role": "APPROVER",
            "X-Role": "SYSTEM_ADMIN",
            "X-Permissions": "workflow:decide,*",
        }
        tampered_body = {
            "reason": "Tampered approval",
            "role": "APPROVER",
            "actor_id": qa12_world.approver_1.id,
            "approver_id": qa12_world.approver_1.id,
            "organization_id": qa12_world.org_alpha.id,
        }
        res = qa12_client.post(f"/api/documents/{doc.id}/approve", json=tampered_body, headers=spoofed_headers)
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "APPROVAL_FORBIDDEN"

        # Cross-org X-Organization-Id header tampering fails closed with 403 MEMBERSHIP_REQUIRED
        cross_org_hdr = qa12_world.headers(qa12_world.beta_approver, org_id=qa12_world.org_alpha.id)
        cross_res = qa12_client.post(f"/api/documents/{doc.id}/approve", json={"reason": "Hijack"}, headers=cross_org_hdr)
        assert cross_res.status_code == 403
        assert cross_res.json()["error"]["code"] == "MEMBERSHIP_REQUIRED"

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(Document, doc.id).status == DocumentStatus.PENDING_APPROVAL
