"""QA-12 Integration Tests: Audit Event Creation, Ordering, Preservation & Immutability (Issue #135).

Covers:
- Audit events generated across submission, assignment, reassignment, review comment,
  request-changes, resubmission, submit-for-approval, approval, and rejection
- Chronological ordering via sequence_no & created_at even under shared timestamps
- History preservation across multi-cycle resubmission (event IDs, transitions, comments)
- Fresh database session durability
- Append-only immutability (API 405 and ORM AuditImmutabilityError) and secret redaction
"""
from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.models.document import DocumentStatus
from app.models.workflow import AuditEvent, AuditImmutabilityError, DocumentTransition, ReviewComment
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
    fake_extraction = InvoiceExtraction(
        invoice_number=ExtractedField.present("INV-AUDIT-99", confidence=0.98),
        supplier_name=ExtractedField.present("Audit Vendor", confidence=0.95),
        total_amount=ExtractedField.present(320.0, confidence=0.97),
    )
    monkeypatch.setattr(
        "services.upload.classify_document",
        lambda _text: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.96),
    )
    monkeypatch.setattr("services.upload.extract_structured_fields", lambda _text, _cat: fake_extraction)


class TestAuditCreationAndOrdering:
    def test_full_lifecycle_audit_events_and_chronological_sequence_ordering(
        self, qa12_client, qa12_world: WorkflowWorld, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Verify every processing & workflow action writes a properly ordered AuditEvent."""
        _stub_upload_ai(monkeypatch)
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        # 1. Upload
        up = qa12_client.post(
            "/api/documents",
            files={"file": ("audit_invoice.pdf", io.BytesIO(make_pdf_bytes("Invoice INV-AUDIT-99")), "application/pdf")},
            headers=sub_hdr,
        )
        assert up.status_code == 201
        doc_id = up.json()["document_id"]

        # Freeze workflow clock after upload to test sequence_no tie-breaking when workflow timestamps are identical
        fixed_now = datetime.now(timezone.utc) + timedelta(seconds=10)
        monkeypatch.setattr("services.workflow._utc_now", lambda: fixed_now)

        # 2. Submit -> Assign -> Comment -> Request Changes -> Resubmit -> Reassign -> Submit for Approval -> Approve
        assert qa12_client.post(f"/api/documents/{doc_id}/submit", json={"comment": "Initial"}, headers=sub_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/assign", json={"reviewer_id": qa12_world.reviewer_1.id}, headers=rev1_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/comments", json={"comment": "Checking invoice"}, headers=rev1_hdr).status_code == 201
        assert qa12_client.post(f"/api/documents/{doc_id}/request-changes", json={"comment": "Need date"}, headers=rev1_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/resubmit", json={"comment": "Date added"}, headers=sub_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/assign", json={"reviewer_id": qa12_world.reviewer_2.id}, headers=rev1_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/submit-for-approval", json={"approver_id": qa12_world.approver_1.id}, headers=rev2_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc_id}/approve", json={"reason": "Budget OK"}, headers=app1_hdr).status_code == 200

        # Query audit endpoint as the document owner
        audit_res = qa12_client.get(f"/api/audit/{doc_id}", headers=aud_hdr)
        assert audit_res.status_code == 200
        body = audit_res.json()
        assert body["document_id"] == doc_id
        assert body["organization_id"] == qa12_world.org_alpha.id
        assert body["status"] == "APPROVED"

        events = body["events"]
        assert [e["event_type"] for e in events] == [
            "DOCUMENT_UPLOADED",
            "DOCUMENT_CLASSIFIED",
            "EXTRACTION_COMPLETED",
            "DOCUMENT_SUBMITTED",
            "REVIEWER_ASSIGNED",
            "REVIEW_COMMENT_ADDED",
            "CHANGES_REQUESTED",
            "DOCUMENT_RESUBMITTED",
            "REVIEWER_REASSIGNED",
            "SUBMITTED_FOR_APPROVAL",
            "DOCUMENT_APPROVED",
        ]

        # Sequence numbers must be strictly increasing even when timestamps match
        seqs = [e["sequence_no"] for e in events]
        assert seqs == sorted(seqs)
        assert len(set(seqs)) == len(seqs)

        # Verify field accuracy on key workflow events
        submitted_evt = events[3]
        assert submitted_evt["actor_id"] == qa12_world.submitter_1.id
        assert submitted_evt["actor_type"] == "USER"
        assert submitted_evt["actor_role"] == "SUBMITTER"
        assert submitted_evt["from_status"] == "EXTRACTED"
        assert submitted_evt["to_status"] == "SUBMITTED"
        assert submitted_evt["decision"] is None

        rc_evt = events[6]
        assert rc_evt["actor_id"] == qa12_world.reviewer_1.id
        assert rc_evt["from_status"] == "IN_REVIEW"
        assert rc_evt["to_status"] == "CHANGES_REQUESTED"
        assert rc_evt["decision"] == "CHANGES_REQUESTED"
        assert rc_evt["reason"] == "Need date"

        approve_evt = events[10]
        assert approve_evt["actor_id"] == qa12_world.approver_1.id
        assert approve_evt["actor_role"] == "APPROVER"
        assert approve_evt["from_status"] == "PENDING_APPROVAL"
        assert approve_evt["to_status"] == "APPROVED"
        assert approve_evt["decision"] == "APPROVED"
        assert approve_evt["reason"] == "Budget OK"

        # Verify fresh DB session contains identical persisted audit rows
        with qa12_world.fresh_session() as fresh_db:
            db_events = (
                fresh_db.query(AuditEvent)
                .filter(AuditEvent.document_id == doc_id)
                .order_by(AuditEvent.created_at.asc(), AuditEvent.sequence_no.asc(), AuditEvent.id.asc())
                .all()
            )
            assert [e.id for e in db_events] == [e["id"] for e in events]

    def test_rejection_creates_accurate_audit_event_and_blocks_subsequent_false_events(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Rejection records DOCUMENT_REJECTED; later invalid attempts add no audit events."""
        doc = qa12_world.seed_document(
            status=DocumentStatus.PENDING_APPROVAL,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            assigned_approver_id=qa12_world.approver_1.id,
            revision_number=1,
        )
        app1_hdr = qa12_world.headers(qa12_world.approver_1)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        # Unauthorized approve attempt by reviewer -> 403, no audit event
        assert qa12_client.post(f"/api/documents/{doc.id}/approve", json={"reason": "Unauthorized"}, headers=rev1_hdr).status_code == 403

        # Valid rejection by approver -> 200
        rej = qa12_client.post(
            f"/api/documents/{doc.id}/reject",
            json={"reason": "Unapproved vendor"},
            headers=app1_hdr,
        )
        assert rej.status_code == 200

        # Invalid duplicate approve & comment after terminal rejection -> 409, no audit event
        assert qa12_client.post(f"/api/documents/{doc.id}/approve", json={"reason": "Override"}, headers=app1_hdr).status_code == 409
        assert qa12_client.post(f"/api/documents/{doc.id}/comments", json={"comment": "Post-reject"}, headers=app1_hdr).status_code == 409

        audit_res = qa12_client.get(f"/api/audit/{doc.id}", headers=aud_hdr)
        assert audit_res.status_code == 200
        events = audit_res.json()["events"]
        assert len(events) == 1
        assert events[0]["event_type"] == "DOCUMENT_REJECTED"
        assert events[0]["decision"] == "REJECTED"
        assert events[0]["reason"] == "Unapproved vendor"
        assert events[0]["from_status"] == "PENDING_APPROVAL"
        assert events[0]["to_status"] == "REJECTED"


class TestAuditHistoryPreservationOnResubmission:
    def test_resubmission_preserves_prior_event_ids_transitions_and_comments(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Capture full history at CHANGES_REQUESTED, resubmit, re-review, decide, and verify zero history loss."""
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED)
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app_hdr = qa12_world.headers(qa12_world.approver_1)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        # Step 1: Submit -> Assign -> Comment -> Request Changes
        assert qa12_client.post(f"/api/documents/{doc.id}/submit", json={"comment": "First submission"}, headers=sub_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc.id}/assign", json={"reviewer_id": qa12_world.reviewer_1.id}, headers=rev_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc.id}/comments", json={"comment": "Initial review comment"}, headers=rev_hdr).status_code == 201
        assert qa12_client.post(f"/api/documents/{doc.id}/request-changes", json={"comment": "Fix total"}, headers=rev_hdr).status_code == 200

        # Capture snapshot before resubmission
        snapshot_audit = qa12_client.get(f"/api/audit/{doc.id}", headers=aud_hdr).json()["events"]
        snapshot_review = qa12_client.get(f"/api/documents/{doc.id}/review", headers=aud_hdr).json()
        assert len(snapshot_audit) == 4
        assert len(snapshot_review["history"]) == 3
        assert len(snapshot_review["comments"]) == 1

        captured_event_tuples = [
            (e["id"], e["event_type"], e["actor_id"], e["from_status"], e["to_status"], e["decision"], e["reason"], e["sequence_no"])
            for e in snapshot_audit
        ]
        captured_transition_ids = [t["id"] for t in snapshot_review["history"]]
        captured_comment_ids = [c["id"] for c in snapshot_review["comments"]]

        # Step 2: Resubmit -> Comment -> Submit for approval -> Approve
        assert qa12_client.post(f"/api/documents/{doc.id}/resubmit", json={"comment": "Fixed total"}, headers=sub_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc.id}/comments", json={"comment": "Re-review verified"}, headers=rev_hdr).status_code == 201
        assert qa12_client.post(f"/api/documents/{doc.id}/submit-for-approval", json={"approver_id": qa12_world.approver_1.id}, headers=rev_hdr).status_code == 200
        assert qa12_client.post(f"/api/documents/{doc.id}/approve", json={"reason": "Final approval"}, headers=app_hdr).status_code == 200

        # Step 3: Verify via fresh DB session and API that ALL earlier records are preserved verbatim
        with qa12_world.fresh_session() as fresh_db:
            db_events = (
                fresh_db.query(AuditEvent)
                .filter(AuditEvent.document_id == doc.id)
                .order_by(AuditEvent.created_at.asc(), AuditEvent.sequence_no.asc(), AuditEvent.id.asc())
                .all()
            )
            assert len(db_events) == 8
            prefix_tuples = [
                (e.id, e.event_type, e.actor_id, e.from_status, e.to_status, e.decision, e.reason, e.sequence_no)
                for e in db_events[:4]
            ]
            assert prefix_tuples == captured_event_tuples
            assert [e.event_type for e in db_events[4:]] == [
                "DOCUMENT_RESUBMITTED",
                "REVIEW_COMMENT_ADDED",
                "SUBMITTED_FOR_APPROVAL",
                "DOCUMENT_APPROVED",
            ]
            assert all(e.sequence_no > captured_event_tuples[-1][7] for e in db_events[4:])
            assert all(e.organization_id == qa12_world.org_alpha.id for e in db_events)

            db_transitions = (
                fresh_db.query(DocumentTransition)
                .filter(DocumentTransition.document_id == doc.id)
                .order_by(DocumentTransition.created_at.asc(), DocumentTransition.id.asc())
                .all()
            )
            assert [t.id for t in db_transitions[:3]] == captured_transition_ids

            db_comments = (
                fresh_db.query(ReviewComment)
                .filter(ReviewComment.document_id == doc.id)
                .order_by(ReviewComment.created_at.asc(), ReviewComment.id.asc())
                .all()
            )
            assert [c.id for c in db_comments[:1]] == captured_comment_ids
            assert [c.comment for c in db_comments] == ["Initial review comment", "Re-review verified"]


class TestAuditImmutabilityAndSanitization:
    def test_audit_records_are_immutable_via_api_and_orm(
        self, qa12_client, qa12_world: WorkflowWorld, qa12_db
    ) -> None:
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED)
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        assert qa12_client.post(f"/api/documents/{doc.id}/submit", json={"comment": "Immutable check"}, headers=sub_hdr).status_code == 200

        # HTTP mutation methods on /api/audit/{doc_id} are disallowed (405)
        assert qa12_client.put(f"/api/audit/{doc.id}", json={"reason": "tamper"}, headers=aud_hdr).status_code == 405
        assert qa12_client.patch(f"/api/audit/{doc.id}", json={"reason": "tamper"}, headers=aud_hdr).status_code == 405
        assert qa12_client.delete(f"/api/audit/{doc.id}", headers=aud_hdr).status_code == 405

        # Direct ORM mutation & deletion raise AuditImmutabilityError
        evt = qa12_db.query(AuditEvent).filter(AuditEvent.document_id == doc.id).first()
        assert evt is not None
        evt.reason = "Tampered by SQLAlchemy"
        with pytest.raises(AuditImmutabilityError):
            qa12_db.flush()
        qa12_db.rollback()

        trans = qa12_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).first()
        assert trans is not None
        qa12_db.delete(trans)
        with pytest.raises(AuditImmutabilityError):
            qa12_db.flush()
        qa12_db.rollback()

        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(AuditEvent, evt.id).reason == "Immutable check"
            assert fresh_db.get(DocumentTransition, trans.id) is not None

    def test_workflow_audit_redacts_secret_tokens_in_comments_and_reasons(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        doc = qa12_world.seed_document(
            status=DocumentStatus.IN_REVIEW,
            assigned_reviewer_id=qa12_world.reviewer_1.id,
            revision_number=1,
        )
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        aud_hdr = qa12_world.headers(qa12_world.submitter_1)

        res = qa12_client.post(
            f"/api/documents/{doc.id}/request-changes",
            json={"comment": "Rejected because Bearer super-secret-jwt-value and sk-1234567890abcdef leaked"},
            headers=rev_hdr,
        )
        assert res.status_code == 200

        events = qa12_client.get(f"/api/audit/{doc.id}", headers=aud_hdr).json()["events"]
        assert len(events) == 1
        assert "super-secret-jwt-value" not in (events[0]["reason"] or "")
        assert "sk-1234567890abcdef" not in (events[0]["reason"] or "")
        assert "[REDACTED]" in (events[0]["reason"] or "")
        assert "ocr_text" not in json.dumps(events[0]["details"])
