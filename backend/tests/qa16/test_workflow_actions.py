"""QA-16: exact-behaviour tests for the state-changing workflow actions in services/workflow.py."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from app.models.document import DocumentStatus
from app.models.membership import MembershipRole
from app.models.notification import Notification
from app.models.workflow import AuditEvent, DocumentTransition, WorkflowAction
from services import workflow as wf
from services.workflow import WorkflowError
from tests.qa16.workflow_world import World, wf_db, world  # noqa: F401


def _err(exc):
    e = exc.value
    return e.status_code, e.code, e.message


def _only_transition(world: World, doc_id: str) -> DocumentTransition:
    rows = world.db.query(DocumentTransition).filter_by(document_id=doc_id).all()
    assert len(rows) == 1
    return rows[0]


def _audits(world: World, doc_id: str) -> list[AuditEvent]:
    return world.db.query(AuditEvent).filter_by(document_id=doc_id).order_by(AuditEvent.sequence_no).all()


# ======================================================================================
# submit_document
# ======================================================================================


def test_submit_without_reviewer_goes_to_submitted(world: World) -> None:
    doc = world.doc(DocumentStatus.EXTRACTED, uploaded_by=world.sub)
    res = wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)

    assert res.document_id == doc.id and res.organization_id == world.org.id
    assert res.status == DocumentStatus.SUBMITTED
    assert res.assigned_reviewer_id is None and res.assigned_approver_id is None
    assert res.revision_number == 1
    assert res.workflow_updated_at is not None
    assert res.decision is None
    assert res.last_decision_by is None and res.last_decision_at is None and res.last_decision_comment is None
    assert res.comment is None
    assert len(res.history) == 1 and res.last_transition.id == res.history[0].id
    t = res.last_transition
    assert (t.action, t.from_status, t.to_status) == (WorkflowAction.SUBMIT, "EXTRACTED", "SUBMITTED")
    assert (t.actor_id, t.actor_role) == (world.sub.id, "SUBMITTER")
    assert t.assigned_to_id is None and t.previous_assignee_id is None
    assert t.revision_number == 1 and t.document_id == doc.id and t.organization_id == world.org.id
    assert res.audit_event is not None and res.audit_event.event_type == "DOCUMENT_SUBMITTED"


def test_submit_with_reviewer_goes_to_in_review_and_records_assignment(world: World) -> None:
    doc = world.doc(DocumentStatus.VALIDATED, uploaded_by=world.sub, revision=4)
    res = wf.submit_document(
        world.db, doc.id, world.actor(world.sub, "SUBMITTER"),
        reviewer_id=world.rev.id, comment="  please look  ", storage=world.storage,
    )
    assert res.status == DocumentStatus.IN_REVIEW
    assert res.assigned_reviewer_id == world.rev.id
    assert res.revision_number == 5
    assert res.comment == "please look" and res.last_transition.comment == "please look"
    assert res.last_transition.assigned_to_id == world.rev.id
    assert res.last_transition.from_status == "VALIDATED" and res.last_transition.to_status == "IN_REVIEW"
    assert res.decision is None
    assert res.last_decision_comment is None  # a submission is not a decision

    audit = _audits(world, doc.id)
    assert len(audit) == 1
    a = audit[0]
    assert a.event_type == "DOCUMENT_SUBMITTED" and a.actor_type == "USER"
    assert (a.actor_id, a.actor_role) == (world.sub.id, "SUBMITTER")
    assert (a.from_status, a.to_status) == ("VALIDATED", "IN_REVIEW")
    assert a.decision is None and a.reason == "please look"
    assert a.details == {
        "action": "SUBMIT", "assigned_to_id": world.rev.id, "previous_assignee_id": None, "revision_number": 5,
    }


def test_submit_with_auto_route_picks_oldest_reviewer(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    res = wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), auto_route=True, storage=world.storage)
    assert res.assigned_reviewer_id == world.rev.id and res.status == DocumentStatus.IN_REVIEW


def test_submit_records_previous_reviewer_and_bumps_revision_from_none(world: World) -> None:
    doc = world.doc(DocumentStatus.REVIEW_REQUIRED, uploaded_by=world.sub, reviewer=world.rev2, revision=0)
    res = wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), reviewer_id=world.rev.id, storage=world.storage)
    assert res.last_transition.previous_assignee_id == world.rev2.id
    assert res.last_transition.assigned_to_id == world.rev.id
    assert res.revision_number == 1


@pytest.mark.parametrize("status", sorted(wf.COMPLETED_PRE_REVIEW_STATUSES, key=lambda s: s.value))
def test_submit_allowed_from_every_pre_review_status(world: World, status) -> None:
    doc = world.doc(status, uploaded_by=world.sub)
    res = wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    assert res.status == DocumentStatus.SUBMITTED and res.last_transition.from_status == status.value


@pytest.mark.parametrize(
    "status",
    [s for s in DocumentStatus if s not in wf.COMPLETED_PRE_REVIEW_STATUSES],
)
def test_submit_rejected_from_every_other_status_without_side_effects(world: World, status) -> None:
    doc = world.doc(status, uploaded_by=world.sub, revision=2)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    assert (exc.value.status_code, exc.value.code) == (409, "INVALID_STATE_TRANSITION")
    world.db.expire_all()
    assert world.db.query(DocumentTransition).count() == 0
    assert world.db.query(AuditEvent).count() == 0
    assert world.db.get(type(doc), doc.id).status == status
    assert world.db.get(type(doc), doc.id).revision_number == 2


@pytest.mark.parametrize("role", ["ORG_ADMIN", "SYSTEM_ADMIN"])
def test_submit_allowed_for_admin_roles_on_documents_they_did_not_upload(world: World, role) -> None:
    doc = world.doc(uploaded_by=world.sub)
    res = wf.submit_document(world.db, doc.id, world.actor(world.admin, role), storage=world.storage)
    assert res.last_transition.actor_role == role


@pytest.mark.parametrize("role", ["REVIEWER", "APPROVER", "AUDITOR", "COMPLIANCE", "GUEST", ""])
def test_submit_forbidden_for_other_roles(world: World, role) -> None:
    doc = world.doc(uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_document(world.db, doc.id, world.actor(world.rev, role), storage=world.storage)
    assert exc.value.status_code == 403 and exc.value.code == "WORKFLOW_FORBIDDEN"
    assert exc.value.message == f"Role '{role or 'UNKNOWN'}' is not authorized to submit documents for review."


def test_submit_by_non_owner_submitter_is_forbidden(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_document(world.db, doc.id, world.actor(world.sub2, "SUBMITTER"), storage=world.storage)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Submitters may only submit documents they uploaded.")


def test_submit_cross_tenant_is_not_found(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    actor = world.actor(world.other_rev, "SUBMITTER", org=world.other_org)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_document(world.db, doc.id, actor, storage=world.storage)
    assert exc.value.code == "DOCUMENT_NOT_FOUND"


def test_submit_with_ineligible_reviewer_changes_nothing(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), reviewer_id=world.app.id, storage=world.storage)
    assert exc.value.code == "INELIGIBLE_REVIEWER"
    world.db.expire_all()
    assert world.db.get(type(doc), doc.id).status == DocumentStatus.EXTRACTED
    assert world.db.query(DocumentTransition).count() == 0


# ======================================================================================
# assign_reviewer
# ======================================================================================


def test_assign_first_time_is_assign_action_and_moves_to_in_review(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub, revision=1)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.rev, "REVIEWER"), reviewer_id=world.rev.id, storage=world.storage)
    t = res.last_transition
    assert t.action == WorkflowAction.ASSIGN_REVIEWER
    assert (t.from_status, t.to_status) == ("SUBMITTED", "IN_REVIEW")
    assert t.assigned_to_id == world.rev.id and t.previous_assignee_id is None
    assert res.status == DocumentStatus.IN_REVIEW and res.assigned_reviewer_id == world.rev.id
    assert res.revision_number == 1
    assert res.audit_event.event_type == "REVIEWER_ASSIGNED"


def test_assign_when_already_assigned_is_reassign_action(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=2)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.rev, "REVIEWER"), reviewer_id=world.rev2.id, storage=world.storage)
    assert res.last_transition.action == WorkflowAction.REASSIGN_REVIEWER
    assert res.last_transition.previous_assignee_id == world.rev.id
    assert res.last_transition.assigned_to_id == world.rev2.id
    assert res.assigned_reviewer_id == world.rev2.id
    assert res.revision_number == 2
    assert res.audit_event.event_type == "REVIEWER_REASSIGNED"


@pytest.mark.parametrize("start_rev,expected", [(0, 1), (1, 1), (5, 5)])
def test_assign_keeps_revision_at_least_one(world: World, start_rev, expected) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, revision=start_rev)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), auto_route=True, storage=world.storage)
    assert res.revision_number == expected


def test_assign_comment_is_trimmed_and_blank_comment_dropped(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), auto_route=True, comment="  go  ", storage=world.storage)
    assert res.last_transition.comment == "go"
    doc2 = world.doc(DocumentStatus.SUBMITTED)
    res2 = wf.assign_reviewer(world.db, doc2.id, world.actor(world.admin, "ORG_ADMIN"), auto_route=True, comment="   ", storage=world.storage)
    assert res2.last_transition.comment is None


@pytest.mark.parametrize("reviewer_id", [None, "", "   "])
def test_assign_requires_reviewer_or_autoroute(world: World, reviewer_id) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=reviewer_id, storage=world.storage)
    assert _err(exc) == (422, "REVIEWER_REQUIRED", "Provide an eligible reviewer_id or enable auto_route.")


@pytest.mark.parametrize("status", [DocumentStatus.SUBMITTED, DocumentStatus.IN_REVIEW])
def test_assign_allowed_statuses(world: World, status) -> None:
    doc = world.doc(status)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    assert res.status == DocumentStatus.IN_REVIEW


@pytest.mark.parametrize("status", [s for s in DocumentStatus if s not in wf.ASSIGN_REVIEWER_ALLOWED_FROM])
def test_assign_rejected_in_other_statuses(world: World, status) -> None:
    doc = world.doc(status)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    assert exc.value.code == "INVALID_STATE_TRANSITION"
    assert exc.value.message.startswith(f"Cannot assign reviewer to document in status '{status.value}'.")


@pytest.mark.parametrize("role", ["SUBMITTER", "APPROVER", "AUDITOR", "COMPLIANCE"])
def test_assign_forbidden_roles(world: World, role) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.sub, role), reviewer_id=world.rev.id, storage=world.storage)
    assert exc.value.message == f"Role '{role}' is not authorized to assign reviewers."


def test_reviewer_cannot_assign_to_someone_else_on_unassigned_document(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.rev, "REVIEWER"), reviewer_id=world.rev2.id, storage=world.storage)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "You can only assign this document to yourself.")


def test_reviewer_cannot_take_document_from_active_reviewer(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev2)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.rev, "REVIEWER"), reviewer_id=world.rev.id, storage=world.storage)
    assert exc.value.message == "Document is currently assigned to another reviewer."


def test_admin_may_reassign_without_reassignment_rule(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev2)
    res = wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    assert res.assigned_reviewer_id == world.rev.id


def test_assign_to_ineligible_reviewer_fails_without_changes(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.app.id, storage=world.storage)
    assert exc.value.code == "INELIGIBLE_REVIEWER"
    world.db.expire_all()
    assert world.db.get(type(doc), doc.id).status == DocumentStatus.SUBMITTED


# ======================================================================================
# request_changes
# ======================================================================================


def test_request_changes_from_in_review_records_decision_fields(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=2)
    res = wf.request_changes(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="  fix totals ", storage=world.storage)
    assert res.status == DocumentStatus.CHANGES_REQUESTED
    assert res.decision == "CHANGES_REQUESTED"
    assert res.comment == "fix totals" and res.last_decision_comment == "fix totals"
    assert res.last_decision_by == world.rev.id and res.last_decision_at is not None
    assert res.assigned_reviewer_id == world.rev.id  # reviewer stays attached
    assert res.revision_number == 2
    t = res.last_transition
    assert t.action == WorkflowAction.REQUEST_CHANGES and (t.from_status, t.to_status) == ("IN_REVIEW", "CHANGES_REQUESTED")
    assert t.actor_role == "REVIEWER" and t.comment == "fix totals"
    a = _audits(world, doc.id)[0]
    assert a.event_type == "CHANGES_REQUESTED" and a.decision == "CHANGES_REQUESTED" and a.reason == "fix totals"
    assert a.details["action"] == "REQUEST_CHANGES"


def test_request_changes_from_pending_approval_clears_approver(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, reviewer=world.rev, approver=world.app)
    res = wf.request_changes(world.db, doc.id, world.actor(world.app, "APPROVER"), comment="not ok", storage=world.storage)
    assert res.assigned_approver_id is None
    assert res.assigned_reviewer_id == world.rev.id
    assert res.last_transition.from_status == "PENDING_APPROVAL"


def test_request_changes_requires_comment(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    for comment in (None, "", "   "):
        with pytest.raises(WorkflowError) as exc:
            wf.request_changes(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment=comment, storage=world.storage)
        assert _err(exc) == (422, "COMMENT_REQUIRED", "A non-empty comment explaining requested changes is required.")
    world.db.expire_all()
    assert world.db.get(type(doc), doc.id).status == DocumentStatus.IN_REVIEW
    assert world.db.get(type(doc), doc.id).last_decision_by is None


def test_approver_cannot_request_changes_while_in_review(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.app, "APPROVER"), comment="x", storage=world.storage)
    assert _err(exc) == (
        403, "WORKFLOW_FORBIDDEN",
        "Approvers can request changes only after the reviewer submits the document for approval.",
    )


def test_reviewer_cannot_request_changes_while_pending_approval(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, reviewer=world.rev, approver=world.app)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="x", storage=world.storage)
    assert _err(exc) == (
        403, "WORKFLOW_FORBIDDEN",
        "Role 'REVIEWER' is not authorized to request changes while pending approval.",
    )


def test_other_reviewer_cannot_request_changes_on_assigned_document(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.rev2, "REVIEWER"), comment="x", storage=world.storage)
    assert exc.value.message == "Document is currently assigned to another reviewer."


def test_other_approver_cannot_request_changes_on_assigned_pending_document(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.app2, "APPROVER"), comment="x", storage=world.storage)
    assert exc.value.message == "Document is currently assigned to another approver."


@pytest.mark.parametrize("status", [DocumentStatus.IN_REVIEW, DocumentStatus.PENDING_APPROVAL])
def test_admin_override_request_changes(world: World, status) -> None:
    doc = world.doc(status, reviewer=world.rev, approver=world.app)
    res = wf.request_changes(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), comment="admin says", storage=world.storage)
    assert res.status == DocumentStatus.CHANGES_REQUESTED and res.last_transition.actor_role == "ORG_ADMIN"


@pytest.mark.parametrize("status", [s for s in DocumentStatus if s not in wf.REQUEST_CHANGES_ALLOWED_FROM])
def test_request_changes_invalid_statuses(world: World, status) -> None:
    doc = world.doc(status)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), comment="x", storage=world.storage)
    assert exc.value.code == "INVALID_STATE_TRANSITION"
    assert exc.value.message.startswith(f"Cannot request changes on document in status '{status.value}'.")


@pytest.mark.parametrize("role", ["SUBMITTER", "AUDITOR", "COMPLIANCE"])
def test_request_changes_forbidden_roles(world: World, role) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.request_changes(world.db, doc.id, world.actor(world.sub, role), comment="x", storage=world.storage)
    assert exc.value.message == f"Role '{role}' is not authorized to request changes."


# ======================================================================================
# resubmit_document
# ======================================================================================


def test_resubmit_keeps_previous_active_reviewer(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=world.rev2, revision=1)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), comment=" fixed ", storage=world.storage)
    assert res.status == DocumentStatus.IN_REVIEW and res.assigned_reviewer_id == world.rev2.id
    assert res.revision_number == 2
    t = res.last_transition
    assert t.action == WorkflowAction.RESUBMIT and (t.from_status, t.to_status) == ("CHANGES_REQUESTED", "IN_REVIEW")
    assert t.assigned_to_id == world.rev2.id and t.previous_assignee_id == world.rev2.id
    assert t.comment == "fixed" and t.revision_number == 2
    assert res.audit_event.event_type == "DOCUMENT_RESUBMITTED"


def test_resubmit_with_explicit_reviewer_overrides_previous(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=world.rev2, revision=3)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), reviewer_id=f" {world.rev.id} ", storage=world.storage)
    assert res.assigned_reviewer_id == world.rev.id and res.last_transition.previous_assignee_id == world.rev2.id
    assert res.revision_number == 4


def test_resubmit_explicit_ineligible_reviewer_fails(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=world.rev2)
    with pytest.raises(WorkflowError) as exc:
        wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), reviewer_id=world.app.id, storage=world.storage)
    assert exc.value.code == "INELIGIBLE_REVIEWER"


def test_resubmit_falls_back_to_autoroute_when_previous_reviewer_gone(world: World) -> None:
    gone = world.user("gone", MembershipRole.REVIEWER, user_active=False)
    world.db.commit()
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=gone)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), auto_route=True, storage=world.storage)
    assert res.assigned_reviewer_id == world.rev.id and res.status == DocumentStatus.IN_REVIEW
    assert res.last_transition.previous_assignee_id == gone.id


def test_resubmit_previous_reviewer_gone_without_autoroute_goes_to_submitted(world: World) -> None:
    gone = world.user("gone", MembershipRole.REVIEWER, membership_active=False)
    world.db.commit()
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=gone)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    assert res.status == DocumentStatus.SUBMITTED and res.assigned_reviewer_id is None


def test_resubmit_without_reviewer_and_autoroute_picks_one(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), auto_route=True, storage=world.storage)
    assert res.assigned_reviewer_id == world.rev.id and res.status == DocumentStatus.IN_REVIEW


def test_resubmit_without_reviewer_and_without_autoroute_goes_to_submitted(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, revision=0)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    assert res.status == DocumentStatus.SUBMITTED and res.assigned_reviewer_id is None
    assert res.revision_number == 2  # max(0, 1) + 1


@pytest.mark.parametrize("blank", ["", "   "])
def test_resubmit_blank_reviewer_id_is_treated_as_missing(world: World, blank) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub, reviewer=world.rev2)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), reviewer_id=blank, storage=world.storage)
    assert res.assigned_reviewer_id == world.rev2.id


def test_resubmit_owner_check_role_check_and_state_check(world: World) -> None:
    doc = world.doc(DocumentStatus.CHANGES_REQUESTED, uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.resubmit_document(world.db, doc.id, world.actor(world.sub2, "SUBMITTER"), storage=world.storage)
    assert exc.value.message == "Submitters may only submit documents they uploaded."
    with pytest.raises(WorkflowError) as exc2:
        wf.resubmit_document(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert exc2.value.message == "Role 'REVIEWER' is not authorized to resubmit documents."
    other = world.doc(DocumentStatus.IN_REVIEW, uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc3:
        wf.resubmit_document(world.db, other.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    assert exc3.value.message.startswith("Cannot resubmit document in status 'IN_REVIEW'. Allowed statuses: CHANGES_REQUESTED")


# ======================================================================================
# submit_for_approval
# ======================================================================================


def test_submit_for_approval_with_explicit_approver(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=2)
    res = wf.submit_for_approval(
        world.db, doc.id, world.actor(world.rev, "REVIEWER"), approver_id=world.app.id, comment=" ready ", storage=world.storage
    )
    assert res.status == DocumentStatus.PENDING_APPROVAL
    assert res.assigned_approver_id == world.app.id and res.assigned_reviewer_id == world.rev.id
    assert res.revision_number == 2
    t = res.last_transition
    assert t.action == WorkflowAction.SUBMIT_FOR_APPROVAL
    assert (t.from_status, t.to_status) == ("IN_REVIEW", "PENDING_APPROVAL")
    assert t.assigned_to_id == world.app.id and t.previous_assignee_id is None
    assert t.comment == "ready"
    assert res.audit_event.event_type == "SUBMITTED_FOR_APPROVAL"
    assert res.decision is None


def test_submit_for_approval_autoroute_and_open_queue(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    res = wf.submit_for_approval(world.db, doc.id, world.actor(world.rev, "REVIEWER"), auto_route=True, storage=world.storage)
    assert res.assigned_approver_id == world.app.id
    doc2 = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    res2 = wf.submit_for_approval(world.db, doc2.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert res2.assigned_approver_id is None and res2.status == DocumentStatus.PENDING_APPROVAL


def test_submit_for_approval_records_previous_approver(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, approver=world.app2)
    res = wf.submit_for_approval(world.db, doc.id, world.actor(world.rev, "REVIEWER"), approver_id=world.app.id, storage=world.storage)
    assert res.last_transition.previous_assignee_id == world.app2.id


def test_submit_for_approval_ineligible_approver_labels(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_for_approval(world.db, doc.id, world.actor(world.rev, "REVIEWER"), approver_id=world.rev2.id, storage=world.storage)
    assert exc.value.code == "INELIGIBLE_APPROVER"
    assert exc.value.message == f"User '{world.rev2.id}' is not an active eligible approver in this organization."


def test_submit_for_approval_no_approver_available(world: World) -> None:
    for m in world.db.query(wf.Membership).filter(wf.Membership.role == MembershipRole.APPROVER):
        m.is_active = False
    world.db.commit()
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_for_approval(world.db, doc.id, world.actor(world.rev, "REVIEWER"), auto_route=True, storage=world.storage)
    assert _err(exc) == (422, "NO_ELIGIBLE_APPROVER", "No active eligible approver is available in this organization.")


def test_submit_for_approval_other_reviewer_blocked_admin_allowed(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_for_approval(world.db, doc.id, world.actor(world.rev2, "REVIEWER"), storage=world.storage)
    assert exc.value.message == "Document is currently assigned to another reviewer."
    res = wf.submit_for_approval(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), storage=world.storage)
    assert res.status == DocumentStatus.PENDING_APPROVAL


@pytest.mark.parametrize("status", [s for s in DocumentStatus if s != DocumentStatus.IN_REVIEW])
def test_submit_for_approval_only_from_in_review(world: World, status) -> None:
    doc = world.doc(status, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_for_approval(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert exc.value.message.startswith(f"Cannot forward for approval document in status '{status.value}'.")


@pytest.mark.parametrize("role", ["SUBMITTER", "APPROVER", "AUDITOR", "COMPLIANCE"])
def test_submit_for_approval_forbidden_roles(world: World, role) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.submit_for_approval(world.db, doc.id, world.actor(world.sub, role), storage=world.storage)
    assert exc.value.message == f"Role '{role}' is not authorized to forward documents for approval."


# ======================================================================================
# decide_document
# ======================================================================================


@pytest.mark.parametrize(
    ("approve", "final", "action", "event", "decision"),
    [
        (True, DocumentStatus.APPROVED, WorkflowAction.APPROVE, "DOCUMENT_APPROVED", "APPROVED"),
        (False, DocumentStatus.REJECTED, WorkflowAction.REJECT, "DOCUMENT_REJECTED", "REJECTED"),
    ],
)
def test_decide_records_terminal_decision(world: World, approve, final, action, event, decision) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, reviewer=world.rev, approver=world.app, revision=3)
    res = wf.decide_document(world.db, doc.id, world.actor(world.app, "APPROVER"), approve=approve, reason="  because ", storage=world.storage)
    assert res.status == final and res.decision == final.value
    assert res.comment == "because" and res.last_decision_comment == "because"
    assert res.last_decision_by == world.app.id and res.last_decision_at is not None
    assert res.assigned_approver_id == world.app.id and res.assigned_reviewer_id == world.rev.id
    assert res.revision_number == 3
    t = res.last_transition
    assert t.action == action and (t.from_status, t.to_status) == ("PENDING_APPROVAL", final.value)
    assert t.assigned_to_id is None and t.previous_assignee_id is None and t.comment == "because"
    a = _audits(world, doc.id)[0]
    assert a.event_type == event and a.decision == decision and a.reason == "because"
    assert a.details["action"] == action.value


def test_decide_reason_takes_precedence_over_comment_and_falls_back(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    res = wf.decide_document(world.db, doc.id, world.actor(world.app, "APPROVER"), approve=True, reason="R", comment="C", storage=world.storage)
    assert res.comment == "R"
    doc2 = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    res2 = wf.decide_document(world.db, doc2.id, world.actor(world.app, "APPROVER"), approve=True, reason="  ", comment=" C ", storage=world.storage)
    assert res2.comment == "C"
    doc3 = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    res3 = wf.decide_document(world.db, doc3.id, world.actor(world.app, "APPROVER"), approve=False, storage=world.storage)
    assert res3.comment is None and res3.last_decision_comment is None


def test_decide_unassigned_document_can_be_decided_by_any_approver(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL)
    res = wf.decide_document(world.db, doc.id, world.actor(world.app2, "APPROVER"), approve=True, storage=world.storage)
    assert res.last_decision_by == world.app2.id


def test_decide_by_other_approver_blocked(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    with pytest.raises(WorkflowError) as exc:
        wf.decide_document(world.db, doc.id, world.actor(world.app2, "APPROVER"), approve=True, storage=world.storage)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Document is currently assigned to another approver.")


@pytest.mark.parametrize("role", ["ORG_ADMIN", "SYSTEM_ADMIN"])
def test_decide_admin_override(world: World, role) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    res = wf.decide_document(world.db, doc.id, world.actor(world.admin, role), approve=False, storage=world.storage)
    assert res.status == DocumentStatus.REJECTED and res.last_transition.actor_role == role


@pytest.mark.parametrize("role", ["SUBMITTER", "REVIEWER", "AUDITOR", "COMPLIANCE"])
@pytest.mark.parametrize("approve,label", [(True, "approve documents"), (False, "reject documents")])
def test_decide_forbidden_roles_use_correct_label(world: World, role, approve, label) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL)
    with pytest.raises(WorkflowError) as exc:
        wf.decide_document(world.db, doc.id, world.actor(world.rev, role), approve=approve, storage=world.storage)
    assert exc.value.message == f"Role '{role}' is not authorized to {label}."


def test_decide_allows_explicit_workflow_decide_permission(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL)
    actor = world.actor(world.auditor, "AUDITOR", permissions=["workflow:decide"])
    res = wf.decide_document(world.db, doc.id, actor, approve=True, storage=world.storage)
    assert res.status == DocumentStatus.APPROVED


@pytest.mark.parametrize("status", [s for s in DocumentStatus if s != DocumentStatus.PENDING_APPROVAL])
@pytest.mark.parametrize("approve,verb", [(True, "approve"), (False, "reject")])
def test_decide_only_from_pending_approval(world: World, status, approve, verb) -> None:
    doc = world.doc(status)
    with pytest.raises(WorkflowError) as exc:
        wf.decide_document(world.db, doc.id, world.actor(world.app, "APPROVER"), approve=approve, storage=world.storage)
    assert exc.value.status_code == 409
    assert exc.value.message.startswith(f"Cannot {verb} document in status '{status.value}'.")
    if status in (DocumentStatus.APPROVED, DocumentStatus.REJECTED):
        assert exc.value.details["duplicate_decision"] is True


# ======================================================================================
# _commit_transition / _build_workflow_response / notification + sidecar side effects
# ======================================================================================


def test_commit_transition_writes_history_audit_and_state(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=7)
    res = wf._commit_transition(
        world.db, document=doc, action=WorkflowAction.APPROVE,
        from_status=DocumentStatus.IN_REVIEW, to_status=DocumentStatus.APPROVED,
        actor_id=world.app.id, actor_role="APPROVER", comment="ok", storage=world.storage,
    )
    world.db.expire_all()
    stored = world.db.get(type(doc), doc.id)
    assert stored.status == DocumentStatus.APPROVED and stored.workflow_updated_at is not None
    assert (stored.last_decision_by, stored.last_decision_comment) == (world.app.id, "ok")
    assert stored.last_decision_at is not None
    row = _only_transition(world, doc.id)
    assert (row.action, row.from_status, row.to_status) == ("APPROVE", "IN_REVIEW", "APPROVED")
    assert (row.actor_id, row.actor_role, row.comment, row.revision_number) == (world.app.id, "APPROVER", "ok", 7)
    assert row.created_at is not None
    audit = _audits(world, doc.id)
    assert len(audit) == 1 and audit[0].actor_type == "USER" and audit[0].details["revision_number"] == 7
    assert res.history[0].id == row.id


def test_commit_transition_non_decision_action_leaves_decision_fields_untouched(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    wf._commit_transition(
        world.db, document=doc, action=WorkflowAction.ASSIGN_REVIEWER,
        from_status=DocumentStatus.SUBMITTED, to_status=DocumentStatus.IN_REVIEW,
        actor_id=world.admin.id, actor_role="ORG_ADMIN", comment="hello", storage=world.storage,
    )
    world.db.expire_all()
    stored = world.db.get(type(doc), doc.id)
    assert stored.last_decision_by is None and stored.last_decision_at is None and stored.last_decision_comment is None


def test_commit_transition_rolls_back_and_reraises_on_failure(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with patch.object(world.db, "flush", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError, match="db down"):
            wf._commit_transition(
                world.db, document=doc, action=WorkflowAction.ASSIGN_REVIEWER,
                from_status=DocumentStatus.SUBMITTED, to_status=DocumentStatus.IN_REVIEW,
                actor_id=world.admin.id, actor_role="ORG_ADMIN", storage=world.storage,
            )
    world.db.expire_all()
    assert world.db.get(type(doc), doc.id).status == DocumentStatus.SUBMITTED
    assert world.db.query(DocumentTransition).count() == 0
    assert world.db.query(AuditEvent).count() == 0


def test_commit_transition_survives_notification_failure(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with patch("services.notification.dispatch_workflow_notification", side_effect=RuntimeError("smtp")):
        res = wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    assert res.status == DocumentStatus.IN_REVIEW


def test_commit_transition_dispatches_notification_with_context(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with patch("services.notification.dispatch_workflow_notification") as dispatch:
        wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, comment="c", storage=world.storage)
    kwargs = dispatch.call_args.kwargs
    assert kwargs["action"] == WorkflowAction.ASSIGN_REVIEWER
    assert kwargs["actor_id"] == world.admin.id and kwargs["actor_role"] == "ORG_ADMIN"
    assert kwargs["assigned_to_id"] == world.rev.id and kwargs["comment"] == "c"
    assert kwargs["document"].id == doc.id and kwargs["transition"].action == "ASSIGN_REVIEWER"


def test_workflow_actions_create_real_notifications(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    assert world.db.query(Notification).count() >= 1


def test_commit_transition_syncs_sidecar_metadata(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    meta_dir = world.storage.base_dir / "metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / f"{doc.id}.json").write_text(json.dumps({}), encoding="utf-8")
    wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    meta = json.loads((meta_dir / f"{doc.id}.json").read_text(encoding="utf-8"))
    assert meta["status"] == "IN_REVIEW" and meta["assigned_reviewer_id"] == world.rev.id


def test_audit_event_sanitises_secret_comment(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    wf.assign_reviewer(
        world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id,
        comment="token Bearer abc123.def456", storage=world.storage,
    )
    assert "abc123" not in (_audits(world, doc.id)[0].reason or "")


def test_build_workflow_response_history_order_decision_and_summary(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, comment="one", storage=world.storage)
    wf.request_changes(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="two", storage=world.storage)
    res = wf.resubmit_document(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), comment="three", storage=world.storage)
    assert [h.action for h in res.history] == [
        WorkflowAction.ASSIGN_REVIEWER, WorkflowAction.REQUEST_CHANGES, WorkflowAction.RESUBMIT,
    ]
    assert res.last_transition.action == WorkflowAction.RESUBMIT and res.comment == "three"
    assert res.validation_summary is None
    assert res.decision is None  # IN_REVIEW again

    fresh = wf._build_workflow_response(world.db, doc, "REVIEWER")
    assert fresh.audit_event.event_type == "DOCUMENT_RESUBMITTED"  # newest audit row
    doc.status = DocumentStatus.CHANGES_REQUESTED
    assert wf._build_workflow_response(world.db, doc, "REVIEWER").decision == "CHANGES_REQUESTED"
    doc.status = DocumentStatus.PENDING_APPROVAL
    assert wf._build_workflow_response(world.db, doc, "REVIEWER").decision is None
    world.db.rollback()


def test_build_workflow_response_comment_falls_back_to_last_decision_comment(world: World) -> None:
    doc = world.doc(DocumentStatus.APPROVED)
    doc.last_decision_comment = "legacy decision"
    world.db.commit()
    res = wf._build_workflow_response(world.db, doc, "APPROVER")
    assert res.history == [] and res.last_transition is None and res.audit_event is None
    assert res.comment == "legacy decision" and res.decision == "APPROVED"


def test_build_workflow_response_is_scoped_to_document_and_org(world: World) -> None:
    a = world.doc(DocumentStatus.SUBMITTED)
    b = world.doc(DocumentStatus.SUBMITTED)
    wf.assign_reviewer(world.db, a.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    res_b = wf._build_workflow_response(world.db, b, "REVIEWER")
    assert res_b.history == [] and res_b.audit_event is None
