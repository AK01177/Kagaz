"""QA-16: exact-behaviour tests for queues, review detail, comments and audit trail in services/workflow.py."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.models.document import DocumentStatus
from app.models.extraction import Extraction
from app.models.membership import MembershipRole
from app.models.policy_validation import PolicyValidationFinding, PolicyValidationRun
from app.models.validation import ValidationResult
from app.models.workflow import AuditEvent, ReviewComment, WorkflowAction
from services import workflow as wf
from services.audit import build_audit_event
from services.workflow import WorkflowError
from tests.qa16.workflow_world import World, wf_db, world  # noqa: F401

T0 = datetime(2024, 3, 1, tzinfo=timezone.utc)


def _err(exc):
    e = exc.value
    return e.status_code, e.code, e.message


def _ids(queue) -> list[str]:
    return [item.document_id for item in queue.items]


# ======================================================================================
# get_document_workflow
# ======================================================================================


def test_get_document_workflow_returns_state_for_permitted_actor(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, uploaded_by=world.sub, reviewer=world.rev, revision=2)
    res = wf.get_document_workflow(world.db, doc.id, world.actor(world.sub, "SUBMITTER"))
    assert res.document_id == doc.id and res.organization_id == world.org.id
    assert res.status == DocumentStatus.IN_REVIEW
    assert res.assigned_reviewer_id == world.rev.id and res.revision_number == 2
    assert res.history == []


@pytest.mark.parametrize(
    "actor_patch",
    [{"active": False}, {"active": None}, {"organization_id": ""}, {"organization_id": "   "}, {"organization_id": None}],
)
def test_get_document_workflow_requires_active_org_account(world: World, actor_patch) -> None:
    doc = world.doc(uploaded_by=world.sub)
    actor = world.actor(world.sub, "SUBMITTER")
    actor.update(actor_patch)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_workflow(world.db, doc.id, actor)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "An active organization account is required.")


def test_get_document_workflow_missing_active_key(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    actor = world.actor(world.sub, "SUBMITTER")
    del actor["active"]
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_workflow(world.db, doc.id, actor)
    assert exc.value.code == "WORKFLOW_FORBIDDEN"


def test_get_document_workflow_enforces_document_visibility(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_workflow(world.db, doc.id, world.actor(world.sub2, "SUBMITTER"))
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "You do not have access to this document.")
    with pytest.raises(WorkflowError) as exc2:  # admins cannot open documents
        wf.get_document_workflow(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"))
    assert exc2.value.code == "WORKFLOW_FORBIDDEN"


def test_get_document_workflow_is_tenant_scoped(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_workflow(world.db, doc.id, world.actor(world.other_rev, "REVIEWER", org=world.other_org))
    assert exc.value.code == "DOCUMENT_NOT_FOUND"


def test_get_document_workflow_trims_actor_fields(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    actor = world.actor(world.sub, " submitter ")
    actor["sub"] = f"  {world.sub.id} "
    actor["organization_id"] = f" {world.org.id} "
    assert wf.get_document_workflow(world.db, doc.id, actor).document_id == doc.id


# ======================================================================================
# _get_validation_summary
# ======================================================================================


def _legacy_validation(world: World, doc, **kw) -> ValidationResult:
    row = ValidationResult(
        document_id=doc.id,
        organization_id=doc.organization_id,
        status=kw.get("status", "FAIL"),
        issues=kw.get("issues", [{"rule": "TOTAL_MISMATCH", "severity": "high", "message": "bad"}]),
        evidence=kw.get("evidence", [{"source": "Default Baseline Rules", "reference": "r1"}]),
        policy_version=kw.get("policy_version"),
        validated_by=world.rev.id,
        validated_at=T0,
    )
    world.db.add(row)
    world.db.commit()
    return row


def _policy_run(world: World, doc, *, status="PASS", created: datetime = T0, summary="ok") -> PolicyValidationRun:
    run = PolicyValidationRun(
        document_id=doc.id,
        organization_id=doc.organization_id,
        requested_by=world.rev.id,
        status=status,
        summary=summary,
        retrieval_outcome="FOUND",
        policy_versions=[],
        created_at=created,
    )
    world.db.add(run)
    world.db.commit()
    return run


def test_validation_summary_none_without_records(world: World) -> None:
    doc = world.doc()
    assert wf._get_validation_summary(world.db, doc, "REVIEWER") is None


def test_validation_summary_from_legacy_baseline_record(world: World) -> None:
    doc = world.doc()
    _legacy_validation(world, doc)
    s = wf._get_validation_summary(world.db, doc, "REVIEWER")
    assert s.status == "FAIL" and s.policy_version is None
    assert s.issues == [{"rule": "TOTAL_MISMATCH", "severity": "high", "message": "bad"}]
    assert s.latest_policy_run_status is None


def test_validation_summary_hides_unreadable_legacy_record(world: World) -> None:
    doc = world.doc()
    _legacy_validation(world, doc, policy_version="v9", evidence=[{"source": "Org Policy"}])
    assert wf._get_validation_summary(world.db, doc, "REVIEWER") is None


def test_validation_summary_policy_run_only_and_latest_wins(world: World) -> None:
    doc = world.doc()
    _policy_run(world, doc, status="OLD", created=T0)
    _policy_run(world, doc, status="NEW", created=T0 + timedelta(days=1))
    _policy_run(world, doc, status="OLDER", created=T0 - timedelta(days=1))
    s = wf._get_validation_summary(world.db, doc, "REVIEWER")
    assert s.status is None and s.policy_version is None and s.issues == []
    assert s.latest_policy_run_status == "NEW"


def test_validation_summary_combines_both_and_is_scoped_by_document(world: World) -> None:
    doc, other = world.doc(), world.doc()
    _legacy_validation(world, doc, status="PASS", issues=[])
    _policy_run(world, doc, status="PASS")
    _policy_run(world, other, status="FAIL")
    s = wf._get_validation_summary(world.db, doc, "REVIEWER")
    assert (s.status, s.issues, s.latest_policy_run_status) == ("PASS", [], "PASS")


def test_workflow_response_embeds_validation_summary(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    _policy_run(world, doc, status="REVIEW_REQUIRED")
    res = wf.get_document_workflow(world.db, doc.id, world.actor(world.rev, "REVIEWER"))
    assert res.validation_summary.latest_policy_run_status == "REVIEW_REQUIRED"


# ======================================================================================
# list_eligible_reviewers
# ======================================================================================


def test_list_eligible_reviewers_exact_rows_in_creation_order(world: World) -> None:
    rows = wf.list_eligible_reviewers(world.db, world.org.id)
    assert [r.user_id for r in rows] == [world.rev.id, world.rev2.id]
    first = rows[0]
    assert first.email == world.rev.email and first.full_name == world.rev.full_name and first.role == "REVIEWER"


def test_list_eligible_reviewers_excludes_inactive_other_org_and_other_roles(world: World) -> None:
    world.user("gone1", MembershipRole.REVIEWER, user_active=False)
    world.user("gone2", MembershipRole.REVIEWER, membership_active=False)
    world.db.commit()
    ids = {r.user_id for r in wf.list_eligible_reviewers(world.db, world.org.id)}
    assert ids == {world.rev.id, world.rev2.id}
    assert [r.user_id for r in wf.list_eligible_reviewers(world.db, world.other_org.id)] == [world.other_rev.id]


def test_list_eligible_reviewers_orders_by_user_created_at(world: World) -> None:
    old = world.user("veteran", MembershipRole.REVIEWER, created_at=datetime(2001, 1, 1, tzinfo=timezone.utc))
    world.db.commit()
    assert wf.list_eligible_reviewers(world.db, world.org.id)[0].user_id == old.id


# ======================================================================================
# _to_queue_item
# ======================================================================================


def test_to_queue_item_copies_every_field(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, uploaded_by=world.sub2, reviewer=world.rev, approver=world.app, revision=4, classification="receipt", filename="r.pdf")
    doc.last_decision_by, doc.last_decision_comment, doc.last_decision_at = world.app.id, "why", T0
    doc.workflow_updated_at = T0
    world.db.commit()
    item = wf._to_queue_item(doc)
    assert item.document_id == doc.id and item.organization_id == world.org.id
    assert item.uploaded_by == world.sub2.id and item.filename == "r.pdf"
    assert item.file_type == "application/pdf" and item.file_size == 1234
    assert item.status == DocumentStatus.IN_REVIEW and item.classification == "receipt"
    assert item.classification_confidence == pytest.approx(0.9)
    assert item.assigned_reviewer_id == world.rev.id and item.assigned_approver_id == world.app.id
    assert item.revision_number == 4 and item.upload_timestamp is not None
    assert item.workflow_updated_at is not None
    assert (item.last_decision_by, item.last_decision_comment) == (world.app.id, "why")
    assert item.last_decision_at is not None


# ======================================================================================
# review queue
# ======================================================================================


def _seed_queue(world: World):
    docs = {
        "submitted": world.doc(DocumentStatus.SUBMITTED, updated_offset=1),
        "in_review_rev": world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, updated_offset=2),
        "in_review_rev2": world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev2, updated_offset=3),
        "changes": world.doc(DocumentStatus.CHANGES_REQUESTED, reviewer=world.rev, updated_offset=4),
        "pending": world.doc(DocumentStatus.PENDING_APPROVAL, reviewer=world.rev, approver=world.app, updated_offset=5),
        "pending_open": world.doc(DocumentStatus.PENDING_APPROVAL, updated_offset=6),
        "pending_other": world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app2, updated_offset=7),
        "approved": world.doc(DocumentStatus.APPROVED, updated_offset=8),
        "extracted": world.doc(DocumentStatus.EXTRACTED),
        "foreign": world.doc(DocumentStatus.SUBMITTED, org=world.other_org, updated_offset=9),
    }
    return docs


@pytest.mark.parametrize("role", ["REVIEWER", "ORG_ADMIN", "SYSTEM_ADMIN"])
def test_review_queue_shows_reviewer_statuses_newest_first(world: World, role) -> None:
    d = _seed_queue(world)
    actor = world.actor(world.rev if role == "REVIEWER" else world.admin, role)
    q = wf.get_review_queue(world.db, actor)
    assert _ids(q) == [d["changes"].id, d["in_review_rev2"].id, d["in_review_rev"].id, d["submitted"].id]
    assert q.total == 4


def test_review_queue_orders_ties_by_upload_timestamp_desc(world: World) -> None:
    a = world.doc(DocumentStatus.SUBMITTED, updated_offset=1)
    b = world.doc(DocumentStatus.SUBMITTED, updated_offset=1)
    q = wf.get_review_queue(world.db, world.actor(world.rev, "REVIEWER"))
    assert _ids(q) == [b.id, a.id]  # b was uploaded later


def test_review_queue_approver_sees_open_and_own_pending_documents_only(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_review_queue(world.db, world.actor(world.app, "APPROVER"))
    assert _ids(q) == [d["pending_open"].id, d["pending"].id]


def test_review_queue_assigned_to_me_for_reviewer(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_review_queue(world.db, world.actor(world.rev, "REVIEWER"), assigned_to_me=True)
    assert _ids(q) == [d["changes"].id, d["in_review_rev"].id]


def test_review_queue_assigned_to_me_for_approver_excludes_unassigned(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_review_queue(world.db, world.actor(world.app, "APPROVER"), assigned_to_me=True)
    assert _ids(q) == [d["pending"].id]


def test_review_queue_assigned_to_me_for_admin_matches_reviewer_or_approver(world: World) -> None:
    mine_rev = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.admin, updated_offset=1)
    world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, updated_offset=2)
    mine_app = world.doc(DocumentStatus.CHANGES_REQUESTED, approver=world.admin, updated_offset=3)
    q = wf.get_review_queue(world.db, world.actor(world.admin, "ORG_ADMIN"), assigned_to_me=True)
    assert _ids(q) == [mine_app.id, mine_rev.id]


def test_review_queue_status_filter(world: World) -> None:
    d = _seed_queue(world)
    actor = world.actor(world.rev, "REVIEWER")
    assert _ids(wf.get_review_queue(world.db, actor, status_filter="in_review")) == [d["in_review_rev2"].id, d["in_review_rev"].id]
    assert _ids(wf.get_review_queue(world.db, actor, status_filter="  SUBMITTED ")) == [d["submitted"].id]
    # a valid status outside the queue's scope yields nothing
    assert _ids(wf.get_review_queue(world.db, actor, status_filter="APPROVED")) == []
    # blank filters are ignored
    assert wf.get_review_queue(world.db, actor, status_filter="   ").total == 4
    assert wf.get_review_queue(world.db, actor, status_filter="").total == 4


def test_review_queue_invalid_status_filter(world: World) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf.get_review_queue(world.db, world.actor(world.rev, "REVIEWER"), status_filter="bogus")
    assert _err(exc) == (422, "INVALID_QUEUE_FILTER", "Unknown document status 'bogus'.")


def test_review_queue_classification_filter(world: World) -> None:
    inv = world.doc(DocumentStatus.SUBMITTED, classification="invoice", updated_offset=1)
    world.doc(DocumentStatus.SUBMITTED, classification="receipt", updated_offset=2)
    world.doc(DocumentStatus.SUBMITTED, classification=None, updated_offset=3)
    actor = world.actor(world.rev, "REVIEWER")
    assert _ids(wf.get_review_queue(world.db, actor, classification=" invoice ")) == [inv.id]
    assert wf.get_review_queue(world.db, actor, classification="  ").total == 3
    assert wf.get_review_queue(world.db, actor, classification="").total == 3


@pytest.mark.parametrize("role", ["SUBMITTER", "AUDITOR", "COMPLIANCE"])
def test_review_queue_forbidden_roles(world: World, role) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf.get_review_queue(world.db, world.actor(world.sub, role))
    assert exc.value.message == f"Role '{role}' is not authorized to view the review queue."


def test_review_queue_requires_active_actor(world: World) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf.get_review_queue(world.db, world.actor(world.rev, "REVIEWER", active=False))
    assert exc.value.code == "WORKFLOW_FORBIDDEN"


def test_review_queue_is_tenant_scoped(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_review_queue(world.db, world.actor(world.other_rev, "REVIEWER", org=world.other_org))
    assert _ids(q) == [d["foreign"].id]


def test_review_queue_items_are_complete(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub2, filename="x.pdf")
    item = wf.get_review_queue(world.db, world.actor(world.rev, "REVIEWER")).items[0]
    assert item.document_id == doc.id and item.uploaded_by == world.sub2.id and item.filename == "x.pdf"


def test_count_review_queue_matches_list_and_filters(world: World) -> None:
    _seed_queue(world)
    rev = world.actor(world.rev, "REVIEWER")
    assert wf.count_review_queue(world.db, rev) == 4
    assert wf.count_review_queue(world.db, rev, assigned_to_me=True) == 2
    assert wf.count_review_queue(world.db, world.actor(world.app, "APPROVER")) == 2
    assert wf.count_review_queue(world.db, world.actor(world.app, "APPROVER"), assigned_to_me=True) == 1
    with pytest.raises(WorkflowError):
        wf.count_review_queue(world.db, world.actor(world.sub, "SUBMITTER"))


# ======================================================================================
# approval queue
# ======================================================================================


def test_approval_queue_for_approver_open_and_own(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_approval_queue(world.db, world.actor(world.app, "APPROVER"))
    assert _ids(q) == [d["pending_open"].id, d["pending"].id] and q.total == 2


def test_approval_queue_approver_assigned_to_me(world: World) -> None:
    d = _seed_queue(world)
    q = wf.get_approval_queue(world.db, world.actor(world.app, "APPROVER"), assigned_to_me=True)
    assert _ids(q) == [d["pending"].id]


@pytest.mark.parametrize("role", ["ORG_ADMIN", "SYSTEM_ADMIN"])
def test_approval_queue_for_admins_sees_every_pending_document(world: World, role) -> None:
    d = _seed_queue(world)
    q = wf.get_approval_queue(world.db, world.actor(world.admin, role))
    assert _ids(q) == [d["pending_other"].id, d["pending_open"].id, d["pending"].id]


def test_approval_queue_admin_assigned_to_me(world: World) -> None:
    mine = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.admin)
    world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    world.doc(DocumentStatus.PENDING_APPROVAL)
    q = wf.get_approval_queue(world.db, world.actor(world.admin, "ORG_ADMIN"), assigned_to_me=True)
    assert _ids(q) == [mine.id]


def test_approval_queue_only_contains_pending_approval_in_own_org(world: World) -> None:
    d = _seed_queue(world)
    foreign = world.doc(DocumentStatus.PENDING_APPROVAL, org=world.other_org)
    ids = _ids(wf.get_approval_queue(world.db, world.actor(world.admin, "ORG_ADMIN")))
    assert foreign.id not in ids and d["approved"].id not in ids and d["submitted"].id not in ids


@pytest.mark.parametrize("role", ["SUBMITTER", "REVIEWER", "AUDITOR", "COMPLIANCE"])
def test_approval_queue_forbidden_roles(world: World, role) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf.get_approval_queue(world.db, world.actor(world.rev, role))
    assert exc.value.message == f"Role '{role}' is not authorized to view the approval queue."


def test_approval_queue_orders_newest_first(world: World) -> None:
    a = world.doc(DocumentStatus.PENDING_APPROVAL, updated_offset=1)
    b = world.doc(DocumentStatus.PENDING_APPROVAL, updated_offset=5)
    c = world.doc(DocumentStatus.PENDING_APPROVAL, updated_offset=3)
    assert _ids(wf.get_approval_queue(world.db, world.actor(world.admin, "ORG_ADMIN"))) == [b.id, c.id, a.id]


def test_count_approval_queue(world: World) -> None:
    _seed_queue(world)
    assert wf.count_approval_queue(world.db, world.actor(world.admin, "ORG_ADMIN")) == 3
    assert wf.count_approval_queue(world.db, world.actor(world.app, "APPROVER")) == 2
    assert wf.count_approval_queue(world.db, world.actor(world.app, "APPROVER"), assigned_to_me=True) == 1
    assert wf.count_approval_queue(world.db, world.actor(world.admin, "ORG_ADMIN"), assigned_to_me=True) == 0
    with pytest.raises(WorkflowError):
        wf.count_approval_queue(world.db, world.actor(world.rev, "REVIEWER"))


# ======================================================================================
# get_document_review_detail
# ======================================================================================


def _extraction(world: World, doc, name: str, value: str, conf: float) -> None:
    world.db.add(Extraction(document_id=doc.id, field_name=name, value=value, confidence=conf))
    world.db.commit()


def test_review_detail_assembles_full_context(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, uploaded_by=world.sub, reviewer=world.rev, revision=2)
    _extraction(world, doc, "vendor", "ACME", 0.8)
    _extraction(world, doc, "amount", "10.00", 0.9)
    _extraction(world, doc, "date", "2024-01-01", 0.7)
    meta_dir = world.storage.base_dir / "metadata"
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / f"{doc.id}.json").write_text(json.dumps({"ocr_text": "raw ocr"}), encoding="utf-8")
    _legacy_validation(world, doc)
    run = _policy_run(world, doc, status="PASS", summary="all good")
    wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="first")
    wf.request_changes(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="second", storage=world.storage)

    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)

    assert detail.document.document_id == doc.id and detail.document.status == DocumentStatus.CHANGES_REQUESTED
    assert [e.field_name for e in detail.extractions] == ["amount", "date", "vendor"]
    assert detail.extractions[0].value == "10.00" and detail.extractions[0].confidence == pytest.approx(0.9)
    assert detail.ocr_text == "raw ocr"
    assert detail.validation.status == "FAIL"
    assert len(detail.policy_validation_runs) == 1
    pr = detail.policy_validation_runs[0]
    assert (pr.id, pr.status, pr.summary, pr.retrieval_outcome, pr.requested_by) == (run.id, "PASS", "all good", "FOUND", world.rev.id)
    assert pr.findings == [] and pr.policy_versions == []
    assert [c.comment for c in detail.comments] == ["first"]
    assert [h.action for h in detail.history] == [WorkflowAction.REQUEST_CHANGES]
    assert [e.event_type for e in detail.audit_events] == ["REVIEW_COMMENT_ADDED", "CHANGES_REQUESTED"]


def test_review_detail_empty_sections(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert detail.extractions == [] and detail.ocr_text is None and detail.validation is None
    assert detail.policy_validation_runs == [] and detail.comments == [] and detail.history == []
    assert detail.audit_events == []


def test_review_detail_hides_unreadable_legacy_validation(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    _legacy_validation(world, doc, policy_version="v2", evidence=[{"source": "Org policy"}])
    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert detail.validation is None


def test_review_detail_policy_runs_newest_first_with_findings(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    old = _policy_run(world, doc, status="OLD", created=T0)
    new = _policy_run(world, doc, status="NEW", created=T0 + timedelta(days=1))
    world.db.add(PolicyValidationFinding(run_id=new.id, status="FAIL", requirement="Need PO", explanation="missing", field_name="po", document_value=None, confidence=0.5, source_references=[]))
    world.db.commit()
    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert [r.id for r in detail.policy_validation_runs] == [new.id, old.id]
    f = detail.policy_validation_runs[0].findings[0]
    assert (f.status, f.requirement, f.explanation, f.field_name, f.confidence) == ("FAIL", "Need PO", "missing", "po", 0.5)


def test_review_detail_comments_and_history_are_chronological(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    for text in ("a", "b", "c"):
        wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment=text)
    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert [c.comment for c in detail.comments] == ["a", "b", "c"]
    seqs = [e.sequence_no for e in detail.audit_events]
    assert seqs == sorted(seqs) and len(seqs) == 3


def test_review_detail_is_scoped_to_its_document(world: World) -> None:
    doc, other = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev), world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    _extraction(world, other, "vendor", "OTHER", 0.5)
    wf.add_review_comment(world.db, other.id, world.actor(world.rev, "REVIEWER"), comment="elsewhere")
    detail = wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "REVIEWER"), storage=world.storage)
    assert detail.extractions == [] and detail.comments == [] and detail.audit_events == []


@pytest.mark.parametrize("role", ["REVIEWER", "APPROVER"])
def test_review_detail_allowed_roles_with_access(world: World, role) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, reviewer=world.rev, approver=world.app)
    user = world.rev if role == "REVIEWER" else world.app
    assert wf.get_document_review_detail(world.db, doc.id, world.actor(user, role), storage=world.storage).document.document_id == doc.id


def test_review_detail_submitter_only_sees_own_documents(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    assert wf.get_document_review_detail(world.db, doc.id, world.actor(world.sub, "SUBMITTER"), storage=world.storage)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_review_detail(world.db, doc.id, world.actor(world.sub2, "SUBMITTER"), storage=world.storage)
    assert exc.value.message == "You do not have access to this document."


@pytest.mark.parametrize("role", ["ORG_ADMIN", "SYSTEM_ADMIN", "AUDITOR", "COMPLIANCE"])
def test_review_detail_roles_without_document_access_are_denied(world: World, role) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_review_detail(world.db, doc.id, world.actor(world.admin, role), storage=world.storage)
    assert exc.value.message == "You do not have access to this document."


def test_review_detail_unknown_role_is_not_authorized(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_review_detail(world.db, doc.id, world.actor(world.rev, "GUEST"), storage=world.storage)
    assert exc.value.message == "Role 'GUEST' is not authorized to view document review details."


def test_review_detail_cross_tenant_not_found(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_review_detail(world.db, doc.id, world.actor(world.other_rev, "REVIEWER", org=world.other_org), storage=world.storage)
    assert exc.value.code == "DOCUMENT_NOT_FOUND"


# ======================================================================================
# add_review_comment
# ======================================================================================


def test_add_review_comment_persists_comment_and_audit(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=3)
    res = wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="  looks odd  ")
    assert res.comment == "looks odd" and res.author_id == world.rev.id and res.author_role == "REVIEWER"
    assert res.document_id == doc.id and res.organization_id == world.org.id and res.revision_number == 3
    row = world.db.query(ReviewComment).one()
    assert row.id == res.id and row.comment == "looks odd" and row.revision_number == 3
    audit = world.db.query(AuditEvent).one()
    assert audit.event_type == "REVIEW_COMMENT_ADDED" and audit.actor_type == "USER"
    assert (audit.actor_id, audit.actor_role) == (world.rev.id, "REVIEWER")
    assert (audit.from_status, audit.to_status) == ("IN_REVIEW", "IN_REVIEW")
    assert audit.decision is None and audit.reason == "looks odd"
    assert audit.details == {"revision_number": 3}
    assert audit.document_id == doc.id and audit.organization_id == world.org.id
    world.db.expire_all()
    assert world.db.get(type(doc), doc.id).status == DocumentStatus.IN_REVIEW  # a comment never moves the state


@pytest.mark.parametrize("start,expected", [(0, 1), (1, 1), (6, 6)])
def test_add_review_comment_revision_floor(world: World, start, expected) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, revision=start)
    res =wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="x")
    assert res.revision_number == expected


@pytest.mark.parametrize("comment", [None, "", "   ", "\n"])
def test_add_review_comment_requires_text(world: World, comment) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment=comment)
    assert _err(exc) == (422, "COMMENT_REQUIRED", "A non-empty review comment is required.")
    assert world.db.query(ReviewComment).count() == 0 and world.db.query(AuditEvent).count() == 0


@pytest.mark.parametrize("status", sorted(wf.REVIEW_COMMENT_ALLOWED_STATUSES, key=lambda s: s.value))
def test_add_review_comment_allowed_statuses(world: World, status) -> None:
    doc = world.doc(status, reviewer=world.rev, approver=world.app)
    actor = world.actor(world.app, "APPROVER") if status == DocumentStatus.PENDING_APPROVAL else world.actor(world.rev, "REVIEWER")
    assert wf.add_review_comment(world.db, doc.id, actor, comment="x").comment == "x"


@pytest.mark.parametrize("status", [s for s in DocumentStatus if s not in wf.REVIEW_COMMENT_ALLOWED_STATUSES])
def test_add_review_comment_rejected_in_other_statuses(world: World, status) -> None:
    doc = world.doc(status, reviewer=world.rev)  # the assigned reviewer can always open it
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="x")
    assert (exc.value.status_code, exc.value.code) == (409, "INVALID_STATE_TRANSITION")
    assert exc.value.message.startswith(f"Cannot comment on document in status '{status.value}'.")
    assert world.db.query(ReviewComment).count() == 0


def test_add_review_comment_invalid_status_message(world: World) -> None:
    doc = world.doc(DocumentStatus.APPROVED, reviewer=world.rev, approver=world.app)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.app, "APPROVER"), comment="x")
    assert exc.value.status_code == 409
    assert exc.value.message.startswith("Cannot comment on document in status 'APPROVED'.")


def test_add_review_comment_other_reviewer_blocked_on_assigned_document(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.rev2, "REVIEWER"), comment="x")
    assert exc.value.message == "Document is currently assigned to another reviewer."


def test_add_review_comment_other_approver_blocked_on_assigned_document(world: World) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, approver=world.app)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.app2, "APPROVER"), comment="x")
    assert exc.value.message == "You do not have access to this document."


@pytest.mark.parametrize("role", ["SUBMITTER", "AUDITOR", "COMPLIANCE"])
def test_add_review_comment_forbidden_roles(world: World, role) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, uploaded_by=world.sub, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.sub, role), comment="x")
    assert exc.value.message == f"Role '{role}' is not authorized to submit review comments."


def test_add_review_comment_admins_have_no_document_access(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), comment="x")
    assert exc.value.message == "You do not have access to this document."


def test_add_review_comment_cross_tenant(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)
    with pytest.raises(WorkflowError) as exc:
        wf.add_review_comment(world.db, doc.id, world.actor(world.other_rev, "REVIEWER", org=world.other_org), comment="x")
    assert exc.value.code == "DOCUMENT_NOT_FOUND"


def test_add_review_comment_rolls_back_on_failure(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev)

    def boom():
        raise RuntimeError("flush failed")

    monkeypatch.setattr(world.db, "flush", boom)
    with pytest.raises(RuntimeError, match="flush failed"):
        wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="x")
    monkeypatch.undo()
    assert world.db.query(ReviewComment).count() == 0 and world.db.query(AuditEvent).count() == 0


# ======================================================================================
# get_document_audit_trail
# ======================================================================================


def test_audit_trail_returns_scoped_ordered_events(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    other = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    wf.assign_reviewer(world.db, doc.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)
    wf.add_review_comment(world.db, doc.id, world.actor(world.rev, "REVIEWER"), comment="note")
    wf.assign_reviewer(world.db, other.id, world.actor(world.admin, "ORG_ADMIN"), reviewer_id=world.rev.id, storage=world.storage)

    trail = wf.get_document_audit_trail(world.db, doc.id, world.actor(world.sub, "SUBMITTER"))
    assert trail.document_id == doc.id and trail.organization_id == world.org.id
    assert trail.status == DocumentStatus.IN_REVIEW
    assert [e.event_type for e in trail.events] == ["REVIEWER_ASSIGNED", "REVIEW_COMMENT_ADDED"]
    assert all(e.document_id == doc.id for e in trail.events)
    assert [e.sequence_no for e in trail.events] == sorted(e.sequence_no for e in trail.events)


def test_audit_trail_orders_by_created_at_then_sequence(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    for event_type, offset in (("LATE", 2), ("EARLY", 0), ("MID", 1)):
        world.db.add(
            build_audit_event(
                document_id=doc.id, organization_id=world.org.id, event_type=event_type,
                actor_id="u", actor_role="R", created_at=T0 + timedelta(days=offset),
            )
        )
    world.db.commit()
    trail = wf.get_document_audit_trail(world.db, doc.id, world.actor(world.sub, "SUBMITTER"))
    assert [e.event_type for e in trail.events] == ["EARLY", "MID", "LATE"]


def test_audit_trail_ignores_events_from_other_orgs(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    world.db.add(build_audit_event(document_id=doc.id, organization_id=world.other_org.id, event_type="LEAK", actor_id="u", actor_role="R"))
    world.db.commit()
    assert wf.get_document_audit_trail(world.db, doc.id, world.actor(world.sub, "SUBMITTER")).events == []


@pytest.mark.parametrize("role", ["REVIEWER", "APPROVER", "SUBMITTER"])
def test_audit_trail_allowed_roles(world: World, role) -> None:
    doc = world.doc(DocumentStatus.PENDING_APPROVAL, uploaded_by=world.sub, reviewer=world.rev, approver=world.app)
    user = {"REVIEWER": world.rev, "APPROVER": world.app, "SUBMITTER": world.sub}[role]
    assert wf.get_document_audit_trail(world.db, doc.id, world.actor(user, role)).document_id == doc.id


def test_audit_trail_unknown_role_and_no_access(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_audit_trail(world.db, doc.id, world.actor(world.sub, "GUEST"))
    assert exc.value.message == "Role 'GUEST' is not authorized to view document audit trail."
    with pytest.raises(WorkflowError) as exc2:
        wf.get_document_audit_trail(world.db, doc.id, world.actor(world.sub2, "SUBMITTER"))
    assert exc2.value.message == "You do not have access to this document."
    with pytest.raises(WorkflowError) as exc3:
        wf.get_document_audit_trail(world.db, doc.id, world.actor(world.auditor, "AUDITOR"))
    assert exc3.value.message == "You do not have access to this document."


def test_audit_trail_cross_tenant(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    with pytest.raises(WorkflowError) as exc:
        wf.get_document_audit_trail(world.db, doc.id, world.actor(world.other_rev, "REVIEWER", org=world.other_org))
    assert exc.value.code == "DOCUMENT_NOT_FOUND"


# ======================================================================================
# _review_policy_run / _enforce_document_read_permission
# ======================================================================================


def test_review_policy_run_maps_every_field(world: World) -> None:
    doc = world.doc()
    run = _policy_run(world, doc, status="FAIL", summary="needs work")
    out = wf._review_policy_run(world.db, run, "REVIEWER")
    assert (out.id, out.status, out.summary, out.retrieval_outcome, out.requested_by) == (
        run.id, "FAIL", "needs work", "FOUND", world.rev.id,
    )
    assert out.policy_versions == [] and out.findings == []
    assert out.created_at is not None


def test_enforce_document_read_permission(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED, uploaded_by=world.sub)
    wf._enforce_document_read_permission(doc, world.sub.id, "SUBMITTER")
    wf._enforce_document_read_permission(doc, world.rev.id, "REVIEWER")
    with pytest.raises(WorkflowError) as exc:
        wf._enforce_document_read_permission(doc, world.sub2.id, "SUBMITTER")
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "You do not have access to this document.")
