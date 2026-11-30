"""The upload -> review -> approval pipeline, as the web app drives it."""
import pytest

from app.models.document import DocumentStatus


@pytest.fixture()
def pipeline(client, security_world, db_session):
    """Call workflow endpoints on one document that starts unsubmitted."""
    world = security_world
    doc = world.doc_a1
    doc.status = DocumentStatus.UPLOADED
    db_session.commit()

    def post(user, action, **body):
        return client.post(f"/api/documents/{doc.id}/{action}", headers=world.headers_for(user), json=body)

    def queue(user, name):
        response = client.get(f"/api/documents/workflow/{name}", headers=world.headers_for(user))
        assert response.status_code == 200
        return {item["document_id"]: item for item in response.json()["items"]}

    return world, doc, post, queue


def test_unprocessed_document_goes_all_the_way_to_approved(pipeline):
    world, doc, post, queue = pipeline

    submitted = post(world.submitter_a1, "submit", auto_route=True)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "IN_REVIEW"
    assert submitted.json()["assigned_reviewer_id"] == world.reviewer_a.id

    item = queue(world.reviewer_a, "review-queue")[doc.id]
    assert {"filename", "upload_timestamp", "classification_confidence"} <= item.keys()  # read by the UI
    assert doc.id not in queue(world.approver_a, "approval-queue")

    assert post(world.reviewer_a, "request-changes", comment="Add the date").status_code == 200
    resubmitted = post(world.submitter_a1, "resubmit", auto_route=True, comment="Added")
    assert resubmitted.json()["status"] == "IN_REVIEW"

    assert post(world.reviewer_a, "submit-for-approval", auto_route=True).status_code == 200
    assert doc.id in queue(world.approver_a, "approval-queue")
    assert post(world.approver_a, "approve").json()["status"] == "APPROVED"


@pytest.mark.parametrize("action", ["approve", "reject", "request-changes"])
def test_approver_cannot_act_before_review_is_finished(pipeline, action):
    world, _doc, post, _queue = pipeline
    post(world.submitter_a1, "submit", auto_route=True)

    response = post(world.approver_a, action, comment="x", reason="x")

    assert response.status_code in (403, 409)


def test_submitter_cannot_submit_or_resubmit_someone_elses_document(pipeline, db_session):
    world, doc, post, _queue = pipeline
    assert post(world.submitter_a2, "submit", auto_route=True).status_code == 403
    doc.status = DocumentStatus.CHANGES_REQUESTED
    db_session.commit()
    assert post(world.submitter_a2, "resubmit", auto_route=True).status_code == 403


def test_work_is_never_assigned_to_an_admin(pipeline, db_session):
    world, _doc, post, _queue = pipeline
    for membership_id in ("mem_rev_a",):
        from app.models.membership import Membership

        db_session.get(Membership, membership_id).is_active = False
    db_session.commit()

    response = post(world.submitter_a1, "submit", auto_route=True)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "NO_ELIGIBLE_REVIEWER"
