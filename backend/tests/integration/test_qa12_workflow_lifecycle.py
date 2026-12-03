"""QA-12 Integration Tests: End-to-End Document Workflow Lifecycle (Issue #135).

Covers:
- Upload -> Submit -> Assign -> Review -> Submit for Approval -> Approve (and Reject)
- Request changes -> Resubmission (single and multi-cycle revision loops)
- Auto-routing eligibility (excluding inactive users, inactive memberships, and other orgs)
- Fresh database session persistence verification for Document, DocumentTransition,
  ReviewComment, AuditEvent, and Notification records
"""
from __future__ import annotations

import io
import uuid

import pytest

from app.models.document import Document, DocumentStatus
from app.models.notification import Notification
from app.models.workflow import AuditEvent, DocumentTransition, ReviewComment
from app.schemas.extraction import ExtractedField, InvoiceExtraction
from services.classification import ClassificationResult, DocumentCategory
from tests.integration.qa12_fixtures import (
    WorkflowWorld,
    make_pdf_bytes,
    qa12_client,
    qa12_db,
    qa12_env,
    qa12_fake_supabase,
    qa12_session_factory,
    qa12_world,
)


def _stub_upload_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub only external AI classification and extraction providers for real upload tests."""
    fake_extraction = InvoiceExtraction(
        invoice_number=ExtractedField.present("INV-2026-88", confidence=0.96),
        supplier_name=ExtractedField.present("Acme Supplies", confidence=0.94),
        total_amount=ExtractedField.present(450.0, confidence=0.97),
    )
    monkeypatch.setattr(
        "services.upload.classify_document",
        lambda _text: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.95),
    )
    monkeypatch.setattr("services.upload.extract_structured_fields", lambda _text, _cat: fake_extraction)


class TestSuccessfulApprovalAndRejectionPaths:
    def test_full_upload_submit_assign_review_approve_lifecycle(
        self, qa12_client, qa12_world: WorkflowWorld, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """End-to-end approval path from real document upload through final APPROVED state."""
        _stub_upload_ai(monkeypatch)
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)
        app2_hdr = qa12_world.headers(qa12_world.approver_2)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        # 1. Upload document via real intake API
        upload_res = qa12_client.post(
            "/api/documents",
            files={"file": ("acme_invoice.pdf", io.BytesIO(make_pdf_bytes("Invoice INV-2026-88 Acme $450")), "application/pdf")},
            headers=sub_hdr,
        )
        assert upload_res.status_code == 201, upload_res.text
        doc_id = upload_res.json()["document_id"]
        assert upload_res.json()["status"] == "EXTRACTED"

        # 2. Submit for review (unassigned -> SUBMITTED queue)
        submit_res = qa12_client.post(
            f"/api/documents/{doc_id}/submit",
            json={"comment": "Ready for Q4 invoice review"},
            headers=sub_hdr,
        )
        assert submit_res.status_code == 200, submit_res.text
        submit_body = submit_res.json()
        assert submit_body["document_id"] == doc_id
        assert submit_body["organization_id"] == qa12_world.org_alpha.id
        assert submit_body["status"] == "SUBMITTED"
        assert submit_body["revision_number"] == 1
        assert submit_body["assigned_reviewer_id"] is None
        assert submit_body["last_transition"]["action"] == "SUBMIT"
        assert submit_body["audit_event"]["event_type"] == "DOCUMENT_SUBMITTED"

        # Verify committed in a fresh DB session
        with qa12_world.fresh_session() as fresh_db:
            persisted = fresh_db.get(Document, doc_id)
            assert persisted is not None
            assert persisted.status == DocumentStatus.SUBMITTED
            assert persisted.revision_number == 1

        # 3. Eligible reviewer claims document from queue -> IN_REVIEW
        rq_before = qa12_client.get("/api/documents/workflow/review-queue", headers=rev1_hdr)
        assert rq_before.status_code == 200
        assert doc_id in {item["document_id"] for item in rq_before.json()["items"]}

        assign_res = qa12_client.post(
            f"/api/documents/{doc_id}/assign",
            json={"reviewer_id": qa12_world.reviewer_1.id, "comment": "Claimed by Bob Reviewer"},
            headers=rev1_hdr,
        )
        assert assign_res.status_code == 200, assign_res.text
        assign_body = assign_res.json()
        assert assign_body["status"] == "IN_REVIEW"
        assert assign_body["assigned_reviewer_id"] == qa12_world.reviewer_1.id
        assert assign_body["last_transition"]["action"] == "ASSIGN_REVIEWER"
        assert assign_body["audit_event"]["event_type"] == "REVIEWER_ASSIGNED"

        # Reviewer 2 must NOT see Reviewer 1's assigned document in their review queue
        rq_rev2 = qa12_client.get("/api/documents/workflow/review-queue", headers=rev2_hdr)
        assert rq_rev2.status_code == 200
        assert doc_id not in {item["document_id"] for item in rq_rev2.json()["items"]}

        # 4. Reviewer inspects review detail and adds a review comment
        detail_res = qa12_client.get(f"/api/documents/{doc_id}/review", headers=rev1_hdr)
        assert detail_res.status_code == 200
        assert detail_res.json()["document"]["status"] == "IN_REVIEW"
        assert len(detail_res.json()["extractions"]) >= 1

        comment_res = qa12_client.post(
            f"/api/documents/{doc_id}/comments",
            json={"comment": "Line items and PO total verified."},
            headers=rev1_hdr,
        )
        assert comment_res.status_code == 201, comment_res.text
        assert comment_res.json()["author_id"] == qa12_world.reviewer_1.id
        assert comment_res.json()["revision_number"] == 1

        # 5. Reviewer forwards document for human approval -> PENDING_APPROVAL
        sfa_res = qa12_client.post(
            f"/api/documents/{doc_id}/submit-for-approval",
            json={"approver_id": qa12_world.approver_1.id, "comment": "Verified, ready for sign-off"},
            headers=rev1_hdr,
        )
        assert sfa_res.status_code == 200, sfa_res.text
        sfa_body = sfa_res.json()
        assert sfa_body["status"] == "PENDING_APPROVAL"
        assert sfa_body["assigned_approver_id"] == qa12_world.approver_1.id
        assert sfa_body["last_transition"]["action"] == "SUBMIT_FOR_APPROVAL"
        assert sfa_body["audit_event"]["event_type"] == "SUBMITTED_FOR_APPROVAL"

        # Approval queue shows document to approver_1 and hides it from approver_2
        aq_app1 = qa12_client.get("/api/documents/workflow/approval-queue", headers=app1_hdr)
        assert aq_app1.status_code == 200
        assert doc_id in {item["document_id"] for item in aq_app1.json()["items"]}

        aq_app2 = qa12_client.get("/api/documents/workflow/approval-queue", headers=app2_hdr)
        assert aq_app2.status_code == 200
        assert doc_id not in {item["document_id"] for item in aq_app2.json()["items"]}

        # 6. Assigned approver approves -> APPROVED
        approve_res = qa12_client.post(
            f"/api/documents/{doc_id}/approve",
            json={"reason": "Matches approved Q4 budget"},
            headers=app1_hdr,
        )
        assert approve_res.status_code == 200, approve_res.text
        final_body = approve_res.json()
        assert final_body["status"] == "APPROVED"
        assert final_body["decision"] == "APPROVED"
        assert final_body["last_decision_by"] == qa12_world.approver_1.id
        assert final_body["last_decision_at"] is not None
        assert final_body["last_decision_comment"] == "Matches approved Q4 budget"
        assert final_body["audit_event"]["event_type"] == "DOCUMENT_APPROVED"
        assert final_body["audit_event"]["actor_id"] == qa12_world.approver_1.id

        # 7. Verify fresh DB session persistence across all tables & removal from queues
        aq_after = qa12_client.get("/api/documents/workflow/approval-queue", headers=app1_hdr)
        assert doc_id not in {item["document_id"] for item in aq_after.json()["items"]}

        wf_get = qa12_client.get(f"/api/documents/{doc_id}/workflow", headers=sub_hdr)
        assert wf_get.status_code == 200
        assert wf_get.json()["status"] == "APPROVED"
        assert [t["action"] for t in wf_get.json()["history"]] == [
            "SUBMIT",
            "ASSIGN_REVIEWER",
            "SUBMIT_FOR_APPROVAL",
            "APPROVE",
        ]

        audit_get = qa12_client.get(f"/api/audit/{doc_id}", headers=aud_hdr)
        assert audit_get.status_code == 200
        assert [e["event_type"] for e in audit_get.json()["events"]] == [
            "DOCUMENT_UPLOADED",
            "DOCUMENT_CLASSIFIED",
            "EXTRACTION_COMPLETED",
            "DOCUMENT_SUBMITTED",
            "REVIEWER_ASSIGNED",
            "REVIEW_COMMENT_ADDED",
            "SUBMITTED_FOR_APPROVAL",
            "DOCUMENT_APPROVED",
        ]

        with qa12_world.fresh_session() as fresh_db:
            persisted = fresh_db.get(Document, doc_id)
            assert persisted is not None
            assert persisted.status == DocumentStatus.APPROVED
            assert persisted.organization_id == qa12_world.org_alpha.id
            assert persisted.assigned_reviewer_id == qa12_world.reviewer_1.id
            assert persisted.assigned_approver_id == qa12_world.approver_1.id
            assert persisted.last_decision_by == qa12_world.approver_1.id
            assert persisted.last_decision_comment == "Matches approved Q4 budget"
            assert fresh_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc_id).count() == 4
            assert fresh_db.query(ReviewComment).filter(ReviewComment.document_id == doc_id).count() == 1
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc_id).count() == 8
            # Notifications: approver received APPROVAL_REQUESTED; submitter received APPROVED
            app_notifs = fresh_db.query(Notification).filter(
                Notification.recipient_user_id == qa12_world.approver_1.id,
                Notification.document_id == doc_id,
            ).all()
            sub_notifs = fresh_db.query(Notification).filter(
                Notification.recipient_user_id == qa12_world.submitter_1.id,
                Notification.document_id == doc_id,
            ).all()
            assert [n.notification_type for n in app_notifs] == ["APPROVAL_REQUESTED"]
            assert [n.notification_type for n in sub_notifs] == ["APPROVED"]

    def test_full_submit_direct_route_and_reject_lifecycle(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """End-to-end rejection path with direct reviewer routing and auto-routed approver."""
        doc = qa12_world.seed_document(status=DocumentStatus.CLASSIFIED, filename="suspect_claim.pdf")
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app_hdr = qa12_world.headers(qa12_world.approver_1)

        # Submit directly to reviewer_1 -> skips SUBMITTED, enters IN_REVIEW
        sub_res = qa12_client.post(
            f"/api/documents/{doc.id}/submit",
            json={"reviewer_id": qa12_world.reviewer_1.id, "comment": "Direct submission"},
            headers=sub_hdr,
        )
        assert sub_res.status_code == 200
        assert sub_res.json()["status"] == "IN_REVIEW"
        assert sub_res.json()["assigned_reviewer_id"] == qa12_world.reviewer_1.id

        # Submit for approval with auto_route=True
        sfa_res = qa12_client.post(
            f"/api/documents/{doc.id}/submit-for-approval",
            json={"auto_route": True, "comment": "Flagged for policy violation"},
            headers=rev_hdr,
        )
        assert sfa_res.status_code == 200
        assigned_approver = sfa_res.json()["assigned_approver_id"]
        assert assigned_approver in {qa12_world.approver_1.id, qa12_world.approver_2.id}

        # Assigned approver rejects with reason
        decider_hdr = app_hdr if assigned_approver == qa12_world.approver_1.id else qa12_world.headers(qa12_world.approver_2)
        rej_res = qa12_client.post(
            f"/api/documents/{doc.id}/reject",
            json={"reason": "Exceeds quarterly vendor cap without VP waiver"},
            headers=decider_hdr,
        )
        assert rej_res.status_code == 200, rej_res.text
        rej_body = rej_res.json()
        assert rej_body["status"] == "REJECTED"
        assert rej_body["decision"] == "REJECTED"
        assert rej_body["last_decision_by"] == assigned_approver
        assert rej_body["last_decision_comment"] == "Exceeds quarterly vendor cap without VP waiver"
        assert rej_body["audit_event"]["event_type"] == "DOCUMENT_REJECTED"

        with qa12_world.fresh_session() as fresh_db:
            persisted = fresh_db.get(Document, doc.id)
            assert persisted is not None
            assert persisted.status == DocumentStatus.REJECTED
            assert persisted.last_decision_by == assigned_approver
            transitions = (
                fresh_db.query(DocumentTransition)
                .filter(DocumentTransition.document_id == doc.id)
                .order_by(DocumentTransition.created_at.asc(), DocumentTransition.id.asc())
                .all()
            )
            assert [t.action for t in transitions] == ["SUBMIT", "SUBMIT_FOR_APPROVAL", "REJECT"]
            sub_notifs = fresh_db.query(Notification).filter(
                Notification.recipient_user_id == qa12_world.submitter_1.id,
                Notification.document_id == doc.id,
            ).all()
            assert [n.notification_type for n in sub_notifs] == ["REJECTED"]
            assert "VP waiver" in (sub_notifs[0].body or "")


class TestRequestChangesAndResubmissionLifecycle:
    def test_multi_cycle_request_changes_and_resubmission_preserves_history(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Multi-round revision cycle: IN_REVIEW -> CHANGES_REQUESTED -> RESUBMIT -> PENDING_APPROVAL -> CHANGES_REQUESTED -> RESUBMIT -> APPROVED."""
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED, filename="vendor_contract.pdf")
        sub1_hdr = qa12_world.headers(qa12_world.submitter_1)
        sub2_hdr = qa12_world.headers(qa12_world.submitter_2)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)

        # Cycle 1: Submit -> Assign rev1 -> Comment -> Request changes
        assert qa12_client.post(f"/api/documents/{doc.id}/submit", json={}, headers=sub1_hdr).status_code == 200
        assert qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=rev1_hdr,
        ).status_code == 200
        assert qa12_client.post(
            f"/api/documents/{doc.id}/comments",
            json={"comment": "Cycle 1 review note: checking tax ID."},
            headers=rev1_hdr,
        ).status_code == 201

        rc1 = qa12_client.post(
            f"/api/documents/{doc.id}/request-changes",
            json={"comment": "Missing W-9 tax ID on page 2."},
            headers=rev1_hdr,
        )
        assert rc1.status_code == 200
        assert rc1.json()["status"] == "CHANGES_REQUESTED"
        assert rc1.json()["last_decision_by"] == qa12_world.reviewer_1.id
        assert rc1.json()["last_decision_comment"] == "Missing W-9 tax ID on page 2."

        # Unauthorized submitter_2 and reviewer_1 cannot resubmit submitter_1's document
        assert qa12_client.post(f"/api/documents/{doc.id}/resubmit", json={}, headers=sub2_hdr).status_code == 403
        assert qa12_client.post(f"/api/documents/{doc.id}/resubmit", json={}, headers=rev1_hdr).status_code == 403

        # Submitter 1 resubmits -> returns to IN_REVIEW with prior reviewer preserved & revision=2
        resub1 = qa12_client.post(
            f"/api/documents/{doc.id}/resubmit",
            json={"comment": "Added W-9 tax ID to page 2."},
            headers=sub1_hdr,
        )
        assert resub1.status_code == 200, resub1.text
        assert resub1.json()["status"] == "IN_REVIEW"
        assert resub1.json()["revision_number"] == 2
        assert resub1.json()["assigned_reviewer_id"] == qa12_world.reviewer_1.id

        # Cycle 2: Reviewer 1 hands off to Reviewer 2 -> Reviewer 2 comments -> Submits for approval -> Approver 1 requests changes
        reassign = qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_2.id, "comment": "Escalating to second reviewer"},
            headers=rev1_hdr,
        )
        assert reassign.status_code == 200
        assert reassign.json()["assigned_reviewer_id"] == qa12_world.reviewer_2.id
        assert reassign.json()["last_transition"]["action"] == "REASSIGN_REVIEWER"

        assert qa12_client.post(
            f"/api/documents/{doc.id}/comments",
            json={"comment": "Cycle 2 review note: W-9 looks complete."},
            headers=rev2_hdr,
        ).status_code == 201

        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit-for-approval",
            json={"approver_id": qa12_world.approver_1.id},
            headers=rev2_hdr,
        ).status_code == 200

        # Approver 1 returns document for final signature clarification from PENDING_APPROVAL
        rc2 = qa12_client.post(
            f"/api/documents/{doc.id}/request-changes",
            json={"comment": "Need CFO countersignature on addendum."},
            headers=app1_hdr,
        )
        assert rc2.status_code == 200
        assert rc2.json()["status"] == "CHANGES_REQUESTED"
        assert rc2.json()["assigned_approver_id"] is None  # Cleared when bounced back from PENDING_APPROVAL

        # Submitter 1 resubmits for Cycle 3 -> revision=3, preserved reviewer_2
        resub2 = qa12_client.post(
            f"/api/documents/{doc.id}/resubmit",
            json={"comment": "Attached CFO countersigned addendum."},
            headers=sub1_hdr,
        )
        assert resub2.status_code == 200
        assert resub2.json()["status"] == "IN_REVIEW"
        assert resub2.json()["revision_number"] == 3
        assert resub2.json()["assigned_reviewer_id"] == qa12_world.reviewer_2.id

        # Reviewer 2 forwards for approval -> Approver 1 approves
        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit-for-approval",
            json={"approver_id": qa12_world.approver_1.id},
            headers=rev2_hdr,
        ).status_code == 200
        final_res = qa12_client.post(
            f"/api/documents/{doc.id}/approve",
            json={"reason": "All revisions and CFO signature verified."},
            headers=app1_hdr,
        )
        assert final_res.status_code == 200
        assert final_res.json()["status"] == "APPROVED"

        # Verify ALL earlier transitions, comments, and audit events are intact in fresh DB session
        expected_actions = [
            "SUBMIT",
            "ASSIGN_REVIEWER",
            "REQUEST_CHANGES",
            "RESUBMIT",
            "REASSIGN_REVIEWER",
            "SUBMIT_FOR_APPROVAL",
            "REQUEST_CHANGES",
            "RESUBMIT",
            "SUBMIT_FOR_APPROVAL",
            "APPROVE",
        ]
        assert [h["action"] for h in final_res.json()["history"]] == expected_actions

        review_detail = qa12_client.get(f"/api/documents/{doc.id}/review", headers=sub1_hdr)
        assert review_detail.status_code == 200
        comments = [c["comment"] for c in review_detail.json()["comments"]]
        assert comments == [
            "Cycle 1 review note: checking tax ID.",
            "Cycle 2 review note: W-9 looks complete.",
        ]

        with qa12_world.fresh_session() as fresh_db:
            persisted_doc = fresh_db.get(Document, doc.id)
            assert persisted_doc is not None
            assert persisted_doc.status == DocumentStatus.APPROVED
            assert persisted_doc.revision_number == 3
            assert fresh_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).count() == 10
            assert fresh_db.query(ReviewComment).filter(ReviewComment.document_id == doc.id).count() == 2
            assert fresh_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).count() == 12

    def test_auto_route_never_selects_inactive_or_foreign_reviewers(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Eligible reviewer listing and auto-routing strictly select active same-org REVIEWER members."""
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev_list_res = qa12_client.get("/api/documents/workflow/reviewers", headers=sub_hdr)
        assert rev_list_res.status_code == 200
        listed_ids = {r["user_id"] for r in rev_list_res.json()}
        assert listed_ids == {qa12_world.reviewer_1.id, qa12_world.reviewer_2.id}
        assert qa12_world.inactive_reviewer.id not in listed_ids
        assert qa12_world.inactive_mem_reviewer.id not in listed_ids
        assert qa12_world.beta_reviewer.id not in listed_ids

        doc = qa12_world.seed_document(status=DocumentStatus.UPLOADED)
        sub_res = qa12_client.post(f"/api/documents/{doc.id}/submit", json={"auto_route": True}, headers=sub_hdr)
        assert sub_res.status_code == 200
        assert sub_res.json()["status"] == "IN_REVIEW"
        assert sub_res.json()["assigned_reviewer_id"] in {qa12_world.reviewer_1.id, qa12_world.reviewer_2.id}
