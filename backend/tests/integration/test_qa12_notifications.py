"""QA-12 Integration Tests: Workflow Notification Ownership & Idempotency (Issue #135).

Covers:
- Real HTTP workflow actions generating notifications for exact intended recipients:
  - SUBMIT / ASSIGN / REASSIGN -> ASSIGNED to target reviewer (not self, not other reviewers)
  - REQUEST_CHANGES -> CHANGES_REQUESTED to document submitter
  - RESUBMIT -> RESUBMITTED to assigned reviewer
  - SUBMIT_FOR_APPROVAL -> APPROVAL_REQUESTED to target approver
  - APPROVE / REJECT -> APPROVED / REJECTED to document submitter
- Strict recipient + organization isolation across /api/notifications* endpoints
- Marking single / all notifications read and fresh-session DB persistence
- Idempotency key deduplication on retries
- Rejection/invalid/unauthorized workflow actions generate zero notifications
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.models.document import DocumentStatus
from app.models.membership import Membership, MembershipRole
from app.models.notification import Notification
from app.models.workflow import DocumentTransition, WorkflowAction
from services.notification import dispatch_workflow_notification, notify
from tests.integration.qa12_fixtures import (
    WorkflowWorld,
    qa12_client,
    qa12_db,
    qa12_env,
    qa12_fake_supabase,
    qa12_session_factory,
    qa12_world,
)


class TestWorkflowNotificationRouting:
    def test_full_workflow_cycle_delivers_notifications_to_correct_recipients(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Every workflow stage routes notifications strictly to the intended recipient."""
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED, filename="q4_travel.pdf")

        sub1_hdr = qa12_world.headers(qa12_world.submitter_1)
        sub2_hdr = qa12_world.headers(qa12_world.submitter_2)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)
        app2_hdr = qa12_world.headers(qa12_world.approver_2)

        # 1. Submitter 1 submits directly to Reviewer 1 -> Reviewer 1 gets ASSIGNED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=sub1_hdr,
        ).status_code == 200

        rev1_notifs = qa12_client.get("/api/notifications", headers=rev1_hdr).json()
        assert rev1_notifs["total"] == 1
        assert rev1_notifs["unread_count"] == 1
        assert rev1_notifs["items"][0]["notification_type"] == "ASSIGNED"
        assert rev1_notifs["items"][0]["document_id"] == doc.id
        # Other actors got nothing
        assert qa12_client.get("/api/notifications", headers=rev2_hdr).json()["total"] == 0
        assert qa12_client.get("/api/notifications", headers=sub1_hdr).json()["total"] == 0

        # 2. Reviewer 1 requests changes -> Submitter 1 gets CHANGES_REQUESTED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/request-changes",
            json={"comment": "Attach hotel receipt."},
            headers=rev1_hdr,
        ).status_code == 200

        sub1_notifs = qa12_client.get("/api/notifications", headers=sub1_hdr).json()
        assert sub1_notifs["total"] == 1
        assert sub1_notifs["items"][0]["notification_type"] == "CHANGES_REQUESTED"
        assert "hotel receipt" in (sub1_notifs["items"][0]["body"] or "")
        assert qa12_client.get("/api/notifications", headers=sub2_hdr).json()["total"] == 0

        # 3. Submitter 1 resubmits -> Reviewer 1 gets RESUBMITTED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/resubmit",
            json={"comment": "Hotel receipt attached."},
            headers=sub1_hdr,
        ).status_code == 200

        rev1_after_resub = qa12_client.get("/api/notifications", headers=rev1_hdr).json()
        assert rev1_after_resub["total"] == 2
        assert {item["notification_type"] for item in rev1_after_resub["items"]} == {"ASSIGNED", "RESUBMITTED"}

        # 4. Reviewer 1 hands off to Reviewer 2 -> Reviewer 2 gets ASSIGNED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_2.id},
            headers=rev1_hdr,
        ).status_code == 200

        rev2_notifs = qa12_client.get("/api/notifications", headers=rev2_hdr).json()
        assert rev2_notifs["total"] == 1
        assert rev2_notifs["items"][0]["notification_type"] == "ASSIGNED"

        # 5. Reviewer 2 submits for approval to Approver 1 -> Approver 1 gets APPROVAL_REQUESTED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit-for-approval",
            json={"approver_id": qa12_world.approver_1.id},
            headers=rev2_hdr,
        ).status_code == 200

        app1_notifs = qa12_client.get("/api/notifications", headers=app1_hdr).json()
        assert app1_notifs["total"] == 1
        assert app1_notifs["items"][0]["notification_type"] == "APPROVAL_REQUESTED"
        assert qa12_client.get("/api/notifications", headers=app2_hdr).json()["total"] == 0

        # 6. Approver 1 approves -> Submitter 1 gets APPROVED
        assert qa12_client.post(
            f"/api/documents/{doc.id}/approve",
            json={"reason": "Compliant with travel policy."},
            headers=app1_hdr,
        ).status_code == 200

        sub1_final = qa12_client.get("/api/notifications", headers=sub1_hdr).json()
        assert sub1_final["total"] == 2
        assert {item["notification_type"] for item in sub1_final["items"]} == {"CHANGES_REQUESTED", "APPROVED"}
        assert qa12_client.get("/api/notifications", headers=sub2_hdr).json()["total"] == 0

    def test_rejection_delivers_rejected_notification_and_self_claim_skips_self_notify(
        self, qa12_client, qa12_world: WorkflowWorld
    ) -> None:
        """Self-assignment skips self-notification; rejection delivers REJECTED to submitter."""
        doc = qa12_world.seed_document(status=DocumentStatus.SUBMITTED, revision_number=1)
        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app1_hdr = qa12_world.headers(qa12_world.approver_1)
        sub1_hdr = qa12_world.headers(qa12_world.submitter_1)

        # Reviewer 1 claims unassigned document themselves -> no self-notification
        assert qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=rev1_hdr,
        ).status_code == 200
        assert qa12_client.get("/api/notifications", headers=rev1_hdr).json()["total"] == 0

        # Submit for approval and reject
        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit-for-approval",
            json={"approver_id": qa12_world.approver_1.id},
            headers=rev1_hdr,
        ).status_code == 200
        assert qa12_client.post(
            f"/api/documents/{doc.id}/reject",
            json={"reason": "Missing receipt"},
            headers=app1_hdr,
        ).status_code == 200

        sub_notifs = qa12_client.get("/api/notifications", headers=sub1_hdr).json()
        assert sub_notifs["total"] == 1
        assert sub_notifs["items"][0]["notification_type"] == "REJECTED"
        assert "Missing receipt" in (sub_notifs["items"][0]["body"] or "")


class TestNotificationOwnershipAndReadState:
    def test_cross_user_and_cross_tenant_notification_isolation_and_read_persistence(
        self, qa12_client, qa12_world: WorkflowWorld, qa12_db
    ) -> None:
        """Users cannot list or mark read notifications belonging to another user or organization."""
        doc_a = qa12_world.seed_document(status=DocumentStatus.EXTRACTED)
        doc_b = qa12_world.seed_document(
            org_id=qa12_world.org_beta.id,
            uploaded_by=qa12_world.beta_submitter,
            status=DocumentStatus.EXTRACTED,
        )

        # Trigger notifications via real submit-with-reviewer-routing in Alpha and Beta
        assert qa12_client.post(
            f"/api/documents/{doc_a.id}/submit",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=qa12_world.headers(qa12_world.submitter_1),
        ).status_code == 200
        assert qa12_client.post(
            f"/api/documents/{doc_b.id}/submit",
            json={"reviewer_id": qa12_world.beta_reviewer.id},
            headers=qa12_world.headers(qa12_world.beta_submitter),
        ).status_code == 200

        rev1_hdr = qa12_world.headers(qa12_world.reviewer_1)
        rev2_hdr = qa12_world.headers(qa12_world.reviewer_2)
        beta_rev_hdr = qa12_world.headers(qa12_world.beta_reviewer)

        rev1_list = qa12_client.get("/api/notifications", headers=rev1_hdr).json()
        beta_list = qa12_client.get("/api/notifications", headers=beta_rev_hdr).json()
        assert rev1_list["total"] == 1
        assert beta_list["total"] == 1
        alpha_notif_id = rev1_list["items"][0]["id"]
        beta_notif_id = beta_list["items"][0]["id"]

        # Same-org Reviewer 2 and cross-org Beta Reviewer cannot mark Alpha Reviewer 1's notification read
        assert qa12_client.patch(f"/api/notifications/{alpha_notif_id}/read", headers=rev2_hdr).status_code == 404
        assert qa12_client.post(f"/api/notifications/{alpha_notif_id}/read", headers=beta_rev_hdr).status_code == 404
        assert qa12_client.post("/api/notifications/read-all", headers=rev2_hdr).json()["updated_count"] == 0

        # Reviewer 1 marks own notification read via PATCH -> persisted in fresh DB session
        mark_res = qa12_client.patch(f"/api/notifications/{alpha_notif_id}/read", headers=rev1_hdr)
        assert mark_res.status_code == 200
        assert mark_res.json()["success"] is True
        assert qa12_client.get("/api/notifications?unread_only=true", headers=rev1_hdr).json()["unread_count"] == 0

        # Beta notification remains unread
        with qa12_world.fresh_session() as fresh_db:
            assert fresh_db.get(Notification, alpha_notif_id).is_read is True
            assert fresh_db.get(Notification, beta_notif_id).is_read is False

        # Multi-org user sees only notifications for active X-Organization-Id (Beta membership added later than Alpha)
        qa12_db.add(
            Membership(
                organization_id=qa12_world.org_beta.id,
                user_id=qa12_world.reviewer_1.id,
                role=MembershipRole.REVIEWER,
                is_active=True,
                created_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            )
        )
        qa12_db.commit()
        notify(
            qa12_db,
            recipient_user_id=qa12_world.reviewer_1.id,
            organization_id=qa12_world.org_beta.id,
            notification_type="ASSIGNED",
            title="Beta context notice",
            document_id=doc_b.id,
        )

        # In Alpha context: only Alpha notification
        in_alpha = qa12_client.get("/api/notifications", headers=rev1_hdr).json()
        assert [n["id"] for n in in_alpha["items"]] == [alpha_notif_id]

        # Switched to Beta context: only Beta notification
        in_beta = qa12_client.get(
            "/api/notifications",
            headers=qa12_world.headers(qa12_world.reviewer_1, org_id=qa12_world.org_beta.id),
        ).json()
        assert in_beta["total"] == 1
        assert in_beta["items"][0]["organization_id"] == qa12_world.org_beta.id
        assert in_beta["items"][0]["title"] == "Beta context notice"

        # read-all in Beta context marks Beta unread notification read without touching anything else
        read_all = qa12_client.post(
            "/api/notifications/read-all",
            headers=qa12_world.headers(qa12_world.reviewer_1, org_id=qa12_world.org_beta.id),
        )
        assert read_all.status_code == 200
        assert read_all.json()["updated_count"] == 1


class TestNotificationIdempotencyAndInvalidActionGuard:
    def test_workflow_notification_retry_is_idempotent_and_invalid_actions_notify_no_one(
        self, qa12_client, qa12_world: WorkflowWorld, qa12_db
    ) -> None:
        """Repeated dispatch for the same transition produces one row; failed API actions produce zero."""
        doc = qa12_world.seed_document(status=DocumentStatus.EXTRACTED)
        sub_hdr = qa12_world.headers(qa12_world.submitter_1)
        rev_hdr = qa12_world.headers(qa12_world.reviewer_1)
        app_hdr = qa12_world.headers(qa12_world.approver_1)

        # Failed premature approve & unauthorized assign create zero notifications
        assert qa12_client.post(f"/api/documents/{doc.id}/approve", json={}, headers=app_hdr).status_code == 409
        assert qa12_client.post(
            f"/api/documents/{doc.id}/assign",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=sub_hdr,
        ).status_code == 403
        assert qa12_db.query(Notification).filter(Notification.document_id == doc.id).count() == 0

        # Valid submit with reviewer assignment creates 1 notification
        assert qa12_client.post(
            f"/api/documents/{doc.id}/submit",
            json={"reviewer_id": qa12_world.reviewer_1.id},
            headers=sub_hdr,
        ).status_code == 200

        transition = qa12_db.query(DocumentTransition).filter(DocumentTransition.document_id == doc.id).one()
        assert qa12_db.query(Notification).filter(Notification.document_id == doc.id).count() == 1

        # Re-dispatching the exact same transition (e.g. job/worker retry) must not duplicate
        dispatch_workflow_notification(
            qa12_db,
            document=doc,
            transition=transition,
            action=WorkflowAction.SUBMIT,
            actor_id=qa12_world.submitter_1.id,
            actor_role="SUBMITTER",
            assigned_to_id=qa12_world.reviewer_1.id,
        )
        dispatch_workflow_notification(
            qa12_db,
            document=doc,
            transition=transition,
            action=WorkflowAction.SUBMIT,
            actor_id=qa12_world.submitter_1.id,
            actor_role="SUBMITTER",
            assigned_to_id=qa12_world.reviewer_1.id,
        )

        with qa12_world.fresh_session() as fresh_db:
            notifs = fresh_db.query(Notification).filter(Notification.document_id == doc.id).all()
            assert len(notifs) == 1
            assert notifs[0].recipient_user_id == qa12_world.reviewer_1.id
            assert notifs[0].notification_type == "ASSIGNED"

        # Unauthorized request-changes by another reviewer creates zero new notifications
        assert qa12_client.post(
            f"/api/documents/{doc.id}/request-changes",
            json={"comment": "Unauthorized"},
            headers=qa12_world.headers(qa12_world.reviewer_2),
        ).status_code == 403
        assert qa12_client.get("/api/notifications", headers=sub_hdr).json()["total"] == 0
        # Also verify reviewer 1's notification list wasn't polluted
        assert qa12_client.get("/api/notifications", headers=rev_hdr).json()["total"] == 1
