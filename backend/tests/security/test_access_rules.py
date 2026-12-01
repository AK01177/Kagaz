"""Who may see and change documents, policies and administrators."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.models.document import DocumentStatus
from app.models.membership import Membership, MembershipRole
from app.models.policy import Policy, PolicyClassification
from app.models.policy_validation import PolicyValidationFinding, PolicyValidationRun

BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(security_world):
    return security_world


def _put_in_review(db_session, doc, reviewer_id):
    doc.status = DocumentStatus.IN_REVIEW
    doc.assigned_reviewer_id = reviewer_id
    db_session.commit()


@pytest.fixture
def second_reviewer(world, db_session):
    user = world._add_user("usr_rev_a2", "rev_a2@alpha.test", "Second Reviewer")
    db_session.add(Membership(id="mem_rev_a2", user_id=user.id, organization_id=world.org_alpha.id,
                              role=MembershipRole.REVIEWER, is_active=True))
    db_session.commit()
    return user


def test_workflow_history_is_private(client, world):
    url = f"/api/documents/{world.doc_a1.id}/workflow"
    assert client.get(url, headers=world.headers_for(world.submitter_a1)).status_code == 200
    assert client.get(url, headers=world.headers_for(world.reviewer_a)).status_code == 200
    assert client.get(url, headers=world.headers_for(world.submitter_a2)).status_code == 403
    assert client.get(url, headers=world.headers_for(world.approver_a)).status_code == 403  # not at approval yet


def test_approver_cannot_comment_on_a_document_still_in_review(client, world, db_session):
    _put_in_review(db_session, world.doc_a1, world.reviewer_a.id)
    url = f"/api/documents/{world.doc_a1.id}/comments"
    assert client.post(url, headers=world.headers_for(world.approver_a), json={"comment": "x"}).status_code == 403
    assert client.post(url, headers=world.headers_for(world.reviewer_a), json={"comment": "x"}).status_code == 201


def _assign(client, world, actor, target):
    return client.post(f"/api/documents/{world.doc_a1.id}/assign",
                       headers=world.headers_for(actor), json={"reviewer_id": target.id})


def test_reviewer_cannot_take_a_colleagues_document(client, world, db_session, second_reviewer):
    _put_in_review(db_session, world.doc_a1, second_reviewer.id)
    assert _assign(client, world, world.reviewer_a, world.reviewer_a).status_code == 403
    assert _assign(client, world, world.reviewer_a, second_reviewer).status_code == 403


def test_reviewer_can_hand_over_their_own_document(client, world, db_session, second_reviewer):
    _put_in_review(db_session, world.doc_a1, world.reviewer_a.id)
    assert _assign(client, world, world.reviewer_a, second_reviewer).status_code == 200


def test_reviewer_can_claim_unassigned_but_not_route_it_to_others(client, world, second_reviewer):
    assert _assign(client, world, world.reviewer_a, second_reviewer).status_code == 403
    assert _assign(client, world, world.reviewer_a, world.reviewer_a).status_code == 200


def test_reviewer_can_take_over_from_an_inactive_reviewer(client, world, db_session, second_reviewer):
    _put_in_review(db_session, world.doc_a1, second_reviewer.id)
    db_session.get(Membership, "mem_rev_a2").is_active = False
    db_session.commit()
    assert _assign(client, world, world.reviewer_a, world.reviewer_a).status_code == 200


def test_policy_list_and_detail_respect_classification(client, world, db_session):
    db_session.add(Policy(id="pol_secret", organization_id=world.org_alpha.id, name="Board", domain="legal",
                          content="SECRET CLAUSE", classification=PolicyClassification.RESTRICTED, is_active=True))
    db_session.commit()
    for user in (world.submitter_a1, world.reviewer_a, world.approver_a):
        headers = world.headers_for(user)
        listed = client.get("/api/policies", headers=headers)
        assert listed.status_code == 200
        assert "SECRET CLAUSE" not in listed.text
        assert "pol_alpha_1" in listed.text
        assert client.get("/api/policies/pol_secret", headers=headers).status_code == 404
    admin = world.headers_for(world.admin_a)
    assert "SECRET CLAUSE" in client.get("/api/policies", headers=admin).text
    assert client.get("/api/policies/pol_secret", headers=admin).status_code == 200


def _save_check(db_session, world, classification):
    """A policy check, run by the reviewer, that used one policy of the given classification."""
    db_session.add(Policy(id="pol_checked", organization_id=world.org_alpha.id, name="Checked", domain="financial",
                          content="c", classification=classification, is_active=True))
    run = PolicyValidationRun(
        document_id=world.doc_a1.id, organization_id=world.org_alpha.id, requested_by=world.reviewer_a.id,
        status="FLAG", summary="SECRET summary", retrieval_outcome="results",
        policy_versions=[{"policy_id": "pol_checked", "policy_name": "Checked", "version": "v1"}],
    )
    run.findings = [PolicyValidationFinding(
        status="FLAG", requirement="SECRET requirement", explanation="SECRET explanation",
        field_name="invoice_number",
        source_references=[{"reference_type": "POLICY_CHUNK", "policy_id": "pol_checked", "excerpt": "SECRET quote"}],
    )]
    db_session.add(run)
    db_session.commit()


def test_saved_policy_check_hides_text_from_viewers_without_access(client, world, db_session):
    _save_check(db_session, world, PolicyClassification.REVIEWER_ONLY)
    url = f"/api/documents/{world.doc_a1.id}/review"

    submitter = client.get(url, headers=world.headers_for(world.submitter_a1))
    run = submitter.json()["policy_validation_runs"][0]
    assert "SECRET" not in submitter.text
    assert (run["status"], run["findings"][0]["status"], run["findings"][0]["field_name"]) == (
        "FLAG", "FLAG", "invoice_number")
    assert run["policy_versions"] == []
    answer = client.post(f"/api/documents/{world.doc_a1.id}/assistant/query",
                         headers=world.headers_for(world.submitter_a1), json={"question": "anything flagged?"})
    assert answer.status_code == 200
    assert "SECRET" not in answer.text

    assert "SECRET quote" in client.get(url, headers=world.headers_for(world.reviewer_a)).text


def test_saved_policy_check_is_unchanged_when_the_viewer_may_read_the_policy(client, world, db_session):
    _save_check(db_session, world, PolicyClassification.INTERNAL)
    response = client.get(f"/api/documents/{world.doc_a1.id}/review",
                          headers=world.headers_for(world.submitter_a1))
    assert "SECRET quote" in response.text
    assert "SECRET summary" in response.text


def _update(client, world, actor, target, **body):
    return client.put(f"/api/admin/users/{target.id}", headers=world.headers_for(actor), json=body)


def test_org_admin_cannot_change_a_system_admin(client, world):
    for body in ({"is_active": False}, {"role": "SUBMITTER"}, {"role": "ORG_ADMIN"}):
        response = _update(client, world, world.admin_a, world.sys_admin, **body)
        assert response.status_code == 403, body
    assert _update(client, world, world.sys_admin, world.admin_a, role="REVIEWER").status_code == 200


def test_last_admin_cannot_be_removed(client, world):
    for body in ({"is_active": False}, {"role": "SUBMITTER"}):
        response = _update(client, world, world.admin_b, world.admin_b, **body)
        assert response.status_code == 409, body
        assert response.json()["error"]["code"] == "LAST_ADMIN"


def test_admin_can_step_down_when_another_admin_exists(client, world):
    assert _update(client, world, world.admin_a, world.admin_a, role="REVIEWER").status_code == 200


@pytest.mark.parametrize("setting, expected", [("", "404 404 200"), ("true", "200 200 200")])
def test_api_docs_are_off_unless_enabled(setting, expected):
    # A separate process, because the setting is read once when the app is created.
    script = (
        "from fastapi.testclient import TestClient; from main import app; client = TestClient(app); "
        "print(*[client.get(p).status_code for p in ('/docs', '/openapi.json', '/api/health')])"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=60,
        env={**os.environ, "ENABLE_API_DOCS": setting}, check=True,
    )
    assert result.stdout.split() == expected.split()
