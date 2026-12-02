"""The count endpoints behind the sidebar badges must agree with the lists they summarise."""
from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.document import DocumentStatus
from tests.test_review_approval_apis import (  # noqa: F401  (fixtures + helpers)
    _auth_header,
    _create_doc,
    _fake_supabase,
    _jwt_env,
    _seed_actors,
    client,
    db_session,
)


def _seed_documents(db: Session, actors: dict[str, str]) -> None:
    org, sub = actors["org_a"], actors["submitter"]
    _create_doc(db, org, sub, status=DocumentStatus.IN_REVIEW, assigned_reviewer_id=actors["rev_1"])
    _create_doc(db, org, sub, status=DocumentStatus.SUBMITTED)
    _create_doc(db, org, sub, status=DocumentStatus.IN_REVIEW, assigned_reviewer_id=actors["rev_2"])
    _create_doc(db, org, sub, status=DocumentStatus.APPROVED, assigned_reviewer_id=actors["rev_1"])
    _create_doc(db, org, sub, status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id=actors["approver_1"])
    _create_doc(db, org, sub, status=DocumentStatus.PENDING_APPROVAL)
    _create_doc(db, org, sub, status=DocumentStatus.PENDING_APPROVAL, assigned_approver_id=actors["approver_2"])
    _create_doc(db, actors["org_b"], actors["org_b_rev"], status=DocumentStatus.SUBMITTED)


def test_review_queue_count_matches_the_list(client: TestClient, db_session: Session) -> None:
    actors = _seed_actors(db_session)
    _seed_documents(db_session, actors)
    headers = _auth_header(actors["rev_1"], actors["org_a"], "REVIEWER")

    for query in ("", "?assigned_to_me=true"):
        listed = client.get(f"/api/documents/workflow/review-queue{query}", headers=headers).json()
        counted = client.get(f"/api/documents/workflow/review-queue/count{query}", headers=headers)
        assert counted.status_code == 200
        assert counted.json() == {"total": listed["total"]}
    assert listed["total"] == 1  # last query was assigned_to_me=true


def test_approval_queue_count_matches_the_list(client: TestClient, db_session: Session) -> None:
    actors = _seed_actors(db_session)
    _seed_documents(db_session, actors)
    headers = _auth_header(actors["approver_1"], actors["org_a"], "APPROVER")

    listed = client.get("/api/documents/workflow/approval-queue", headers=headers).json()
    counted = client.get("/api/documents/workflow/approval-queue/count", headers=headers)
    assert counted.status_code == 200
    assert listed["total"] == 2  # own assigned + unassigned, not the other approver's
    assert counted.json() == {"total": listed["total"]}


def test_queue_counts_keep_the_same_permissions_as_the_lists(client: TestClient, db_session: Session) -> None:
    actors = _seed_actors(db_session)
    submitter = _auth_header(actors["submitter"], actors["org_a"], "SUBMITTER")
    reviewer = _auth_header(actors["rev_1"], actors["org_a"], "REVIEWER")

    assert client.get("/api/documents/workflow/review-queue/count", headers=submitter).status_code == 403
    assert client.get("/api/documents/workflow/approval-queue/count", headers=submitter).status_code == 403
    assert client.get("/api/documents/workflow/approval-queue/count", headers=reviewer).status_code == 403
    assert client.get("/api/documents/workflow/review-queue/count").status_code == 401


def test_document_count_matches_the_list_for_each_role(client: TestClient, db_session: Session) -> None:
    actors = _seed_actors(db_session)
    _seed_documents(db_session, actors)

    for user, role in (
        (actors["submitter"], "SUBMITTER"),
        (actors["rev_1"], "REVIEWER"),
        (actors["approver_1"], "APPROVER"),
    ):
        headers = _auth_header(user, actors["org_a"], role)
        listed = client.get("/api/documents", headers=headers).json()["documents"]
        counted = client.get("/api/documents/count", headers=headers)
        assert counted.status_code == 200, role
        assert counted.json() == {"total": len(listed)}, role
    assert client.get("/api/documents/count").status_code == 401
