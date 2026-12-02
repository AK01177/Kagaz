"""Regression tests: status shown after review-time changes, /validate, and policy upload."""
import pytest

import api.documents as documents_api
from app.models.document import DocumentStatus
from app.models.policy import Policy
from app.schemas.extraction import ExtractedField, InvoiceExtraction


@pytest.fixture
def in_review(security_world, db_session):
    doc = security_world.doc_a1
    doc.status = DocumentStatus.IN_REVIEW
    doc.assigned_reviewer_id = security_world.reviewer_a.id
    db_session.commit()
    return security_world, doc


@pytest.fixture
def fake_processing(monkeypatch):
    extraction = InvoiceExtraction(invoice_number=ExtractedField.present("INV-1", confidence=0.9))
    monkeypatch.setattr(documents_api, "extract_text", lambda *args: "Invoice INV-1")
    monkeypatch.setattr(documents_api, "extract_structured_fields", lambda *args: extraction)


@pytest.mark.parametrize("method, path, body", [
    ("PATCH", "classification", {"category": "financial"}),
    ("POST", "extract", None),
])
def test_review_time_changes_keep_the_document_in_review(
    client, in_review, db_session, fake_processing, method, path, body
):
    world, doc = in_review

    response = client.request(method, f"/api/documents/{doc.id}/{path}",
                              headers=world.headers_for(world.reviewer_a), json=body)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IN_REVIEW"
    seen_by_owner = client.get(f"/api/documents/{doc.id}", headers=world.headers_for(world.submitter_a1))
    assert seen_by_owner.json()["status"] == "IN_REVIEW"
    db_session.refresh(doc)
    assert doc.status == DocumentStatus.IN_REVIEW


def test_validate_works_with_a_policy_that_has_no_text(client, security_world, db_session):
    world = security_world
    world.policy_a.content = None  # as for an uploaded policy file
    db_session.commit()

    response = client.post(f"/api/documents/{world.doc_a1.id}/validate",
                           headers=world.headers_for(world.submitter_a1))

    assert response.status_code == 200, response.text


def test_uploaded_policy_keeps_its_description(client, security_world, db_session, monkeypatch):
    monkeypatch.delenv("S3_POLICY_BUCKET", raising=False)

    response = client.post(
        "/api/policies/ingest",
        headers=security_world.headers_for(security_world.admin_a),
        data={"policy_name": "Travel", "version": "1.0.0", "description": "  Travel limits  "},
        files={"file": ("travel.txt", b"Meals are capped at $50 per day.", "text/plain")},
    )

    assert response.status_code == 201, response.text
    assert db_session.get(Policy, response.json()["policy_id"]).description == "Travel limits"
