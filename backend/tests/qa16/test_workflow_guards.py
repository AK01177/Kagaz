"""QA-16: exact-behaviour tests for the guard/helper functions in services/workflow.py."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.models.document import DocumentStatus
from app.models.membership import MembershipRole
from services import workflow as wf
from services.workflow import WorkflowError
from tests.qa16.workflow_world import World, wf_db, world  # noqa: F401


def _err(exc: pytest.ExceptionInfo) -> tuple:
    e = exc.value
    return e.status_code, e.code, e.message


# --- WorkflowError / simple helpers ---------------------------------------------------


def test_workflow_error_exposes_all_fields_and_defaults() -> None:
    e = WorkflowError(409, "CODE", "msg")
    assert (e.status_code, e.code, e.message, e.details) == (409, "CODE", "msg", {})
    assert str(e) == "msg"
    assert isinstance(e, Exception)
    e2 = WorkflowError(422, "C2", "m2", details={"a": 1})
    assert e2.details == {"a": 1}


def test_utc_now_is_timezone_aware_utc_and_current() -> None:
    before = datetime.now(timezone.utc)
    value = wf._utc_now()
    after = datetime.now(timezone.utc)
    assert value.tzinfo is not None and value.utcoffset().total_seconds() == 0
    assert before <= value <= after


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, None), ("", None), ("   ", None), ("\n\t", None), ("hi", "hi"), ("  hi there \n", "hi there")],
)
def test_normalize_comment(raw, expected) -> None:
    assert wf._normalize_comment(raw) == expected


# --- _require_role --------------------------------------------------------------------


def test_require_role_returns_trimmed_id_and_uppercased_role() -> None:
    actor = {"sub": "  user-1 ", "role": " reviewer ", "active": True}
    assert wf._require_role(actor, {"REVIEWER"}, "do things") == ("user-1", "REVIEWER")


@pytest.mark.parametrize(
    "actor",
    [
        {"role": "REVIEWER", "active": True},
        {"sub": None, "role": "REVIEWER", "active": True},
        {"sub": "", "role": "REVIEWER", "active": True},
        {"sub": "   ", "role": "REVIEWER", "active": True},
        {"sub": "u1", "role": "REVIEWER", "active": False},
        {"sub": "u1", "role": "REVIEWER"},
        {"sub": "u1", "role": "REVIEWER", "active": None},
    ],
)
def test_require_role_rejects_missing_identity_or_inactive(actor) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf._require_role(actor, {"REVIEWER"}, "act")
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "An active authenticated account is required.")


def test_require_role_rejects_role_outside_allowed_with_label_in_message() -> None:
    with pytest.raises(WorkflowError) as exc:
        wf._require_role({"sub": "u1", "role": "auditor", "active": True}, {"REVIEWER"}, "assign reviewers")
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Role 'AUDITOR' is not authorized to assign reviewers.")


def test_require_role_reports_unknown_for_blank_role() -> None:
    with pytest.raises(WorkflowError) as exc:
        wf._require_role({"sub": "u1", "role": "", "active": True}, {"REVIEWER"}, "act")
    assert exc.value.message == "Role 'UNKNOWN' is not authorized to act."
    with pytest.raises(WorkflowError) as exc2:
        wf._require_role({"sub": "u1", "active": True}, {"REVIEWER"}, "act")
    assert exc2.value.message == "Role 'UNKNOWN' is not authorized to act."


def test_require_role_accepts_explicit_permission_when_role_not_allowed() -> None:
    actor = {"sub": "u1", "role": "AUDITOR", "active": True, "permissions": ["workflow:decide"]}
    result = wf._require_role(actor, {"APPROVER"}, "act", required_permission=wf.Permission.WORKFLOW_DECIDE)
    assert result == ("u1", "AUDITOR")


def test_require_role_permission_does_not_help_without_it() -> None:
    actor = {"sub": "u1", "role": "AUDITOR", "active": True}
    with pytest.raises(WorkflowError):
        wf._require_role(actor, {"APPROVER"}, "act", required_permission=wf.Permission.WORKFLOW_DECIDE)
    with pytest.raises(WorkflowError):  # a permission is only consulted when one is required
        wf._require_role(
            {"sub": "u1", "role": "AUDITOR", "active": True, "permissions": ["workflow:decide"]}, {"APPROVER"}, "act"
        )


def test_require_role_checks_identity_before_role() -> None:
    with pytest.raises(WorkflowError) as exc:
        wf._require_role({"sub": "", "role": "NOPE", "active": True}, {"REVIEWER"}, "act")
    assert exc.value.message == "An active authenticated account is required."


# --- _get_scoped_document -------------------------------------------------------------


def test_get_scoped_document_returns_document_in_org(world: World) -> None:
    doc = world.doc()
    assert wf._get_scoped_document(world.db, doc.id, world.org.id).id == doc.id


def test_get_scoped_document_hides_other_org_and_unknown(world: World) -> None:
    doc = world.doc()
    for org_id, doc_id in ((world.other_org.id, doc.id), (world.org.id, "missing")):
        with pytest.raises(WorkflowError) as exc:
            wf._get_scoped_document(world.db, doc_id, org_id)
        assert _err(exc) == (404, "DOCUMENT_NOT_FOUND", "Document was not found in your organization.")


# --- _enforce_submitter_ownership -----------------------------------------------------


def test_submitter_ownership(world: World) -> None:
    doc = world.doc(uploaded_by=world.sub)
    wf._enforce_submitter_ownership(doc, world.sub.id, "SUBMITTER")
    wf._enforce_submitter_ownership(doc, world.sub2.id, "ORG_ADMIN")  # only submitters are restricted
    with pytest.raises(WorkflowError) as exc:
        wf._enforce_submitter_ownership(doc, world.sub2.id, "SUBMITTER")
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Submitters may only submit documents they uploaded.")


# --- _validate_invalid_transition -----------------------------------------------------


def test_validate_invalid_transition_allows_listed_status(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW)
    wf._validate_invalid_transition(doc, {DocumentStatus.IN_REVIEW, DocumentStatus.SUBMITTED}, "x")


def test_validate_invalid_transition_error_payload(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    with pytest.raises(WorkflowError) as exc:
        wf._validate_invalid_transition(doc, {DocumentStatus.IN_REVIEW, DocumentStatus.CHANGES_REQUESTED}, "frobnicate")
    e = exc.value
    assert e.status_code == 409 and e.code == "INVALID_STATE_TRANSITION"
    assert e.message == (
        "Cannot frobnicate document in status 'SUBMITTED'. "
        "Allowed statuses: CHANGES_REQUESTED, IN_REVIEW."
    )
    assert e.details == {"current_status": "SUBMITTED", "allowed_statuses": ["CHANGES_REQUESTED", "IN_REVIEW"]}


@pytest.mark.parametrize("terminal", [DocumentStatus.APPROVED, DocumentStatus.REJECTED])
def test_validate_invalid_transition_flags_duplicate_decision(world: World, terminal) -> None:
    doc = world.doc(terminal)
    with pytest.raises(WorkflowError) as exc:
        wf._validate_invalid_transition(doc, {DocumentStatus.PENDING_APPROVAL}, "approve")
    assert exc.value.details == {
        "current_status": terminal.value,
        "allowed_statuses": ["PENDING_APPROVAL"],
        "duplicate_decision": True,
        "decision": terminal.value,
    }


def test_validate_invalid_transition_non_terminal_has_no_duplicate_flag(world: World) -> None:
    doc = world.doc(DocumentStatus.EXTRACTED)
    with pytest.raises(WorkflowError) as exc:
        wf._validate_invalid_transition(doc, {DocumentStatus.PENDING_APPROVAL}, "approve")
    assert "duplicate_decision" not in exc.value.details and "decision" not in exc.value.details


# --- _resolve_eligible_member ---------------------------------------------------------

REV = {MembershipRole.REVIEWER}


def _resolve(world: World, target=None, **kwargs):
    return wf._resolve_eligible_member(
        world.db, world.org.id, target, kwargs.pop("allowed", REV), kwargs.pop("primary", MembershipRole.REVIEWER), **kwargs
    )


def test_resolve_returns_trimmed_target_when_eligible(world: World) -> None:
    assert _resolve(world, f"  {world.rev.id}  ") == world.rev.id


@pytest.mark.parametrize("target", [None, "", "   "])
def test_resolve_without_target_and_no_autoroute_returns_none(world: World, target) -> None:
    assert _resolve(world, target) is None
    assert _resolve(world, target, auto_route=False) is None


def test_resolve_target_error_payload_and_labels(world: World) -> None:
    with pytest.raises(WorkflowError) as exc:
        _resolve(world, "  nobody ")
    e = exc.value
    assert (e.status_code, e.code) == (422, "INELIGIBLE_REVIEWER")
    assert e.message == "User 'nobody' is not an active eligible reviewer in this organization."
    assert e.details == {"user_id": "nobody", "organization_id": world.org.id}
    with pytest.raises(WorkflowError) as exc2:
        _resolve(world, "nobody", error_code="INELIGIBLE_APPROVER", role_label="approver")
    assert exc2.value.code == "INELIGIBLE_APPROVER"
    assert exc2.value.message == "User 'nobody' is not an active eligible approver in this organization."


@pytest.mark.parametrize(
    "case", ["wrong_role", "inactive_user", "inactive_membership", "other_org"]
)
def test_resolve_rejects_ineligible_targets(world: World, case: str) -> None:
    if case == "wrong_role":
        target = world.app
    elif case == "inactive_user":
        target = world.user("ghost", MembershipRole.REVIEWER, user_active=False)
    elif case == "inactive_membership":
        target = world.user("ghost", MembershipRole.REVIEWER, membership_active=False)
    else:
        target = world.other_rev
    world.db.commit()
    with pytest.raises(WorkflowError) as exc:
        _resolve(world, target.id)
    assert exc.value.code == "INELIGIBLE_REVIEWER"


def test_resolve_auto_route_picks_oldest_matching_primary(world: World) -> None:
    # `rev` was created before `rev2`
    assert _resolve(world, None, auto_route=True) == world.rev.id


def test_resolve_auto_route_prefers_primary_role_over_older_other_role(world: World) -> None:
    older_app = world.user("oldapp", MembershipRole.APPROVER, created_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
    world.db.commit()
    both = {MembershipRole.REVIEWER, MembershipRole.APPROVER}
    assert _resolve(world, None, auto_route=True, allowed=both) == world.rev.id
    assert _resolve(world, None, auto_route=True, allowed=both, primary=MembershipRole.APPROVER) == older_app.id


def test_resolve_auto_route_falls_back_to_first_candidate_without_primary(world: World) -> None:
    older_app = world.user("oldapp", MembershipRole.APPROVER, created_at=datetime(2000, 1, 1, tzinfo=timezone.utc))
    world.db.commit()
    result = _resolve(world, None, auto_route=True, allowed={MembershipRole.APPROVER}, primary=MembershipRole.REVIEWER)
    assert result == older_app.id


def test_resolve_auto_route_ignores_inactive_and_other_org(world: World) -> None:
    for m in world.db.query(wf.Membership).filter(wf.Membership.role == MembershipRole.REVIEWER):
        m.is_active = False
    world.db.commit()
    with pytest.raises(WorkflowError) as exc:
        _resolve(world, None, auto_route=True)
    assert _err(exc) == (422, "NO_ELIGIBLE_REVIEWER", "No active eligible reviewer is available in this organization.")
    with pytest.raises(WorkflowError) as exc2:
        _resolve(world, None, auto_route=True, no_candidate_code="NO_ELIGIBLE_APPROVER", role_label="approver")
    assert exc2.value.code == "NO_ELIGIBLE_APPROVER"
    assert exc2.value.message == "No active eligible approver is available in this organization."


def test_resolve_explicit_target_wins_over_autoroute(world: World) -> None:
    assert _resolve(world, world.rev2.id, auto_route=True) == world.rev2.id


# --- _enforce_assignee_ownership ------------------------------------------------------


@pytest.mark.parametrize(
    ("actor_role", "assigned", "check_role", "raises"),
    [
        ("REVIEWER", "other", "REVIEWER", True),
        ("REVIEWER", "me", "REVIEWER", False),
        ("REVIEWER", None, "REVIEWER", False),
        ("REVIEWER", "", "REVIEWER", False),
        ("APPROVER", "other", "REVIEWER", False),
        ("ORG_ADMIN", "other", "ORG_ADMIN", False),
        ("SYSTEM_ADMIN", "other", "SYSTEM_ADMIN", False),
    ],
)
def test_enforce_assignee_ownership(actor_role, assigned, check_role, raises) -> None:
    args = ("me", actor_role, assigned, check_role, "reviewer")
    if raises:
        with pytest.raises(WorkflowError) as exc:
            wf._enforce_assignee_ownership(*args)
        assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Document is currently assigned to another reviewer.")
    else:
        wf._enforce_assignee_ownership(*args)


# --- _enforce_reassignment_rule -------------------------------------------------------


def test_reassignment_actor_already_owner_may_hand_over_to_anyone(world: World) -> None:
    wf._enforce_reassignment_rule(world.db, world.org.id, world.rev.id, world.rev.id, world.rev2.id)


def test_reassignment_unassigned_document_can_only_be_taken_by_self(world: World) -> None:
    wf._enforce_reassignment_rule(world.db, world.org.id, None, world.rev.id, world.rev.id)
    with pytest.raises(WorkflowError) as exc:
        wf._enforce_reassignment_rule(world.db, world.org.id, None, world.rev.id, world.rev2.id)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "You can only assign this document to yourself.")


def test_reassignment_blocked_while_other_reviewer_is_active(world: World) -> None:
    with pytest.raises(WorkflowError) as exc:
        wf._enforce_reassignment_rule(world.db, world.org.id, world.rev2.id, world.rev.id, world.rev.id)
    assert _err(exc) == (403, "WORKFLOW_FORBIDDEN", "Document is currently assigned to another reviewer.")


def test_reassignment_allowed_takeover_when_assignee_inactive(world: World) -> None:
    gone = world.user("gone", MembershipRole.REVIEWER, user_active=False)
    world.db.commit()
    wf._enforce_reassignment_rule(world.db, world.org.id, gone.id, world.rev.id, world.rev.id)
    with pytest.raises(WorkflowError) as exc:  # still only to themselves
        wf._enforce_reassignment_rule(world.db, world.org.id, gone.id, world.rev.id, world.rev2.id)
    assert exc.value.message == "You can only assign this document to yourself."


# --- _sync_sidecar_metadata -----------------------------------------------------------


def _write_meta(world: World, doc_id: str, payload: dict) -> None:
    path = world.storage.base_dir / "metadata" / f"{doc_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _read_meta(world: World, doc_id: str) -> dict:
    return json.loads((world.storage.base_dir / "metadata" / f"{doc_id}.json").read_text(encoding="utf-8"))


def test_sync_sidecar_mirrors_workflow_state(world: World) -> None:
    doc = world.doc(DocumentStatus.IN_REVIEW, reviewer=world.rev, approver=world.app, revision=3)
    doc.workflow_updated_at = datetime(2024, 5, 6, 7, 8, 9, tzinfo=timezone.utc)
    world.db.commit()
    _write_meta(world, doc.id, {"keep": "me", "status": "OLD"})
    wf._sync_sidecar_metadata(doc, storage=world.storage)
    meta = _read_meta(world, doc.id)
    assert meta["keep"] == "me"
    assert meta["status"] == "IN_REVIEW"
    assert meta["assigned_reviewer_id"] == world.rev.id
    assert meta["assigned_approver_id"] == world.app.id
    assert meta["revision_number"] == 3
    assert meta["workflow_updated_at"].startswith("2024-05-06T07:08:09")


def test_sync_sidecar_omits_timestamp_when_unset(world: World) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    assert doc.workflow_updated_at is None
    _write_meta(world, doc.id, {})
    wf._sync_sidecar_metadata(doc, storage=world.storage)
    meta = _read_meta(world, doc.id)
    assert "workflow_updated_at" not in meta
    assert meta["assigned_reviewer_id"] is None and meta["assigned_approver_id"] is None


def test_sync_sidecar_without_metadata_is_a_noop(world: World) -> None:
    doc = world.doc()
    wf._sync_sidecar_metadata(doc, storage=world.storage)
    assert not (world.storage.base_dir / "metadata" / f"{doc.id}.json").exists()


def test_sync_sidecar_swallows_errors(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = world.doc()
    monkeypatch.setattr(wf, "load_metadata", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    wf._sync_sidecar_metadata(doc, storage=world.storage)  # must not raise


def test_sync_sidecar_uses_default_storage_when_none_given(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = world.doc(DocumentStatus.SUBMITTED)
    _write_meta(world, doc.id, {})
    monkeypatch.setattr(wf, "get_document_storage", lambda: world.storage)
    wf._sync_sidecar_metadata(doc)
    assert _read_meta(world, doc.id)["status"] == "SUBMITTED"


# --- _load_ocr_text -------------------------------------------------------------------


def test_load_ocr_text(world: World) -> None:
    doc = world.doc()
    assert wf._load_ocr_text(doc.id, world.storage) is None
    _write_meta(world, doc.id, {"ocr_text": "  hello  "})
    assert wf._load_ocr_text(doc.id, world.storage) == "  hello  "
    _write_meta(world, doc.id, {"ocr_text": "   "})
    assert wf._load_ocr_text(doc.id, world.storage) is None
    _write_meta(world, doc.id, {"ocr_text": 5})
    assert wf._load_ocr_text(doc.id, world.storage) is None
    _write_meta(world, doc.id, {"other": "x"})
    assert wf._load_ocr_text(doc.id, world.storage) is None


def test_load_ocr_text_swallows_unreadable_metadata(world: World) -> None:
    doc = world.doc()
    (world.storage.base_dir / "metadata").mkdir(parents=True, exist_ok=True)
    (world.storage.base_dir / "metadata" / f"{doc.id}.json").write_text("{not json", encoding="utf-8")
    assert wf._load_ocr_text(doc.id, world.storage) is None


def test_load_ocr_text_uses_default_storage(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc = world.doc()
    _write_meta(world, doc.id, {"ocr_text": "via default"})
    monkeypatch.setattr(wf, "get_document_storage", lambda: world.storage)
    assert wf._load_ocr_text(doc.id, None) == "via default"
