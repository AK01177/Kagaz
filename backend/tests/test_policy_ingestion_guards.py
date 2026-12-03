"""Policy ingestion must reject wrong-tenant sources and record failures safely."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.document import Document
from app.models.policy import Policy, PolicyClassification, PolicyVersion, PolicyVersionStatus
from services import policy_ingestion, validation
from storage.document_storage import DocumentNotFoundError


@pytest.fixture
def policy_data():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        doc = Document(
            id="source", organization_id="org-a", uploaded_by="owner", filename="policy.pdf",
            file_type="application/pdf", file_size=10, storage_path="policy.pdf",
        )
        policy = Policy(id="policy", name="Expenses", organization_id="org-a", is_active=True)
        db.add_all([doc, policy])
        db.flush()
        version = PolicyVersion(
            id="version", policy_id=policy.id, source_document_id=doc.id,
            version="v1", status=PolicyVersionStatus.PROCESSING,
        )
        db.add(version)
        db.commit()
        yield db, doc, policy, version
    engine.dispose()


@pytest.mark.parametrize("mismatch", ["missing_org", "wrong_org", "wrong_policy", "foreign_source"])
def test_ingestion_rejects_invalid_scope_before_reading_storage(policy_data, mismatch):
    db, doc, policy, version = policy_data
    storage = Mock()
    expected_org = "org-a"
    selected_policy = policy
    if mismatch == "missing_org":
        selected_policy = SimpleNamespace(id=policy.id, organization_id=" ")
    elif mismatch == "wrong_org":
        expected_org = "org-b"
    elif mismatch == "wrong_policy":
        selected_policy = SimpleNamespace(id="different-policy", organization_id="org-a")
    else:
        doc.organization_id = "org-b"
        db.commit()

    result = policy_ingestion.ingest_policy_version(
        db, selected_policy, version, "policy.pdf", storage, expected_organization_id=expected_org,
    )

    assert result == 0
    assert version.status == PolicyVersionStatus.FAILED
    assert "rejected" in version.ingestion_error
    storage.resolve.assert_not_called()


def test_ingestion_records_missing_file_as_retryable_failure(policy_data):
    db, _, policy, version = policy_data
    storage = Mock()
    storage.resolve.side_effect = DocumentNotFoundError("source")

    assert policy_ingestion.ingest_policy_version(db, policy, version, "policy.pdf", storage) == 0
    assert version.status == PolicyVersionStatus.FAILED
    assert version.ingestion_error == "Policy text extraction failed."


def test_ingestion_rejects_file_without_readable_text(policy_data, monkeypatch):
    db, _, policy, version = policy_data
    storage = Mock()
    monkeypatch.setattr(policy_ingestion, "extract_policy_pages", lambda path: [])
    assert policy_ingestion.ingest_policy_version(db, policy, version, "policy.pdf", storage) == 0
    assert version.status == PolicyVersionStatus.FAILED
    assert "No readable text" in version.ingestion_error


@pytest.mark.parametrize("problem", ["missing_org", "wrong_policy"])
def test_text_policy_ingestion_rejects_invalid_scope(policy_data, problem):
    db, _, policy, version = policy_data
    selected = SimpleNamespace(id=policy.id, organization_id="") if problem == "missing_org" else SimpleNamespace(id="other", organization_id="org-a")
    assert policy_ingestion.index_text_policy_version(db, selected, version) == 0
    assert version.status == PolicyVersionStatus.FAILED
    assert "rejected" in version.ingestion_error


def test_failure_to_record_ingestion_error_rolls_back_and_does_not_log_private_text(caplog):
    db = Mock()
    db.query.return_value.filter_by.return_value.one.side_effect = RuntimeError("private database detail")
    def failed():
        raise RuntimeError("private policy content")

    with pytest.raises(RuntimeError, match="private database detail"):
        policy_ingestion._guarded(db, SimpleNamespace(id="version"), failed)

    assert db.rollback.call_count == 2
    assert "Could not record unexpected policy ingestion failure" in caplog.text
    assert "private policy content" not in caplog.text


def test_reindex_uses_original_source_and_organization(policy_data, monkeypatch):
    db, doc, policy, version = policy_data
    version.status = PolicyVersionStatus.ACTIVE
    version.embedding_model = "outdated-model"
    db.commit()
    ingest = Mock(return_value=4)
    monkeypatch.setattr(policy_ingestion, "ingest_policy_version", ingest)
    storage = object()

    assert policy_ingestion.reindex_stale_versions(db, storage) == {version.id: 4}
    ingest.assert_called_once_with(db, policy, version, doc.filename, storage, expected_organization_id="org-a")


@pytest.mark.parametrize("org, classification, role", [
    ("org-b", PolicyClassification.PUBLIC, "SUBMITTER"),
    ("org-a", PolicyClassification.RESTRICTED, "SUBMITTER"),
    ("org-a", PolicyClassification.INTERNAL, "UNKNOWN"),
])
def test_legacy_validation_rejects_explicit_unreadable_policy(org, classification, role):
    policy = Policy(id="p", name="Private", organization_id=org, classification=classification)
    with pytest.raises(PermissionError):
        validation.validate_document("d", "org-a", policy=policy, role=role)
