"""QA-12 Integration Tests: Invalid Workflow Transitions & Failure Consistency (Issue #135).

Covers:
- Parameterized invalid state transition matrix across pre-review, in-flight, and terminal states
- Verification that rejected transitions leave document state, assignees, history,
  audit events, and notifications completely untouched
- Missing documents, empty comments, ineligible assignees, and duplicate decision guards
- Atomic DB rollback on flush/persistence failure and fault-isolated notification failure
"""
from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest

from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.notification import Notification
from app.models.workflow import AuditEvent, DocumentTransition, ReviewComment
from services.workflow import WorkflowError, add_review_comment, submit_document
from tests.integration.qa12_fixtures import (
    WorkflowWorld,
    qa12_client,
    qa12_db,
    qa12_env,
    qa12_fake_supabase,
    qa12_session_factory,
    qa12_world,
)

# Actions and invalid starting statuses based on backend/services/workflow.py
INVALID_TRANSITION_MATRIX = [
    # Pre-review statuses cannot skip directly to assign/request-changes/resubmit/submit-for-approval/approve/reject/comments
    (DocumentStatus.EXTRACTED, "assign", "reviewer_1", {"auto_route": True}),
    (DocumentStatus.EXTRACTED, "request-changes", "reviewer_1", {"comment": "Bad state"}),
    (DocumentStatus.EXTRACTED, "resubmit", "submitter_1", {}),
    (DocumentStatus.EXTRACTED, "submit-for-approval", "reviewer_1", {}),
    (DocumentStatus.EXTRACTED, "approve", "approver_1", {"reason": "Skip review"}),
    (DocumentStatus.EXTRACTED, "reject", "approver_1", {"reason": "Skip review"}),
    (DocumentStatus.EXTRACTED, "comments", "reviewer_1", {"comment": "Too early"}),
    (DocumentStatus.FAILED, "submit", "submitter_1", {}),
    (DocumentStatus.PROCESSING, "submit", "submitter_1", {}),
    # SUBMITTED cannot resubmit, request-changes, submit-for-approval, approve, or reject
    (DocumentStatus.SUBMITTED, "submit", "submitter_1", {}),
    (DocumentStatus.SUBMITTED, "request-changes", "reviewer_1", {"comment": "Not in review"}),
    (DocumentStatus.SUBMITTED, "resubmit", "submitter_1", {}),
    (DocumentStatus.SUBMITTED, "submit-for-approval", "reviewer_1", {}),
    (DocumentStatus.SUBMITTED, "approve", "approver_1", {"reason": "Bypass review"}),
    (DocumentStatus.SUBMITTED, "reject", "approver_1", {"reason": "Bypass review"}),
    # IN_REVIEW cannot submit, resubmit, approve, or reject before submit-for-approval
    (DocumentStatus.IN_REVIEW, "submit", "submitter_1", {}),
    (DocumentStatus.IN_REVIEW, "resubmit", "submitter_1", {}),
    (DocumentStatus.IN_REVIEW, "approve", "approver_1", {"reason": "Not submitted for approval"}),
    (DocumentStatus.IN_REVIEW, "reject", "approver_1", {"reason": "Not submitted for approval"}),
    # CHANGES_REQUESTED can only resubmit (or comment); cannot assign, request-changes again, submit-for-approval, approve, or reject
    (DocumentStatus.CHANGES_REQUESTED, "submit", "submitter_1", {}),
    (DocumentStatus.CHANGES_REQUESTED, "assign", "reviewer_1", {"auto_route": True}),
    (DocumentStatus.CHANGES_REQUESTED, "request-changes", "reviewer_1", {"comment": "Already requested"}),
    (DocumentStatus.CHANGES_REQUESTED, "submit-for-approval", "reviewer_1", {}),
    (DocumentStatus.CHANGES_REQUESTED, "approve", "approver_1", {"reason": "Not resubmitted"}),
    (DocumentStatus.CHANGES_REQUESTED, "reject", "approver_1", {"reason": "Not resubmitted"}),
    # PENDING_APPROVAL cannot submit, assign, resubmit, or submit-for-approval again
    (DocumentStatus.PENDING_APPROVAL, "submit", "submitter_1", {}),
    (DocumentStatus.PENDING_APPROVAL, "assign", "reviewer_1", {"auto_route": True}),
    (DocumentStatus.PENDING_APPROVAL, "resubmit", "submitter_1", {}),
    (DocumentStatus.PENDING_APPROVAL, "submit-for-approval", "reviewer_1", {}),
    # Terminal APPROVED state rejects all further workflow mutations and comments
    (DocumentStatus.APPROVED, "submit", "submitter_1", {}),
    (DocumentStatus.APPROVED, "assign", "reviewer_1", {"auto_route": True}),
    (DocumentStatus.APPROVED, "request-changes", "approver_1", {"comment": "Too late"}),
    (DocumentStatus.APPROVED, "resubmit", "submitter_1", {}),
    (DocumentStatus.APPROVED, "submit-for-approval", "reviewer_1", {}),
    (DocumentStatus.APPROVED, "approve", "approver_1", {"reason": "Duplicate approve"}),
    (DocumentStatus.APPROVED, "reject", "approver_1", {"reason": "Reverse approve"}),
    (DocumentStatus.APPROVED, "comments", "approver_1", {"comment": "Post-approval comment"}),
    # Terminal REJECTED state rejects all further workflow mutations and comments
    (DocumentStatus.REJECTED, "submit", "submitter_1", {}),
    (DocumentStatus.REJECTED, "assign", "reviewer_1", {"auto_route": True}),
    (DocumentStatus.REJECTED, "request-changes", "approver_1", {"comment": "Too late"}),
    (DocumentStatus.REJECTED, "resubmit", "submitter_1", {}),
    (DocumentStatus.REJECTED, "submit-for-approval", "reviewer_1", {}),
    (DocumentStatus.REJECTED, "approve", "approver_1", {"reason": "Reverse reject"}),
    (DocumentStatus.REJECTED, "reject", "approver_1", {"reason": "Duplicate reject"}),
    (DocumentStatus.REJECTED, "comments", "approver_1", {"comment": "Post-rejection comment"}),
]


@pytest.mark.parametrize(
    "start_status,endpoint,actor_attr,payload",
    INVALID_TRANSITION_MATRIX,
    ids=[f"{s.value}->{ep}" for s, ep, _, _ in INVALID_TRANSITION_MATRIX],
)
def test_invalid_transition_is_rejected_without_side_effects(
    qa12_client,
    qa12_world: WorkflowWorld,
    start_status: DocumentStatus,
    endpoint: str,
    actor_attr: str,
    payload: dict,
) -> None:
    """Every disallowed state transition returns 409 INVALID_STATE_TRANSITION and leaves DB state unchanged."""
    doc = qa12_world.seed_document(
        status=start_status,
        assigned_reviewer_id=qa12_world.reviewer_1.id if actor_attr == "reviewer_1" else None,
        assigned_approver_id=qa12_world.approver_1.id if actor_attr == "approver_1" else None,
        revision_number=1 if start_status != DocumentStatus.EXTRACTED else 0,
    )
    actor = getattr(qa12_world, actor_attr)
    res = qa12_client.post(
        f"/api/documents/{doc.id}/{endpoint}",
        json=payload,
        headers=qa12_world.headers(actor),
    )
    assert res.status_code == 409, f"{start_status.value}->{endpoint} returned {res.status_code}: {res.text}"
    err = res.json()["error"]
    assert err["code"] == "INVALID_STATE_TRANSITION"
    assert err["details"]["current_status"] == start_status.value
    if start_status in {DocumentStatus.APPROVED, DocumentStatus.REJECTED} and endpoint in {"approve", "reject"}:
        assert err["details"]["duplicate_decision"] is True
        assert err["details"]["decision"] == start_status.value

    # Verify zero mutations, transitions, audit events, or notifications were created
    with qa12_world.fresh_session() as fresh_db:
        persisted = fresh_db.get(Document, doc.id)
        assert persisted is not None
        assert persisted.status == start_status
        assert fresh_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).count() == 0
        assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).count() == 0
        assert fresh_db.query(ReviewComment).filter(ReviewComment.document_id == doc.id).count() == 0
        assert fresh_db.query(Notification).filter(Notification.document_id == doc.id).count() == 0


class TestValidationAndFailureHandling:
    def test_missing_document_returns_404_across_workflow_and_audit_routes(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        missing_id = f"doc_missing_{uuid.uuid4().hex[:8]}"
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app_hdr = qa12_world.headers(qa12_world.approver_1)
        aud_hdr = qa12_world.headers(qa12_world.auditor)

        assert qa12_client.get(f"/api/documents/{missing_id}/workflow", headers=aud_hdr).status_code == 404
        assert qa12_client.get(f"/api/documents/{missing_id}/review", headers=aud_hdr).status_code == 404
        assert qa12_client.get(f"/api/audit/{missing_id}", headers=aud_hdr).status_code == 404
        for ep, payload, hdr in (
            ("submit", {}, sub_hdr),
            ("assign", {"auto_route": True}, rev_hdr),
            ("request-changes", {"comment": "Missing"}, rev_hdr),
            ("resubmit", {}, sub_hdr),
            ("submit-for-approval", {"auto_route": True}, rev_hdr),
            ("approve", {"reason": "Missing"}, app_hdr),
            ("reject", {"reason": "Missing"}, app_hdr),
            ("comments", {"comment": "Missing"}, rev_hdr),
        ):
            r = qa12_client.post(f"/api/documents/{missing_id}/{ep}", json=payload, headers=hdr)
            assert r.status_code == 404
            assert r.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"

    @pytest.mark.parametrize("bad_payload", [None, {}, {"comment": ""}, {"comment": "  \n\t "}])
    def test_request_changes_and_review_comment_require_non_empty_text(
        self, qa12_client, qa12_world: WorkflowWorld, bad_payload
    ) -> None:
        doc = qa12_world.seed_document(
            status=DocumentStatus.IN_REVIEW,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            revision_number=1,
        )
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)

        rc_res = qa12_client.post(f"/api/documents/{doc.id}/request-changes", json=bad_payload, headers=rev_hdr)
        assert rc_res.status_code == 422
        assert rc_res.json()["error"]["code"] == "COMMENT_REQUIRED"

        cmt_res = qa12_client.post(f"/api/documents/{doc.id}/comments", json=bad_payload, headers=rev_hdr)
        assert cmt_res.status_code == 422
        assert cmt_res.json()["error"]["code"] == "COMMENT_REQUIRED"

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(Document, doc.id).status == DocumentStatus.IN_REVIEW
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).count() == 0

    def test_ineligible_reviewer_and_approver_assignments_fail_cleanly(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        doc = qa12_world.seed_document(status=DocumentStatus.SUBMITTED, revision_number=1)
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        adm_hdr = qa12_world.headers(qa12_world.org_admin)

        # Assign without reviewer_id or auto_route -> 422 REVIEWER_REQUIRED
        no_target = qa12_client.post(f"/api/documents/{doc.id}/assign", json={}, headers=rev_hdr)
        assert no_target.status_code == 422
        assert no_target.json()["error"]["code"] == "REVIEWER_REQUIRED"

        # Assign wrong role, inactive user, inactive membership, cross-org user, or unknown ID -> 422 INELIGIBLE_REVIEWER
        for bad_reviewer in (
            qa12_world.submitter_1.id,
            qa12_world.approver_1.id,
            qa12_world.inactive_reviewer.id,
            qa12_world.inactive_mem_reviewer.id,
            qa12_world.beta_reviewer.id,
            str(uuid.uuid4()),
        ):
            r = qa12_client.post(
                f"/api/documents/{doc.id}/assign",
                json={"reviewer_id": bad_reviewer},
                headers=rev_hdr,
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "INELIGIBLE_REVIEWER"

        # Move to IN_REVIEW and try invalid approver targets -> 422 INELIGIBLE_APPROVER
        assert qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=rev_hdr,
        ).status_code == 200

        for bad_approver in (
            qa12_world.reviewer_1.id,
            qa12_world.submitter_1.id,
            qa12_world.beta_approver.id,
            str(uuid.uuid4()),
        ):
            r = qa12_client.post(
                f"/api/documents/{doc.id}/submit-for-approval",
                json={"approver_id": bad_approver},
                headers=rev_hdr,
            )
            assert r.status_code == 422
            assert r.json()["error"]["code"] == "INELIGIBLE_APPROVER"

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(Document, doc.id).status == DocumentStatus.IN_REVIEW

    def test_database_flush_failure_rolls_back_workflow_and_audit_atomically(
        self, qa12_db, qa12_world: WorkflowWorld, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If DB persistence fails mid-transition or mid-comment, no partial state/audit/comment remains."""
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED)

        def _boom(*_args, **_kwargs):
            raise RuntimeError("Simulated database flush error")

        with monkeypatch.context() as mp:
            mp.setattr(qa12_db, "flush", _boom)
            with pytest.raises(RuntimeError, match="Simulated database flush error"):
                submit_document(
                    qa12_db,
                    doc.id,
                    {"sub": qa12_world.submitter_1.id, "organization_id": qa12_world.org_alpha.id, "role": "SUBMITTER", "active": True},
                    reviewer_id=qa12_world.reviewer_1.id,
                )

        with qa12_world.fresh_session() as fresh_db:
            fresh_doc = fresh_db.get(Document, doc.id)
            assert fresh_doc is not None
            assert fresh_doc.status == DocumentStatus.EXTRACTED
            assert fresh_doc.assigned_reviewer_id is None
            assert fresh_doc.revision_number == 0
            assert fresh_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).count() == 0
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).count() == 0

        # Same atomicity check for add_review_comment
        doc_review = qa12_world.seed_document(
            status=DocumentStatus.IN_REVIEW,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            revision_number=1,
        )
        with monkeypatch.context() as mp:
            mp.setattr(qa12_db, "flush", _boom)
            with pytest.raises(RuntimeError, match="Simulated database flush error"):
                add_review_comment(
                    qa12_db,
                    doc_review.id,
                    {"sub": qa12_world.reviewer_1.id, "organization_id": qa12_world.org_alpha.id, "role": "REVIEWER", "active": True},
                    comment="Atomic comment failure",
                )

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.query(ReviewComment).filter(ReviewComment.document_id == doc_review.id).count() == 0
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc_review.id).count() == 0

    def test_notification_failure_does_not_abort_committed_workflow_transition(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Notification dispatch failures are isolated and never roll back committed workflow transitions."""
        doc = qa12_world.seed_document(status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id=qa12_world.approver_1.id, revision_number=1)
        app_hdr = qa12_world.headers(qa12_world.approver_1)

        with patch("services.notification.dispatch_workflow_notification", side_effect=RuntimeError("Notification outage")):
            res = qa12_client.post(
                f"/api/documents/{doc.id}/approve",
                json={"reason": "Approve despite notification failure"},
                headers=app_hdr,
            )

        assert res.status_code == 200
        assert res.json()["status"] == "APPROVED"

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(Document, doc.id).status == DocumentStatus.APPROVED
            assert fresh_db.query(AuditEvent).filter(
                AuditEvent.document_id == doc.id,
                AuditEvent.event_type == "DOCUMENT_APPROVED",
            ).count() == 1
            assert fresh_db.query(Notification).filter(Notification.document_id == doc.id).count() == 0

    def test_workflow_endpoints_fail_closed_with_503_when_database_unavailable(
        self, qa12_client, qa12_world: WorkflowWorld, qa12_db
    ) -> None:
        from api.auth import get_auth_db
        from main import app

        # Auth DB available, workflow DB unavailable -> 503 DATABASE_UNAVAILABLE on workflow & audit routes
        app.dependency_overrides[get_auth_db] = lambda: qa12_db
        app.dependency_overrides[get_db] = lambda: None
        try:
            hdr = qa12_world.headers(qa12_world.reviewer_1)
            res = qa12_client.get("/api/documents/workflow/review-queue", headers=hdr)
            assert res.status_code == 503
            assert res.json()["error"]["code"] == "DATABASE_UNAVAILABLE"

            audit_res = qa12_client.get("/api/audit/any-doc", headers=qa12_world.headers(qa12_world.auditor))
            assert audit_res.status_code == 503
            assert audit_res.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        finally:
            app.dependency_overrides.pop(get_auth_db, None)
