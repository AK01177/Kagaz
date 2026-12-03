"""Regression tests for mutation gaps in tenant, permission, and workflow behavior."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.core.permissions import Permission, identity_has_permission
from app.crud.organization import (
    create_organization, get_organization, get_organization_by_slug, unique_slug,
)
from app.db.base import Base
from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.user import User
from app.models.validation import ValidationResult
from app.models.workflow import AuditEvent, DocumentTransition, ReviewComment, WorkflowAction
from app.schemas.organization import OrganizationCreate
from services import workflow
from storage.document_storage import DocumentStorage


@pytest.fixture
def world(tmp_path):
    """Use real SQL filtering and transactions, with no external services."""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            Organization(id="org-a", name="Alpha", slug="alpha"),
            Organization(id="org-b", name="Beta", slug="beta"),
        ])
        for user_id, role in [
            ("submitter", MembershipRole.SUBMITTER),
            ("reviewer", MembershipRole.REVIEWER),
            ("other-reviewer", MembershipRole.REVIEWER),
            ("approver", MembershipRole.APPROVER),
            ("other-approver", MembershipRole.APPROVER),
        ]:
            db.add(User(id=user_id, email=f"{user_id}@example.test", full_name=user_id, is_active=True))
            db.flush()
            db.add(Membership(user_id=user_id, organization_id="org-a", role=role, is_active=True))
        db.commit()
        counter = 0

        def document(**values):
            nonlocal counter
            counter += 1
            fields = dict(
                id=f"doc-{counter}", organization_id="org-a", uploaded_by="submitter",
                filename=f"invoice-{counter}.pdf", file_type="application/pdf", file_size=2048,
                storage_path=f"/unused/doc-{counter}.pdf", status=DocumentStatus.IN_REVIEW,
                classification="financial", classification_confidence=0.93,
                assigned_reviewer_id="reviewer", revision_number=3,
                upload_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=counter),
                workflow_updated_at=datetime(2026, 2, 1, tzinfo=timezone.utc) + timedelta(minutes=counter),
            )
            fields.update(values)
            result = Document(**fields)
            db.add(result)
            db.commit()
            return result

        def actor(role="REVIEWER", user_id="reviewer", **values):
            return dict(sub=user_id, role=role, organization_id="org-a", active=True, **values)

        yield SimpleNamespace(
            db=db, document=document, actor=actor,
            storage=DocumentStorage(base_dir=tmp_path / "documents"),
        )
    engine.dispose()


@pytest.mark.parametrize("grants", [list, tuple, set, frozenset])
def test_explicit_permission_grants_are_trimmed_and_do_not_grant_other_capabilities(grants):
    actor = {"role": "unknown", "permissions": grants([" workflow:decide "])}
    assert identity_has_permission(actor, Permission.WORKFLOW_DECIDE) is True
    assert identity_has_permission(actor, "workflow:submit") is False


@pytest.mark.parametrize("grants", [None, "workflow:decide", {"workflow:decide": True}, 123])
def test_malformed_permission_collections_do_not_authorize(grants):
    assert identity_has_permission({"permissions": grants}, Permission.WORKFLOW_DECIDE) is False


def test_role_grants_work_without_explicit_permissions():
    assert identity_has_permission({"role": " reviewer "}, "workflow:assign_reviewer") is True
    assert identity_has_permission({"role": "reviewer"}, Permission.WORKFLOW_DECIDE) is False
    assert identity_has_permission({}, Permission.WORKFLOW_DECIDE) is False


def test_organization_creation_persists_explicit_fields_and_uses_defaults(world):
    created = create_organization(world.db, OrganizationCreate(name="Gamma", slug="gamma"))
    assert created.id
    assert (created.name, created.slug, created.is_active) == ("Gamma", "gamma", True)
    inactive = create_organization(world.db, OrganizationCreate(
        id="inactive-org", name="Inactive", slug="inactive", is_active=False,
    ))
    world.db.expire_all()
    assert get_organization(world.db, created.id).name == "Gamma"
    assert get_organization(world.db, "inactive-org").is_active is False
    assert inactive.id == "inactive-org"
    assert get_organization(world.db, "missing") is None
    assert get_organization_by_slug(world.db, " ALPHA ").id == "org-a"
    assert get_organization_by_slug(world.db, "missing") is None


@pytest.mark.parametrize("name,expected", [
    (" New & Company! ", "new-company"), ("!!!", "org"), ("Alpha", "alpha-3"),
])
def test_organization_slug_normalization_and_collision_sequence(world, name, expected):
    create_organization(world.db, OrganizationCreate(name="Alpha 2", slug="alpha-2"))
    assert unique_slug(world.db, name) == expected


@pytest.mark.parametrize("actor", [
    {"sub": "reviewer", "role": "REVIEWER"},
    {"sub": "reviewer", "role": "REVIEWER", "active": False},
    {"sub": " ", "role": "REVIEWER", "active": True},
])
def test_workflow_authorization_requires_subject_and_active_account(actor):
    with pytest.raises(workflow.WorkflowError) as error:
        workflow._require_role(actor, {"REVIEWER"}, "review")
    assert (error.value.status_code, error.value.code, error.value.message) == (
        403, "WORKFLOW_FORBIDDEN", "An active authenticated account is required.",
    )


def test_workflow_authorization_normalizes_identity_and_accepts_explicit_capability():
    actor = {"sub": " user-1 ", "role": " custom ", "active": True,
             "permissions": ["workflow:decide"]}
    assert workflow._require_role(actor, {"APPROVER"}, "decide",
                                  required_permission=Permission.WORKFLOW_DECIDE) == ("user-1", "CUSTOM")
    with pytest.raises(workflow.WorkflowError, match="Role 'CUSTOM' is not authorized to decide."):
        workflow._require_role(actor, {"APPROVER"}, "decide")


@pytest.mark.parametrize("status", [DocumentStatus.APPROVED, DocumentStatus.REJECTED, DocumentStatus.FAILED])
def test_invalid_transition_explains_allowed_states_and_duplicate_decisions(world, status):
    doc = world.document(status=status)
    with pytest.raises(workflow.WorkflowError) as error:
        workflow._validate_invalid_transition(
            doc, {DocumentStatus.SUBMITTED, DocumentStatus.IN_REVIEW}, "assign",
        )
    expected = {"current_status": status.value, "allowed_statuses": ["IN_REVIEW", "SUBMITTED"]}
    if status in {DocumentStatus.APPROVED, DocumentStatus.REJECTED}:
        expected.update(duplicate_decision=True, decision=status.value)
    assert error.value.status_code == 409
    assert error.value.code == "INVALID_STATE_TRANSITION"
    assert error.value.details == expected
    assert str(error.value) == (
        f"Cannot assign document in status '{status.value}'. Allowed statuses: IN_REVIEW, SUBMITTED."
    )


@pytest.mark.parametrize("assigned_to_me", [False, True])
@pytest.mark.parametrize("role,user_id", [("REVIEWER", "reviewer"), ("APPROVER", "approver")])
def test_queue_filters_keep_tenants_assignees_and_workflow_stages_separate(world, role, user_id, assigned_to_me):
    own_review = world.document()
    unassigned_review = world.document(status=DocumentStatus.SUBMITTED, assigned_reviewer_id=None)
    other_review = world.document(assigned_reviewer_id="other-reviewer")
    unclaimed_review = world.document(assigned_reviewer_id=None)
    own_approval = world.document(status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id="approver")
    unassigned_approval = world.document(status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id=None)
    world.document(status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id="other-approver")
    world.document(organization_id="org-b", assigned_approver_id="approver")
    world.document(organization_id="org-b", status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id="approver")
    world.document(status=DocumentStatus.APPROVED, assigned_approver_id="approver")
    actor = world.actor(role, user_id)
    expected = [own_review.id] if role == "REVIEWER" else [own_approval.id]
    if not assigned_to_me:
        expected.insert(0, unassigned_review.id if role == "REVIEWER" else unassigned_approval.id)
        if role == "REVIEWER":
            # Reviewers share queue visibility; assignment restricts workflow actions.
            expected = [unclaimed_review.id, other_review.id, *expected]
    queue = workflow.get_review_queue(world.db, actor, assigned_to_me=assigned_to_me)
    assert [item.document_id for item in queue.items] == expected
    assert queue.total == len(expected)
    assert workflow.count_review_queue(world.db, actor, assigned_to_me=assigned_to_me) == len(expected)
    if role == "APPROVER":
        approval = workflow.get_approval_queue(world.db, actor, assigned_to_me=assigned_to_me)
        assert [item.document_id for item in approval.items] == expected
        assert approval.total == len(expected)
        assert workflow.count_approval_queue(world.db, actor, assigned_to_me=assigned_to_me) == len(expected)


def test_queue_optional_filters_trim_values_and_preserve_document_fields(world):
    doc = world.document(last_decision_by="approver", last_decision_comment="Please correct",
                         last_decision_at=datetime(2026, 1, 3, tzinfo=timezone.utc))
    world.document(classification="legal")
    world.document(status=DocumentStatus.CHANGES_REQUESTED)
    queue = workflow.get_review_queue(world.db, world.actor(),
                                     status_filter=" in_review ", classification=" financial ")
    assert queue.total == 1
    item = queue.items[0]
    assert item.model_dump() == {
        "document_id": doc.id,
        **{name: getattr(doc, name) for name in type(item).model_fields if name != "document_id"},
    }
    assert workflow.get_review_queue(world.db, world.actor(), status_filter=" ", classification=" ").total == 3
    with pytest.raises(workflow.WorkflowError) as error:
        workflow.get_review_queue(world.db, world.actor(), status_filter="bogus")
    assert (error.value.status_code, error.value.code, error.value.message) == (
        422, "INVALID_QUEUE_FILTER", "Unknown document status 'bogus'.",
    )
    assert isinstance(error.value.__cause__, ValueError)


@pytest.mark.parametrize("foreign_org,document_id", [("org-b", "doc-1"), ("org-a", "missing")])
def test_scoped_workflow_lookup_rejects_missing_and_other_tenant_documents(world, foreign_org, document_id):
    world.document()
    with pytest.raises(workflow.WorkflowError) as error:
        workflow._get_scoped_document(world.db, document_id, foreign_org)
    assert (error.value.status_code, error.value.code, error.value.message) == (
        404, "DOCUMENT_NOT_FOUND", "Document was not found in your organization.",
    )


@pytest.mark.parametrize("revision,expected", [(0, 1), (3, 3)])
def test_review_comment_records_trimmed_text_actor_revision_and_audit(world, revision, expected):
    doc = world.document(revision_number=revision)
    result = workflow.add_review_comment(world.db, doc.id, world.actor(), comment="  Check tax ID. \n")
    assert (result.document_id, result.organization_id, result.author_id, result.author_role,
            result.comment, result.revision_number) == (doc.id, "org-a", "reviewer", "REVIEWER", "Check tax ID.", expected)
    audit = world.db.query(AuditEvent).one()
    assert (audit.event_type, audit.document_id, audit.organization_id, audit.actor_id,
            audit.actor_type, audit.actor_role) == (
        "REVIEW_COMMENT_ADDED", doc.id, "org-a", "reviewer", "USER", "REVIEWER",
    )
    assert (audit.from_status, audit.to_status, audit.decision, audit.reason, audit.details) == (
        "IN_REVIEW", "IN_REVIEW", None, "Check tax ID.", {"revision_number": expected},
    )
    assert audit.created_at == result.created_at
    assert doc.status == DocumentStatus.IN_REVIEW
    assert world.db.query(DocumentTransition).count() == 0


@pytest.mark.parametrize("comment", [None, "", " \t\n"])
def test_empty_review_comments_fail_without_audit_or_comment_rows(world, comment):
    doc = world.document()
    with pytest.raises(workflow.WorkflowError) as error:
        workflow.add_review_comment(world.db, doc.id, world.actor(), comment=comment)
    assert (error.value.status_code, error.value.code, error.value.message) == (
        422, "COMMENT_REQUIRED", "A non-empty review comment is required.",
    )
    assert world.db.query(ReviewComment).count() == 0
    assert world.db.query(AuditEvent).count() == 0


def test_comment_commit_failure_rolls_back_comment_and_audit(world, monkeypatch):
    doc = world.document()
    monkeypatch.setattr(world.db, "commit", Mock(side_effect=RuntimeError("commit failed")))
    with pytest.raises(RuntimeError, match="commit failed"):
        workflow.add_review_comment(world.db, doc.id, world.actor(), comment="Check totals")
    assert world.db.query(ReviewComment).count() == 0
    assert world.db.query(AuditEvent).count() == 0


def test_sidecar_sync_preserves_metadata_and_copies_workflow_fields(world, monkeypatch):
    from services.document_metadata import load_metadata, save_metadata

    doc = world.document(assigned_approver_id="approver")
    save_metadata(doc.id, {"filename": doc.filename, "ocr_text": "Invoice"}, world.storage)
    # An explicit storage argument must be used instead of resolving a default storage.
    monkeypatch.setattr(workflow, "get_document_storage", Mock(side_effect=AssertionError("wrong storage")))
    workflow._sync_sidecar_metadata(doc, storage=world.storage)
    metadata = load_metadata(doc.id, world.storage)
    assert metadata == {
        "filename": doc.filename, "ocr_text": "Invoice", "status": "IN_REVIEW",
        "assigned_reviewer_id": "reviewer", "assigned_approver_id": "approver",
        "revision_number": 3, "workflow_updated_at": doc.workflow_updated_at.isoformat(),
    }


def test_review_detail_returns_only_this_documents_evidence_and_chronological_history(world):
    doc = world.document()
    other = world.document()
    world.db.add_all([
        Extraction(document_id=doc.id, field_name="vendor", value="Acme", confidence=0.9),
        Extraction(document_id=doc.id, field_name="amount", value="42", confidence=0.8),
        Extraction(document_id=other.id, field_name="secret", value="Hidden", confidence=1.0),
        ValidationResult(document_id=doc.id, organization_id="org-a",
                         status="FAIL", issues=[{"field": "tax_id"}],
                         evidence=[{"source": "Default Baseline Rules", "page": 1}]),
    ])
    world.db.commit()
    first = workflow.add_review_comment(world.db, doc.id, world.actor(), comment="First note")
    second = workflow.add_review_comment(world.db, doc.id, world.actor(), comment="Second note")
    workflow.add_review_comment(world.db, other.id, world.actor(), comment="Other document")
    from services.document_metadata import save_metadata
    save_metadata(doc.id, {"ocr_text": "Invoice 42"}, world.storage)
    detail = workflow.get_document_review_detail(world.db, doc.id, world.actor(), storage=world.storage)
    assert detail.document.document_id == doc.id
    assert [(field.field_name, field.value, field.confidence) for field in detail.extractions] == [
        ("amount", "42", 0.8), ("vendor", "Acme", 0.9),
    ]
    assert detail.ocr_text == "Invoice 42"
    assert detail.validation.status == "FAIL"
    assert detail.validation.issues == [{"field": "tax_id"}]
    assert detail.validation.evidence == [{"source": "Default Baseline Rules", "page": 1}]
    assert [note.id for note in detail.comments] == [first.id, second.id]
    assert detail.history == []
    assert detail.policy_validation_runs == []
    assert [event.reason for event in detail.audit_events] == ["First note", "Second note"]
    trail = workflow.get_document_audit_trail(world.db, doc.id, world.actor())
    assert (trail.document_id, trail.organization_id, trail.status) == (doc.id, "org-a", DocumentStatus.IN_REVIEW)
    assert [event.model_dump() for event in trail.events] == [event.model_dump() for event in detail.audit_events]


@pytest.mark.parametrize("current,target,allowed", [
    (None, "reviewer", True), (None, "other-reviewer", False),
    ("reviewer", "other-reviewer", True), ("other-reviewer", "reviewer", False),
])
def test_reviewer_claim_and_handover_respect_current_assignment(world, current, target, allowed):
    args = (world.db, "org-a", current, "reviewer", target)
    if allowed:
        assert workflow._enforce_reassignment_rule(*args) is None
    else:
        with pytest.raises(workflow.WorkflowError) as error:
            workflow._enforce_reassignment_rule(*args)
        assert error.value.status_code == 403
        assert error.value.code == "WORKFLOW_FORBIDDEN"
        assert error.value.message == (
            "You can only assign this document to yourself." if current is None
            else "Document is currently assigned to another reviewer."
        )


def test_inactive_reviewer_assignment_can_be_claimed_by_an_active_reviewer(world):
    world.db.get(User, "other-reviewer").is_active = False
    world.db.commit()
    assert workflow._enforce_reassignment_rule(world.db, "org-a", "other-reviewer", "reviewer", "reviewer") is None


def test_workflow_clock_is_current_and_timezone_aware():
    before = datetime.now(timezone.utc)
    result = workflow._utc_now()
    after = datetime.now(timezone.utc)
    assert result.tzinfo == timezone.utc
    assert before <= result <= after


def assert_transition(world, doc, response, *, action, before, after, actor_id, actor_role,
                      comment, assigned=None, previous=None, decision=None):
    """Check the public history and persisted audit contract for a human action."""
    world.db.refresh(doc)
    transition = world.db.query(DocumentTransition).filter_by(document_id=doc.id).one()
    audit = world.db.query(AuditEvent).filter_by(document_id=doc.id).one()
    assert doc.status == after
    assert response.document_id == doc.id
    assert response.organization_id == "org-a"
    assert response.status == after
    assert response.revision_number == doc.revision_number
    assert response.comment == comment
    assert response.last_transition.id == transition.id
    assert [row.id for row in response.history] == [transition.id]
    assert (transition.document_id, transition.organization_id, transition.action,
            transition.from_status, transition.to_status, transition.actor_id,
            transition.actor_role, transition.comment, transition.assigned_to_id,
            transition.previous_assignee_id, transition.revision_number) == (
        doc.id, "org-a", action.value, before.value, after.value, actor_id, actor_role,
        comment, assigned, previous, doc.revision_number,
    )
    event_types = {
        WorkflowAction.SUBMIT: "DOCUMENT_SUBMITTED",
        WorkflowAction.RESUBMIT: "DOCUMENT_RESUBMITTED",
        WorkflowAction.ASSIGN_REVIEWER: "REVIEWER_ASSIGNED",
        WorkflowAction.REASSIGN_REVIEWER: "REVIEWER_REASSIGNED",
        WorkflowAction.REQUEST_CHANGES: "CHANGES_REQUESTED",
        WorkflowAction.SUBMIT_FOR_APPROVAL: "SUBMITTED_FOR_APPROVAL",
        WorkflowAction.APPROVE: "DOCUMENT_APPROVED", WorkflowAction.REJECT: "DOCUMENT_REJECTED",
    }
    assert (audit.event_type, audit.document_id, audit.organization_id, audit.actor_id,
            audit.actor_type, audit.actor_role, audit.from_status, audit.to_status,
            audit.decision, audit.reason, audit.details) == (
        event_types[action], doc.id, "org-a", actor_id, "USER", actor_role,
        before.value, after.value, decision, comment,
        {"action": action.value, "assigned_to_id": assigned,
         "previous_assignee_id": previous, "revision_number": doc.revision_number},
    )
    assert transition.created_at == doc.workflow_updated_at == audit.created_at
    if decision:
        assert (doc.last_decision_by, doc.last_decision_at, doc.last_decision_comment) == (
            actor_id, doc.workflow_updated_at, comment,
        )
        assert (response.last_decision_by, response.last_decision_comment, response.decision) == (
            actor_id, comment, decision,
        )


@pytest.mark.parametrize("reviewer,revision,expected_revision", [(None, 0, 1), (" reviewer ", 3, 4)])
def test_submit_persists_routing_revision_and_complete_transition_audit(world, reviewer, revision, expected_revision):
    doc = world.document(status=DocumentStatus.EXTRACTED, assigned_reviewer_id=None, revision_number=revision)
    response = workflow.submit_document(world.db, doc.id, world.actor("SUBMITTER", "submitter"),
                                        reviewer_id=reviewer, comment="  Ready for review \n", storage=world.storage)
    assert doc.revision_number == expected_revision
    assert doc.assigned_reviewer_id == ("reviewer" if reviewer else None)
    assert response.assigned_reviewer_id == doc.assigned_reviewer_id
    assert_transition(world, doc, response, action=WorkflowAction.SUBMIT,
                      before=DocumentStatus.EXTRACTED,
                      after=DocumentStatus.IN_REVIEW if reviewer else DocumentStatus.SUBMITTED,
                      actor_id="submitter", actor_role="SUBMITTER", comment="Ready for review",
                      assigned="reviewer" if reviewer else None)


@pytest.mark.parametrize("previous,target,auto_route,inactive,expected", [
    ("reviewer", None, False, False, "reviewer"),
    ("reviewer", " other-reviewer ", False, False, "other-reviewer"),
    ("reviewer", None, False, True, None),
    (None, None, False, False, None),
    (None, None, True, False, "other-reviewer"),
])
def test_resubmit_preserves_or_replaces_eligible_assignee_and_increments_revision(
    world, previous, target, auto_route, inactive, expected,
):
    # Make automatic routing deterministic: the oldest eligible member wins.
    world.db.get(User, "other-reviewer").created_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    if inactive:
        world.db.get(User, "reviewer").is_active = False
    world.db.commit()
    doc = world.document(status=DocumentStatus.CHANGES_REQUESTED, assigned_reviewer_id=previous, revision_number=0)
    response = workflow.resubmit_document(world.db, doc.id, world.actor("SUBMITTER", "submitter"),
                                          reviewer_id=target, auto_route=auto_route,
                                          comment="  Corrected \n", storage=world.storage)
    assert doc.revision_number == 2
    assert doc.assigned_reviewer_id == response.assigned_reviewer_id == expected
    assert_transition(world, doc, response, action=WorkflowAction.RESUBMIT,
                      before=DocumentStatus.CHANGES_REQUESTED,
                      after=DocumentStatus.IN_REVIEW if expected else DocumentStatus.SUBMITTED,
                      actor_id="submitter", actor_role="SUBMITTER", comment="Corrected",
                      assigned=expected, previous=previous)


@pytest.mark.parametrize("previous,target", [(None, "reviewer"), ("reviewer", "other-reviewer")])
def test_assignment_records_claim_or_handover_without_incrementing_revision(world, previous, target):
    doc = world.document(status=DocumentStatus.SUBMITTED, assigned_reviewer_id=previous, revision_number=0)
    response = workflow.assign_reviewer(world.db, doc.id, world.actor(), reviewer_id=target,
                                        comment="  Assigned \n", storage=world.storage)
    assert doc.revision_number == response.revision_number == 1
    assert doc.assigned_reviewer_id == response.assigned_reviewer_id == target
    assert_transition(world, doc, response,
                      action=WorkflowAction.ASSIGN_REVIEWER if previous is None else WorkflowAction.REASSIGN_REVIEWER,
                      before=DocumentStatus.SUBMITTED, after=DocumentStatus.IN_REVIEW,
                      actor_id="reviewer", actor_role="REVIEWER", comment="Assigned", assigned=target, previous=previous)


@pytest.mark.parametrize("pending", [False, True])
def test_request_changes_records_decision_and_releases_approval_assignment(world, pending):
    before = DocumentStatus.PENDING_APPROVAL if pending else DocumentStatus.IN_REVIEW
    doc = world.document(status=before, assigned_approver_id="approver" if pending else None)
    role, actor_id = ("APPROVER", "approver") if pending else ("REVIEWER", "reviewer")
    response = workflow.request_changes(world.db, doc.id, world.actor(role, actor_id),
                                        comment="  Fix tax ID \n", storage=world.storage)
    assert doc.assigned_approver_id is None
    assert doc.assigned_reviewer_id == "reviewer"
    assert_transition(world, doc, response, action=WorkflowAction.REQUEST_CHANGES,
                      before=before, after=DocumentStatus.CHANGES_REQUESTED,
                      actor_id=actor_id, actor_role=role, comment="Fix tax ID", decision="CHANGES_REQUESTED")


@pytest.mark.parametrize("approver", [None, " approver "])
def test_forward_for_approval_preserves_reviewer_and_records_optional_assignee(world, approver):
    doc = world.document()
    response = workflow.submit_for_approval(world.db, doc.id, world.actor(), approver_id=approver,
                                            comment="  Verified \n", storage=world.storage)
    assigned = "approver" if approver else None
    assert doc.assigned_reviewer_id == "reviewer"
    assert doc.assigned_approver_id == response.assigned_approver_id == assigned
    assert_transition(world, doc, response, action=WorkflowAction.SUBMIT_FOR_APPROVAL,
                      before=DocumentStatus.IN_REVIEW, after=DocumentStatus.PENDING_APPROVAL,
                      actor_id="reviewer", actor_role="REVIEWER", comment="Verified", assigned=assigned)


@pytest.mark.parametrize("approve,reason,comment,expected", [
    (True, "  Verified totals ", "Fallback", "Verified totals"),
    (False, " ", "  Missing tax ID ", "Missing tax ID"),
    (True, None, None, None),
])
def test_human_decision_preserves_reason_precedence_and_complete_audit(world, approve, reason, comment, expected):
    doc = world.document(status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id="approver")
    response = workflow.decide_document(world.db, doc.id, world.actor("APPROVER", "approver"),
                                        approve=approve, reason=reason, comment=comment, storage=world.storage)
    assert_transition(world, doc, response, action=WorkflowAction.APPROVE if approve else WorkflowAction.REJECT,
                      before=DocumentStatus.PENDING_APPROVAL,
                      after=DocumentStatus.APPROVED if approve else DocumentStatus.REJECTED,
                      actor_id="approver", actor_role="APPROVER", comment=expected,
                      decision="APPROVED" if approve else "REJECTED")


def test_workflow_commit_failure_rolls_back_document_transition_and_audit(world, monkeypatch):
    doc = world.document(status=DocumentStatus.EXTRACTED, assigned_reviewer_id=None, revision_number=0)
    monkeypatch.setattr(world.db, "commit", Mock(side_effect=RuntimeError("commit failed")))
    with pytest.raises(RuntimeError, match="commit failed"):
        workflow.submit_document(world.db, doc.id, world.actor("SUBMITTER", "submitter"),
                                  reviewer_id="reviewer", storage=world.storage)
    world.db.refresh(doc)
    assert doc.status == DocumentStatus.EXTRACTED
    assert doc.assigned_reviewer_id is None
    assert doc.revision_number == 0
    assert world.db.query(DocumentTransition).count() == 0
    assert world.db.query(AuditEvent).count() == 0
