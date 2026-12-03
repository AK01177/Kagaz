"""Additional authorization and failure-path checks for documents and policies."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, UploadFile
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.dml import Update

from api import auth, documents
from app.api.routes import policies
from app.models.document import DocumentStatus
from app.models.invite import OrganizationInvite
from app.models.membership import MembershipRole
from app.models.membership import Membership
from app.models.policy import PolicyClassification, PolicyVersion, PolicyVersionStatus


def test_document_list_rejects_missing_organization(db_session):
    with pytest.raises(HTTPException) as error:
        documents._visible_documents_query(db_session, {"role": "SUBMITTER", "sub": "user"})
    assert error.value.status_code == 403


@pytest.mark.parametrize("owner", [None, "", "another-user"])
def test_submitter_must_match_known_owner(owner):
    with pytest.raises(HTTPException) as error:
        documents._assert_submitter_document_owner({"role": "SUBMITTER", "sub": "owner"}, owner)
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "DOCUMENT_ACCESS_FORBIDDEN"


def test_missing_owner_metadata_uses_database_record(db_session, security_world, monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {})
    assert documents._lookup_document_owner(security_world.doc_a1.id, None, db_session) == security_world.submitter_a1.id


def test_unavailable_owner_sources_do_not_guess_an_owner(monkeypatch):
    def unavailable(*args):
        raise OSError("unavailable")
    monkeypatch.setattr(documents, "load_metadata", unavailable)
    db = Mock()
    db.query.side_effect = OSError("database unavailable")
    assert documents._lookup_document_owner("missing", None, db) is None


def test_reviewer_can_view_shared_queue_but_not_other_assigned_work(db_session, security_world):
    security_world.doc_a1.assigned_reviewer_id = security_world.reviewer_a.id
    db_session.flush()
    documents._assert_document_visible({"role": "REVIEWER", "sub": "someone-else"}, security_world.doc_a1.id, db_session)
    security_world.doc_a1.status = DocumentStatus.PENDING_APPROVAL
    db_session.flush()
    with pytest.raises(HTTPException) as error:
        documents._assert_document_visible({"role": "REVIEWER", "sub": "someone-else"}, security_world.doc_a1.id, db_session)
    assert error.value.status_code == 403


@pytest.mark.parametrize("db, expected", [(None, 503), ("missing", 404)])
def test_processing_requires_authoritative_document(db, expected, db_session):
    with pytest.raises(HTTPException) as error:
        documents._assert_processing_allowed("missing", db_session if db == "missing" else None, "org_alpha")
    assert error.value.status_code == expected


def test_document_organization_lookup_fails_closed_on_storage_error(monkeypatch):
    def unavailable(*args):
        raise OSError("storage unavailable")
    monkeypatch.setattr(documents, "load_metadata", unavailable)
    assert documents._lookup_document_org("missing", None, None) is None


def test_document_organization_lookup_fails_closed_on_database_error(monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {})
    db = Mock()
    db.query.side_effect = OSError("database unavailable")
    assert documents._lookup_document_org("missing", None, db) is None


def test_active_organization_is_normalized_and_missing_target_denied():
    identity = {"organization_id": " org-a "}
    assert auth.get_active_organization_id(identity) == "org-a"
    with pytest.raises(HTTPException) as error:
        auth.require_organization_membership(identity, " ")
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "TENANT_ACCESS_DENIED"


def test_invite_redeem_requires_available_auth_database():
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")
    with pytest.raises(HTTPException) as error:
        auth.redeem_organization_invite(auth.RedeemInviteRequest(code="TEST"), credentials, None)
    assert error.value.status_code == 503


@pytest.mark.parametrize("state, expected, code", [
    ("linked", 409, "IDENTITY_ALREADY_LINKED"),
    ("inactive", 403, "ACCOUNT_INACTIVE"),
])
def test_invite_cannot_reactivate_or_take_over_existing_account(db_session, security_world, monkeypatch,
                                                               state, expected, code):
    world = security_world
    user = world.submitter_b
    if state == "linked":
        user.provider = "supabase"
        user.provider_subject = "original-provider-id"
    else:
        user.is_active = False
        user.provider_subject = "new-provider-id"
    db_session.add(OrganizationInvite(organization_id=world.org_alpha.id, code="JOIN123", created_by=world.admin_a.id,
                                      role=MembershipRole.SUBMITTER))
    db_session.commit()
    monkeypatch.setattr(auth, "_supabase_user_from_token", lambda token: {
        "id": "new-provider-id", "email": user.email, "email_confirmed_at": "yes",
    })
    monkeypatch.setattr(auth, "check_limit", lambda *args: None)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")

    with pytest.raises(HTTPException) as error:
        auth.redeem_organization_invite(auth.RedeemInviteRequest(code="JOIN123"), credentials, db_session)
    assert error.value.status_code == expected
    assert error.value.detail["code"] == code


@pytest.mark.parametrize("failure, status, code", [
    ("claimed", 400, "INVALID_INVITE"),
    ("conflict", 409, "MEMBERSHIP_ALREADY_EXISTS"),
])
def test_invite_claim_race_rolls_back_membership(db_session, security_world, monkeypatch, failure, status, code):
    world = security_world
    user = world.submitter_b
    user.provider_subject = "provider-user"
    invite = OrganizationInvite(organization_id=world.org_alpha.id, code="RACE123", created_by=world.admin_a.id,
                                role=MembershipRole.SUBMITTER, max_uses=1)
    db_session.add(invite)
    db_session.commit()
    monkeypatch.setattr(auth, "_supabase_user_from_token", lambda token: {
        "id": "provider-user", "email": user.email, "email_confirmed_at": "yes",
    })
    monkeypatch.setattr(auth, "check_limit", lambda *args: None)
    execute = db_session.execute

    def claim_fails(statement, *args, **kwargs):
        if isinstance(statement, Update):
            if failure == "claimed":
                return SimpleNamespace(rowcount=0)
            raise IntegrityError("update invite", {}, Exception("conflict"))
        return execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", claim_fails)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")
    with pytest.raises(HTTPException) as error:
        auth.redeem_organization_invite(auth.RedeemInviteRequest(code="RACE123"), credentials, db_session)

    assert error.value.status_code == status
    assert error.value.detail["code"] == code
    assert db_session.query(Membership).filter_by(user_id=user.id, organization_id=world.org_alpha.id).first() is None
    assert db_session.get(OrganizationInvite, invite.id).uses_count == 0


def test_organization_creation_requires_auth_database(monkeypatch):
    monkeypatch.setattr(auth, "_supabase_user_from_token", lambda token: {"email_confirmed_at": "yes"})
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")
    with pytest.raises(HTTPException) as error:
        auth.create_my_organization(auth.CreateOrganizationRequest(name="New workspace"), credentials, None)
    assert error.value.status_code == 503
    assert error.value.detail["code"] == "AUTH_DATABASE_UNAVAILABLE"


def test_inactive_user_cannot_create_organization(db_session, security_world, monkeypatch):
    user = security_world.orphan_user
    user.is_active = False
    user.provider_subject = "provider-user"
    db_session.commit()
    monkeypatch.setattr(auth, "_supabase_user_from_token", lambda token: {
        "id": "provider-user", "email": user.email, "email_confirmed_at": "yes",
    })
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials="test-token")
    with pytest.raises(HTTPException) as error:
        auth.create_my_organization(auth.CreateOrganizationRequest(name="New workspace"), credentials, db_session)
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "ACCOUNT_INACTIVE"


@pytest.mark.parametrize("name,version", [("  ", "v1"), ("Policy", "  ")])
def test_policy_ingestion_rejects_blank_metadata(db_session, name, version):
    upload = UploadFile(filename="policy.txt", file=BytesIO(b"policy"))
    with pytest.raises(HTTPException) as error:
        policies._ingest_uploaded_policy(upload, name, version, None, None, PolicyClassification.INTERNAL,
                                         {"organization_id": "org_alpha"}, db_session)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "INVALID_POLICY_METADATA"


def test_policy_ingestion_requires_database():
    upload = UploadFile(filename="policy.txt", file=BytesIO(b"policy"))
    with pytest.raises(HTTPException) as error:
        policies._ingest_uploaded_policy(upload, "Policy", "v1", None, None, PolicyClassification.INTERNAL,
                                         {"organization_id": "org_alpha"}, None)
    assert error.value.status_code == 503


def test_policy_ingestion_rejects_duplicate_version(db_session, security_world):
    world = security_world
    db_session.add(PolicyVersion(policy_id=world.policy_a.id, version="v-existing", status=PolicyVersionStatus.ACTIVE))
    db_session.commit()
    upload = UploadFile(filename="policy.txt", file=BytesIO(b"policy"))
    with pytest.raises(HTTPException) as error:
        policies._ingest_uploaded_policy(upload, world.policy_a.name, "v-existing", world.policy_a.domain,
                                         world.policy_a.document_type, PolicyClassification.INTERNAL,
                                         {"organization_id": world.org_alpha.id}, db_session)
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "POLICY_VERSION_EXISTS"


def test_policy_ingestion_removes_oversized_staging_file(db_session, security_world, tmp_path, monkeypatch):
    policy_dir = tmp_path / "policy_storage"
    monkeypatch.setattr(policies, "MAX_UPLOAD_BYTES", 4)
    monkeypatch.setattr(policies, "get_policy_storage", lambda: SimpleNamespace(base_dir=policy_dir))
    upload = UploadFile(filename="policy.txt", file=BytesIO(b"12345"))
    with pytest.raises(HTTPException) as error:
        policies._ingest_uploaded_policy(upload, "Policy", "v1", None, None, PolicyClassification.INTERNAL,
                                         {"organization_id": security_world.org_alpha.id}, db_session)
    assert error.value.status_code == 413
    assert list(policy_dir.iterdir()) == []


def test_retry_rejects_non_failed_policy_version(client, security_world, db_session):
    world = security_world
    version = PolicyVersion(policy_id=world.policy_a.id, version="active", status=PolicyVersionStatus.ACTIVE)
    db_session.add(version)
    db_session.commit()
    response = client.post(f"/api/policies/{world.policy_a.id}/versions/{version.id}/retry",
                           headers=world.headers_for(world.admin_a))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "POLICY_VERSION_NOT_RETRYABLE"


def test_retry_cannot_use_another_organizations_policy(client, security_world, db_session):
    world = security_world
    version = PolicyVersion(policy_id=world.policy_b.id, version="failed", status=PolicyVersionStatus.FAILED)
    db_session.add(version)
    db_session.commit()
    response = client.post(f"/api/policies/{world.policy_b.id}/versions/{version.id}/retry",
                           headers=world.headers_for(world.admin_a))
    assert response.status_code == 404


def test_retry_rejects_source_from_another_organization(client, security_world, db_session):
    world = security_world
    version = PolicyVersion(policy_id=world.policy_a.id, source_document_id=world.doc_b.id,
                            version="failed-foreign-source", status=PolicyVersionStatus.FAILED)
    db_session.add(version)
    db_session.commit()
    response = client.post(f"/api/policies/{world.policy_a.id}/versions/{version.id}/retry",
                           headers=world.headers_for(world.admin_a))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "POLICY_SOURCE_NOT_FOUND"
    db_session.refresh(version)
    assert version.status == PolicyVersionStatus.FAILED


def test_background_policy_ingestion_does_not_run_for_missing_version(db_session, security_world, monkeypatch):
    ingest = Mock()
    monkeypatch.setattr(policies, "ingest_policy_version", ingest)
    policies._index_in_background(db_session.get_bind(), security_world.policy_a.id, "missing-version",
                                  "policy.txt", security_world.org_alpha.id)
    ingest.assert_not_called()


def test_background_policy_ingestion_hides_internal_failure(db_session, security_world, monkeypatch, caplog):
    world = security_world
    version = PolicyVersion(policy_id=world.policy_a.id, version="background", status=PolicyVersionStatus.PROCESSING)
    db_session.add(version)
    db_session.commit()
    monkeypatch.setattr(policies, "get_policy_storage", lambda: object())
    monkeypatch.setattr(policies, "ingest_policy_version", Mock(side_effect=RuntimeError("private provider details")))
    policies._index_in_background(db_session.get_bind(), world.policy_a.id, version.id, "policy.txt", world.org_alpha.id)
    assert "Background policy ingestion crashed" in caplog.text
    assert "private provider details" not in caplog.text


def test_policy_retrieve_reports_no_relevant_results(client, security_world, monkeypatch):
    from services.policy_retrieval import RetrievalResult
    monkeypatch.setattr(policies, "create_query_embedding", lambda query: [0.0])
    monkeypatch.setattr(policies, "retrieve_policy_evidence", lambda *args, **kwargs: RetrievalResult("no_results", []))
    response = client.post("/api/policies/retrieve", json={"query": "expense policy"},
                           headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 200
    assert response.json()["outcome"] == "no_results"
    assert response.json()["results"] == []


@pytest.mark.parametrize("method,suffix", [("get", ""), ("get", "/extract"), ("post", "/extract"),
                                           ("post", "/classify"), ("post", "/validate")])
def test_unknown_document_is_not_processed(client, security_world, method, suffix):
    response = getattr(client, method)(f"/api/documents/unknown-document{suffix}",
                                       headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 404


def test_metadata_fallback_reads_only_authorized_database_document(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: None)
    world = security_world
    response = client.get(f"/api/documents/{world.doc_a1.id}", headers=world.headers_for(world.submitter_a1))
    assert response.status_code == 200
    assert response.json()["extracted_fields"]["invoice_number"] == "INV-ALPHA-1"
    response = client.get(f"/api/documents/{world.doc_a1.id}", headers=world.headers_for(world.submitter_a2))
    assert response.status_code == 403


def test_metadata_owner_is_normalized(monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {"submitter_id": " owner-id "})
    assert documents._lookup_document_owner("document", None, None) == "owner-id"


def test_missing_s3_stream_returns_not_found_after_authorization(client, security_world, monkeypatch):
    class MissingS3:
        def open_stream(self, document_id):
            return None

    monkeypatch.setattr(documents, "S3DocumentStorage", MissingS3)
    monkeypatch.setattr(documents, "get_document_storage", MissingS3)
    response = client.get(f"/api/documents/{security_world.doc_a1.id}/file",
                          headers=security_world.headers_for(security_world.submitter_a1))
    assert response.status_code == 404


def test_extraction_read_uses_metadata_if_summary_unavailable(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {
        "category": "financial", "extracted_fields": {"invoice_number": "INV-TEST"},
    })
    monkeypatch.setattr("app.crud.extraction.get_document_extractions_summary",
                        Mock(side_effect=RuntimeError("database unavailable")))
    response = client.get(f"/api/documents/{security_world.doc_a1.id}/extract",
                          headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 200
    assert response.json()["fields"] == {"invoice_number": "INV-TEST"}


def test_extraction_audit_failure_does_not_hide_processing_error(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "extract_text", lambda *args: "invoice text")
    monkeypatch.setattr(documents, "extract_structured_fields", Mock(side_effect=ValueError("invalid extraction")))
    monkeypatch.setattr("services.audit.record_audit_event", Mock(side_effect=RuntimeError("audit unavailable")))
    response = client.post(f"/api/documents/{security_world.doc_a1.id}/extract",
                           headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 422
    assert "Structured extraction failed" in response.text


def test_reclassification_reports_failed_metadata_write(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "extract_text", lambda *args: "invoice text")
    monkeypatch.setattr(documents, "classify_document", lambda *args: SimpleNamespace(
        category=SimpleNamespace(value="financial"), confidence=0.9,
    ))
    monkeypatch.setattr(documents, "extract_structured_fields", Mock(side_effect=ValueError("extraction unavailable")))
    monkeypatch.setattr(documents, "save_metadata", Mock(side_effect=OSError("disk full")))
    response = client.post(f"/api/documents/{security_world.doc_a1.id}/classify",
                           headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 500
    assert "Could not update metadata" in response.text


def test_validation_lookup_failure_does_not_expose_foreign_document(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "get_validation_result", Mock(side_effect=RuntimeError("database unavailable")))
    monkeypatch.setattr(documents, "load_metadata", lambda *args: None)
    world = security_world
    response = client.get(f"/api/documents/{world.doc_b.id}/validate", headers=world.headers_for(world.submitter_a1))
    assert response.status_code == 403


def test_extraction_rejects_document_that_cannot_be_classified(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {"category": "unknown"})
    monkeypatch.setattr(documents, "extract_text", lambda *args: "invoice text")
    monkeypatch.setattr(documents, "classify_document", Mock(side_effect=RuntimeError("provider down")))
    response = client.post(f"/api/documents/{security_world.doc_a1.id}/extract",
                           headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 422
    assert "classified before extraction" in response.text


def test_extraction_reports_metadata_write_failure(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "extract_text", lambda *args: "invoice text")
    monkeypatch.setattr(documents, "extract_structured_fields", lambda *args: object())
    monkeypatch.setattr(documents, "_filter_extracted_fields", lambda result: ({"total": "10"}, {"total": 0.9}))
    monkeypatch.setattr("services.extraction_persistence.persist_extraction_result", lambda *args, **kwargs: None)
    monkeypatch.setattr(documents, "save_metadata", Mock(side_effect=OSError("disk full")))
    response = client.post(f"/api/documents/{security_world.doc_a1.id}/extract",
                           headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 500
    assert "Could not update metadata" in response.text


def test_validation_metadata_does_not_disclose_unreadable_policy(client, security_world, monkeypatch):
    monkeypatch.setattr(documents, "get_validation_result", lambda *args, **kwargs: None)
    monkeypatch.setattr(documents, "load_metadata", lambda *args: {"validation": {"policy_id": "restricted"}})
    monkeypatch.setattr(documents, "can_read_legacy_validation", lambda *args: False)
    response = client.get(f"/api/documents/{security_world.doc_a1.id}/validate",
                          headers=security_world.headers_for(security_world.submitter_a1))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "POLICY_ACCESS_FORBIDDEN"


def test_policy_record_failure_removes_stored_file(db_session, security_world, tmp_path, monkeypatch):
    policy_dir = tmp_path / "policy_storage"
    monkeypatch.setattr(policies, "get_policy_storage", lambda: SimpleNamespace(base_dir=policy_dir))
    monkeypatch.setattr(db_session, "commit", Mock(side_effect=OSError("database unavailable")))
    upload = UploadFile(filename="policy.txt", file=BytesIO(b"A policy rule"))
    with pytest.raises(HTTPException) as error:
        policies._ingest_uploaded_policy(upload, "Policy", "v1", None, None, PolicyClassification.INTERNAL,
                                         {"organization_id": security_world.org_alpha.id,
                                          "sub": security_world.admin_a.id}, db_session)
    assert error.value.status_code == 500
    assert error.value.detail["code"] == "POLICY_INGESTION_RECORD_FAILED"
    assert list(policy_dir.iterdir()) == []
