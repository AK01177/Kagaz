import io
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.policy import Policy, PolicyVersion, PolicyVersionStatus
from app.models.user import User
from main import app
from services.policy_text import SourcePage


TEST_SECRET = "policy-ingestion-test-secret-not-for-production"


def _token(organization_id: str, role: str = "ORG_ADMIN") -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": f"{role.lower()}-{organization_id}",
            "role": role,
            "organization_id": organization_id,
            "active": True,
            "iss": "kagaz",
            "aud": "kagaz-api",
            "iat": now,
            "exp": now + 300,
        },
        TEST_SECRET,
        algorithm="HS256",
    )


def _pdf(text: str = "Policy clause: expenses require approval.") -> bytes:
    stream = io.BytesIO()
    document = canvas.Canvas(stream)
    document.drawString(72, 750, text)
    document.save()
    return stream.getvalue()


def _pages(text: str) -> list[SourcePage]:
    """What extract_policy_pages returns for a file containing `text` (nothing when blank)."""
    return [SourcePage(1, text)] if text.strip() else []


def _fake_supabase_user(raw_token: str) -> dict:
    """Stand-in for Supabase Auth: the test JWT's subject doubles as the Supabase user."""
    claims = jwt.decode(raw_token, TEST_SECRET, algorithms=["HS256"], audience="kagaz-api", issuer="kagaz")
    return {"id": claims["sub"], "email": f"{claims['sub']}@kagaz.test", "email_confirmed_at": "2026-01-01"}


def _raise_embedding_error(chunks):
    raise RuntimeError("provider details stay private")


@pytest.fixture
def policy_client(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.setattr("api.auth._supabase_user_from_token", _fake_supabase_user)
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path / "documents"))
    engine = create_engine(f"sqlite:///{tmp_path / 'policy.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    org_a = Organization(id="org-a", name="Org A", slug="org-a", is_active=True)
    org_b = Organization(id="org-b", name="Org B", slug="org-b", is_active=True)
    adm_a = User(id="org_admin-org-a", email="org_admin-org-a@kagaz.test", is_active=True)
    rev_a = User(id="reviewer-org-a", email="reviewer-org-a@kagaz.test", is_active=True)
    session.add_all([org_a, org_b, adm_a, rev_a])
    session.flush()
    session.add_all([
        Membership(organization_id="org-a", user_id=adm_a.id, role=MembershipRole.ORG_ADMIN, is_active=True),
        Membership(organization_id="org-a", user_id=rev_a.id, role=MembershipRole.REVIEWER, is_active=True),
    ])
    session.commit()
    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client, session
    app.dependency_overrides.pop(get_db, None)
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_org_admin_ingests_policy_and_saves_chunk_metadata(policy_client, monkeypatch):
    client, session = policy_client
    monkeypatch.setattr(
        "services.policy_ingestion.extract_policy_pages",
        lambda path: _pages("Policy clause: expenses require approval."),
    )
    monkeypatch.setattr(
        "services.policy_ingestion.create_embeddings",
        lambda chunks: [[0.0] * 1536 for _ in chunks],
    )

    response = client.post(
        "/api/policies/ingest",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Expense Policy", "version": "v1", "domain": "finance"},
        files={"file": ("expense-policy.pdf", _pdf(), "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ACTIVE"
    assert body["chunk_count"] == 1
    chunk = session.query(Policy).filter_by(id=body["policy_id"]).first().versions[0].chunks[0]
    assert chunk.chunk_metadata["organization_id"] == "org-a"
    assert chunk.chunk_metadata["domain"] == "finance"
    assert chunk.chunk_metadata["version"] == "v1"
    assert chunk.chunk_metadata["source_document_id"] == body["source_document_id"]

    replacement = client.post(
        "/api/policies/ingest",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Expense Policy", "version": "v2", "domain": "finance"},
        files={"file": ("expense-policy-v2.pdf", _pdf("Updated policy text."), "application/pdf")},
    )
    assert replacement.status_code == 201
    versions = session.query(PolicyVersion).filter_by(policy_id=body["policy_id"]).all()
    assert {item.version: item.status.value for item in versions} == {
        "v1": "ARCHIVED",
        "v2": "ACTIVE",
    }


def test_empty_extraction_is_visible_and_retryable(policy_client, monkeypatch):
    client, session = policy_client
    monkeypatch.setattr("services.policy_ingestion.extract_policy_pages", lambda path: _pages("  "))

    response = client.post(
        "/api/policies/ingest",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Empty Policy", "version": "v1"},
        files={"file": ("empty-policy.pdf", _pdf(), "application/pdf")},
    )
    body = response.json()

    assert response.status_code == 201
    assert body["status"] == "FAILED"
    assert "No readable text" in body["ingestion_error"]

    versions = client.get(
        f"/api/policies/{body['policy_id']}/versions",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
    )
    assert versions.status_code == 200
    assert versions.json()[0]["status"] == "FAILED"

    monkeypatch.setattr(
        "services.policy_ingestion.extract_policy_pages",
        lambda path: _pages("Policy text after retry."),
    )
    monkeypatch.setattr(
        "services.policy_ingestion.create_embeddings",
        lambda chunks: [[0.0] * 1536 for _ in chunks],
    )
    retry = client.post(
        f"/api/policies/{body['policy_id']}/versions/{body['policy_version_id']}/retry",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
    )
    assert retry.status_code == 200
    assert retry.json()["status"] == "ACTIVE"
    assert session.query(PolicyVersion).filter_by(id=body["policy_version_id"]).count() == 1


def test_unexpected_ingestion_error_is_visible_and_retryable(policy_client, monkeypatch):
    client, session = policy_client
    monkeypatch.setattr(
        "services.policy_ingestion.extract_policy_pages",
        lambda path: _pages("Policy text before an embedding error."),
    )
    monkeypatch.setattr(
        "services.policy_ingestion.create_embeddings",
        _raise_embedding_error,
    )

    response = client.post(
        "/api/policies/ingest",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Retry Policy", "version": "v1"},
        files={"file": ("retry-policy.pdf", _pdf(), "application/pdf")},
    )
    body = response.json()

    assert response.status_code == 201
    assert body["status"] == "FAILED"
    assert body["ingestion_error"] == "Policy ingestion failed unexpectedly."
    assert "provider details stay private" not in body["ingestion_error"]

    monkeypatch.setattr(
        "services.policy_ingestion.create_embeddings",
        lambda chunks: [[0.0] * 1536 for _ in chunks],
    )
    retry = client.post(
        f"/api/policies/{body['policy_id']}/versions/{body['policy_version_id']}/retry",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
    )

    assert retry.status_code == 200
    assert retry.json()["status"] == "ACTIVE"
    assert session.query(PolicyVersion).filter_by(id=body["policy_version_id"]).count() == 1


def test_policy_versions_are_hidden_from_other_organizations(policy_client):
    client, session = policy_client
    source = Document(
        id="doc_org_b",
        organization_id="org-b",
        uploaded_by="admin-org-b",
        filename="private-policy.pdf",
        file_type="application/pdf",
        file_size=10,
        storage_path="private-policy.pdf",
        status=DocumentStatus.UPLOADED,
    )
    policy = Policy(
        organization_id="org-b",
        name="Private Policy",
        domain="security",
    )
    session.add_all([source, policy])
    session.flush()
    version = PolicyVersion(
        policy_id=policy.id,
        source_document_id=source.id,
        version="v1",
        status=PolicyVersionStatus.FAILED,
        ingestion_error="No readable text was extracted from the PDF.",
    )
    session.add(version)
    session.commit()
    headers = {"Authorization": f"Bearer {_token('org-a')}"}

    listing = client.get(f"/api/policies/{policy.id}/versions", headers=headers)
    retry = client.post(
        f"/api/policies/{policy.id}/versions/{version.id}/retry",
        headers=headers,
    )

    assert listing.status_code == 404
    assert retry.status_code == 404


def test_only_org_admin_can_ingest_policy(policy_client):
    client, _ = policy_client
    response = client.post(
        "/api/policies/ingest",
        headers={"Authorization": f"Bearer {_token('org-a', role='REVIEWER')}"},
        data={"policy_name": "Expense Policy", "version": "v1"},
        files={"file": ("expense-policy.pdf", _pdf(), "application/pdf")},
    )
    assert response.status_code == 403


def test_background_ingest_returns_processing_then_finishes(policy_client, monkeypatch):
    """A long policy must not hold the upload request open: it answers PROCESSING at once."""
    client, session = policy_client
    monkeypatch.setattr(
        "services.policy_ingestion.extract_policy_pages",
        lambda path: _pages("Policy clause: expenses require approval."),
    )
    monkeypatch.setattr(
        "services.policy_ingestion.create_embeddings",
        lambda chunks: [[0.0] * 1536 for _ in chunks],
    )

    response = client.post(
        "/api/policies/ingest?background=true",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Expense Policy", "version": "v1", "domain": "finance"},
        files={"file": ("expense-policy.pdf", _pdf(), "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "PROCESSING"
    assert body["chunk_count"] == 0

    # The test client runs background tasks before returning, so the job has finished by now.
    session.expire_all()
    version = session.query(PolicyVersion).filter_by(id=body["policy_version_id"]).one()
    assert version.status == PolicyVersionStatus.ACTIVE
    assert len(version.chunks) == 1

    listing = client.get(
        f"/api/policies/{body['policy_id']}/versions",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
    )
    assert listing.json()[0]["status"] == "ACTIVE"


def test_background_ingest_failure_is_recorded_on_the_version(policy_client, monkeypatch):
    client, session = policy_client
    monkeypatch.setattr(
        "services.policy_ingestion.extract_policy_pages",
        lambda path: _pages("Policy clause: expenses require approval."),
    )
    monkeypatch.setattr("services.policy_ingestion.create_embeddings", _raise_embedding_error)

    response = client.post(
        "/api/policies/ingest?background=true",
        headers={"Authorization": f"Bearer {_token('org-a')}"},
        data={"policy_name": "Expense Policy", "version": "v1", "domain": "finance"},
        files={"file": ("expense-policy.pdf", _pdf(), "application/pdf")},
    )

    assert response.json()["status"] == "PROCESSING"
    session.expire_all()
    version = session.query(PolicyVersion).filter_by(id=response.json()["policy_version_id"]).one()
    assert version.status == PolicyVersionStatus.FAILED
    assert version.ingestion_error
