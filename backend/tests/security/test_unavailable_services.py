"""Failures must not reveal documents when storage or the database is unavailable."""
import pytest
from app.db.session import get_db
from main import app
from services import token_cache
from services.policy_visibility import can_read_legacy_validation
from services.extraction import ExtractionError
from services.structured_extraction import StructuredExtractionError
from storage.document_storage import DocumentNotFoundError


@pytest.mark.parametrize("path", ["/api/documents", "/api/documents/count"])
def test_document_lists_fail_closed_when_database_is_unavailable(client, security_world, path):
    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = lambda: None
    try:
        response = client.get(path, headers=security_world.headers_for(security_world.submitter_a1))
    finally:
        app.dependency_overrides[get_db] = previous
    assert response.status_code == 503


def test_authorized_document_with_missing_file_returns_not_found(client, security_world, monkeypatch):
    class MissingStorage:
        def resolve(self, document_id):
            raise DocumentNotFoundError(document_id)

    monkeypatch.setattr("api.documents.get_document_storage", lambda: MissingStorage())
    response = client.get(
        f"/api/documents/{security_world.doc_a1.id}/file",
        headers=security_world.headers_for(security_world.submitter_a1),
    )
    assert response.status_code == 404


@pytest.mark.parametrize("expiry", [None, True, "1234567890", -1])
def test_unusable_token_expiry_never_uses_cache(monkeypatch, expiry):
    import jwt
    claims = {} if expiry is None else {"exp": expiry}
    token = jwt.encode(claims, "a" * 32, algorithm="HS256")
    def unexpected_cache():
        pytest.fail("An unusable token expiry must not reach the cache")
    monkeypatch.setattr(token_cache, "get_redis", unexpected_cache)
    token_cache.cache_user(token, {"id": "user"})
    assert token_cache.get_cached_user(token) is None


@pytest.mark.parametrize("result", [
    {},
    {"evidence": [{"source": "A deleted policy"}]},
    {"evidence": [{"source": "Default Baseline Rules"}], "policy_version": "v1"},
    {"evidence": [{"source": "Default Baseline Rules"}], "issues": [{"rule": "POLICY_LIMIT"}]},
])
def test_orphaned_validation_is_hidden_unless_it_is_a_verifiable_baseline(result):
    assert not can_read_legacy_validation(None, result, "org", "SUBMITTER")


def test_baseline_validation_is_readable_without_a_policy():
    result = {"evidence": [{"source": "Default Baseline Rules"}], "issues": [{"rule": "MISSING_FIELD"}]}
    assert can_read_legacy_validation(None, result, "org", "SUBMITTER")


def test_saved_policy_validation_requires_database_and_organization():
    result = {"policy_id": "policy-1"}
    assert not can_read_legacy_validation(None, result, "org", "SUBMITTER")


def test_supabase_identity_cannot_claim_an_email_linked_to_another_account(client, security_world, monkeypatch):
    existing = security_world.submitter_a1
    monkeypatch.setattr("api.auth._supabase_user_from_token", lambda token: {
        "id": "different-supabase-subject", "email": existing.email, "email_confirmed_at": "2026-01-01",
    })

    response = client.get("/api/auth/me", headers={"Authorization": "Bearer untrusted-account"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDENTITY_ALREADY_LINKED"


def test_unreadable_metadata_returns_server_error(client, security_world):
    doc = security_world.doc_a1
    metadata = security_world.storage_dir / "metadata" / f"{doc.id}.json"
    metadata.write_text("{not valid json", encoding="utf-8")
    response = client.get(f"/api/documents/{doc.id}", headers=security_world.headers_for(security_world.submitter_a1))
    assert response.status_code == 500
    assert "Could not read metadata" in response.text


def test_document_metadata_cannot_grant_access_across_organizations(client, security_world, monkeypatch):
    world = security_world
    monkeypatch.setattr("api.documents.load_metadata", lambda *args: {
        "organization_id": world.org_alpha.id,
        "submitter_id": world.submitter_a1.id,
    })

    response = client.get(
        f"/api/documents/{world.doc_b.id}",
        headers=world.headers_for(world.submitter_a1),
    )

    assert response.status_code == 403


def test_document_metadata_is_denied_if_database_is_unavailable(client, security_world):
    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = lambda: None
    try:
        response = client.get(
            f"/api/documents/{security_world.doc_a1.id}",
            headers=security_world.headers_for(security_world.submitter_a1),
        )
    finally:
        app.dependency_overrides[get_db] = previous

    assert response.status_code == 503


def test_extraction_reports_unreadable_document(client, security_world, monkeypatch):
    def unreadable(*args):
        raise ExtractionError("unreadable")
    monkeypatch.setattr("api.documents.extract_text", unreadable)
    doc = security_world.doc_a1
    response = client.post(f"/api/documents/{doc.id}/extract", headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 422
    assert "Text extraction failed" in response.text


def test_extraction_reports_failed_structured_processing(client, security_world, monkeypatch):
    monkeypatch.setattr("api.documents.extract_text", lambda *args: "Invoice text")
    def failed(*args):
        raise StructuredExtractionError("provider unavailable")
    monkeypatch.setattr("api.documents.extract_structured_fields", failed)
    doc = security_world.doc_a1
    response = client.post(f"/api/documents/{doc.id}/extract", headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 422
    assert "Structured extraction failed" in response.text


def test_classification_reports_unexpected_provider_failure(client, security_world, monkeypatch):
    monkeypatch.setattr("api.documents.extract_text", lambda *args: "Invoice text")
    def failed(*args):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr("api.documents.classify_document", failed)
    doc = security_world.doc_a1
    response = client.post(f"/api/documents/{doc.id}/classify", headers=security_world.headers_for(security_world.reviewer_a))
    assert response.status_code == 500
    assert "Classification failed" in response.text


def test_classification_does_not_report_success_if_metadata_write_fails(client, security_world, monkeypatch):
    def fail_write(*args, **kwargs):
        raise OSError("storage unavailable")
    monkeypatch.setattr("api.documents.save_metadata", fail_write)
    monkeypatch.setattr("api.documents.extract_text", lambda *args: "Invoice text")
    monkeypatch.setattr("api.documents.extract_structured_fields", lambda *args: None)
    doc = security_world.doc_a1
    response = client.patch(
        f"/api/documents/{doc.id}/classification", headers=security_world.headers_for(security_world.reviewer_a),
        json={"category": "financial"},
    )
    assert response.status_code == 500
    assert "Could not update document metadata" in response.text
