"""QA-17 White-Box Integration Tests: API Routes, Auth, Health & Error Paths.

Exercises uncovered endpoint branches, permission checks, database fallbacks,
readiness probes, and failure paths across `api/*` and `app/api/routes/*`.
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api import auth as auth_api
from api import documents as documents_api
from api import health as health_api
from api import upload_limit
from app.db.base import Base
from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.invite import OrganizationInvite
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.policy import Policy, PolicyClassification, PolicyVersion, PolicyVersionStatus
from app.models.user import User
from app.models.workflow import AuditEvent
from app.schemas.extraction import InvoiceExtraction
from main import app
from services.classification import ClassificationError, ClassificationResult, DocumentCategory
from services.extraction import ExtractionError
from services.structured_extraction import StructuredExtractionError


def _make_pdf(text: str = "QA-17 API test invoice INV-101") -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, text)
    c.save()
    return buf.getvalue()


@pytest.fixture
def sqlite_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def client_with_db(sqlite_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "qa17-test-key")
    saved = app.dependency_overrides.copy()

    def _db_override():
        yield sqlite_db

    app.dependency_overrides[get_db] = _db_override
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)


# ---------------------------------------------------------------------------
# 1. Readiness Health Endpoint (api/health.py)
# ---------------------------------------------------------------------------

class TestHealthReadinessWhiteBox:
    def test_readiness_200_when_all_dependencies_healthy(self, monkeypatch):
        fake_conn = MagicMock()
        fake_engine = MagicMock()
        fake_engine.connect.return_value.__enter__.return_value = fake_conn
        fake_redis = MagicMock()
        fake_s3 = SimpleNamespace(client=MagicMock(), bucket="kagaz-docs")
        monkeypatch.setattr(health_api, "engine", fake_engine)
        monkeypatch.setattr(health_api, "get_redis", lambda: fake_redis)
        monkeypatch.setattr(health_api, "get_document_storage", lambda: fake_s3)
        monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
        resp_ok = SimpleNamespace(raise_for_status=lambda: None)
        monkeypatch.setattr(health_api.httpx, "get", lambda *a, **kw: resp_ok)

        with TestClient(app) as client:
            res = client.get("/api/health/ready")
        assert res.status_code == 200
        assert res.json() == {
            "status": "ready",
            "checks": {"database": "ok", "redis": "ok", "storage": "ok", "supabase": "ok"},
        }

    def test_readiness_503_when_probes_fail(self, monkeypatch):
        monkeypatch.setattr(health_api, "engine", None)
        monkeypatch.setattr(health_api, "get_redis", lambda: None)
        monkeypatch.setattr(health_api, "get_document_storage", lambda: SimpleNamespace())
        monkeypatch.delenv("SUPABASE_URL", raising=False)
        monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)

        with TestClient(app) as client:
            res = client.get("/api/health/ready")
        assert res.status_code == 503
        body = res.json()
        assert body["status"] == "unavailable"
        assert body["checks"]["redis"] == "not configured"
        assert body["checks"]["storage"] == "local disk"
        assert body["checks"]["database"].startswith("failed:")
        assert body["checks"]["supabase"].startswith("failed:")


# ---------------------------------------------------------------------------
# 2. Upload Limit Route & Auth Onboarding / Invite Redemption
# ---------------------------------------------------------------------------

class TestUploadLimitAndAuthWhiteBox:
    def test_upload_limit_invalid_content_length_and_streaming_exceeded(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
        saved = app.dependency_overrides.copy()
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "u1",
            "organization_id": "o1",
            "role": "SUBMITTER",
            "active": True,
            "permissions": ["documents:upload"],
        }
        monkeypatch.setattr(upload_limit, "MAX_REQUEST_BYTES", 64)
        try:
            with TestClient(app) as client:
                # Invalid content-length header triggers streaming counter -> 413 FILE_TOO_LARGE
                res = client.post(
                    "/api/documents",
                    headers={"Content-Length": "invalid-int"},
                    files={"file": ("big.pdf", b"%PDF-" + (b"x" * 200), "application/pdf")},
                )
            assert res.status_code == 413
            assert res.json()["error"]["code"] == "FILE_TOO_LARGE"
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(saved)

    def test_supabase_token_helper_and_membership_guards(self, monkeypatch):
        # Cached hit skips network
        monkeypatch.setattr(auth_api, "get_cached_user", lambda tok: {"id": "sb1", "email": "a@b.com"})
        assert auth_api._supabase_user_from_token("t1")["id"] == "sb1"

        # Cache miss -> HTTP error -> 503 AUTH_PROVIDER_UNAVAILABLE
        monkeypatch.setattr(auth_api, "get_cached_user", lambda tok: None)
        monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
        monkeypatch.setattr(auth_api.httpx, "get", MagicMock(side_effect=httpx.ConnectError("down")))
        with pytest.raises(Exception) as exc:
            auth_api._supabase_user_from_token("t2")
        assert exc.value.status_code == 503

        # Malformed Supabase JSON user -> 401 UNAUTHENTICATED
        bad_resp = SimpleNamespace(status_code=200, json=lambda: {"unexpected": True})
        monkeypatch.setattr(auth_api.httpx, "get", lambda *a, **kw: bad_resp)
        with pytest.raises(Exception) as exc2:
            auth_api._supabase_user_from_token("t3")
        assert exc2.value.status_code == 401

        # Organization & role guard helpers
        with pytest.raises(Exception) as exc3:
            auth_api.get_active_organization_id({"organization_id": "   "})
        assert exc3.value.status_code == 403

        with pytest.raises(Exception) as exc4:
            auth_api.require_organization_membership({"organization_id": ""}, "org-1")
        assert exc4.value.status_code == 403

        with pytest.raises(Exception) as exc5:
            auth_api._require_role_access({"role": "SUBMITTER"}, {"REVIEWER"}, forbidden_code="ERR", message="nope")
        assert exc5.value.status_code == 403

    def test_organization_creation_and_invite_redemption_flows(self, client_with_db, sqlite_db, monkeypatch):
        # Missing bearer token -> 401
        assert client_with_db.post("/api/auth/organizations", json={"name": "New Org"}).status_code == 401
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "KGZ-1234"}).status_code == 401

        # Unconfirmed email -> 403 EMAIL_NOT_CONFIRMED
        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {"id": "sb-u1", "email": "new@acme.com", "email_confirmed_at": None},
        )
        hdr = {"Authorization": "Bearer valid-tok"}
        assert client_with_db.post("/api/auth/organizations", json={"name": "New Org"}, headers=hdr).status_code == 403
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "KGZ-1234"}, headers=hdr).status_code == 403

        # Confirmed email -> creates org + ORG_ADMIN membership -> second create blocked (409 ALREADY_HAS_WORKSPACE)
        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {
                "id": "sb-u1",
                "email": "new@acme.com",
                "email_confirmed_at": "2026-12-01T00:00:00Z",
                "user_metadata": {"full_name": "Founder"},
            },
        )
        res_create = client_with_db.post("/api/auth/organizations", json={"name": "Acme Inc"}, headers=hdr)
        assert res_create.status_code == 201
        org_id = res_create.json()["organization_id"]
        assert client_with_db.post("/api/auth/organizations", json={"name": "Second"}, headers=hdr).status_code == 409

        # Linked to another subject -> 409 IDENTITY_ALREADY_LINKED
        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {
                "id": "sb-different",
                "email": "new@acme.com",
                "email_confirmed_at": "2026-12-01T00:00:00Z",
            },
        )
        assert client_with_db.post("/api/auth/organizations", json={"name": "Hijack"}, headers=hdr).status_code == 409

        # Invite redemption: invalid code -> 400, already member -> 409, fresh user -> 200
        founder = sqlite_db.query(User).filter(User.email == "new@acme.com").first()
        inv = OrganizationInvite(
            organization_id=org_id,
            code="KGZ-JOIN-1",
            role=MembershipRole.REVIEWER,
            created_by=founder.id,
            max_uses=5,
        )
        sqlite_db.add(inv)
        sqlite_db.commit()

        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {"id": "sb-u2", "email": "joiner@acme.com", "email_confirmed_at": "2026-12-01T00:00:00Z"},
        )
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "UNKNOWN"}, headers=hdr).status_code == 400
        ok_redeem = client_with_db.post("/api/auth/invites/redeem", json={"code": "kgz-join-1"}, headers=hdr)
        assert ok_redeem.status_code == 200
        assert ok_redeem.json()["role"] == "REVIEWER"
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "KGZ-JOIN-1"}, headers=hdr).status_code == 409


# ---------------------------------------------------------------------------
# 3. Policies & Documents Routes (api/policies.py, api/documents.py, app/api/routes/*)
# ---------------------------------------------------------------------------

class TestPoliciesAndDocumentsWhiteBox:
    def test_policies_api_404_deactivate_and_versions(self, client_with_db, sqlite_db):
        org = Organization(id="org-pol", name="Pol Org", slug="pol-org")
        sqlite_db.add(org)
        sqlite_db.commit()

        admin_identity = {
            "sub": "admin-1",
            "organization_id": "org-pol",
            "role": "ORG_ADMIN",
            "active": True,
            "permissions": ["policies:read", "policies:admin"],
        }
        app.dependency_overrides[auth_api.get_current_user] = lambda: admin_identity

        # 404 paths
        assert client_with_db.get("/api/policies/missing").status_code == 404
        assert client_with_db.put("/api/policies/missing", json={"name": "X"}).status_code == 404
        assert client_with_db.delete("/api/policies/missing").status_code == 404
        assert client_with_db.get("/api/policies/missing/versions").status_code == 404

        pol = Policy(
            id="pol-1",
            organization_id="org-pol",
            name="Expense Policy",
            domain="financial",
            classification=PolicyClassification.INTERNAL,
            current_version="v1",
            content="Max $500",
        )
        ver = PolicyVersion(policy_id="pol-1", version="v1", status=PolicyVersionStatus.ACTIVE, content="Max $500")
        sqlite_db.add_all([pol, ver])
        sqlite_db.commit()

        versions_res = client_with_db.get("/api/policies/pol-1/versions")
        assert versions_res.status_code == 200 and len(versions_res.json()) == 1

        del_res = client_with_db.delete("/api/policies/pol-1")
        assert del_res.status_code == 200 and del_res.json()["is_active"] is False

    def test_documents_db_fallback_extract_reclassify_and_validate_routes(self, client_with_db, sqlite_db, tmp_path, monkeypatch):
        org = Organization(id="org-d", name="Doc Org", slug="doc-org")
        user_sub = User(id="sub-1", email="sub1@doc.com", is_active=True)
        user_rev = User(id="rev-1", email="rev1@doc.com", is_active=True)
        sqlite_db.add_all([org, user_sub, user_rev])
        sqlite_db.flush()
        sqlite_db.add_all([
            Membership(organization_id="org-d", user_id="sub-1", role=MembershipRole.SUBMITTER, is_active=True),
            Membership(organization_id="org-d", user_id="rev-1", role=MembershipRole.REVIEWER, is_active=True),
        ])
        doc = Document(
            id="doc_db_only",
            organization_id="org-d",
            uploaded_by="sub-1",
            assigned_reviewer_id="rev-1",
            filename="inv.pdf",
            file_type="application/pdf",
            file_size=500,
            storage_path=str(tmp_path / "doc_db_only.pdf"),
            status=DocumentStatus.IN_REVIEW,
            classification="financial",
            classification_confidence=0.92,
        )
        sqlite_db.add(doc)
        sqlite_db.add(Extraction(document_id="doc_db_only", field_name="invoice_number", value="INV-500", confidence=0.98))
        sqlite_db.commit()
        (tmp_path / "doc_db_only.pdf").write_bytes(_make_pdf("Invoice INV-500 Acme $250"))

        rev_identity = {
            "sub": "rev-1",
            "organization_id": "org-d",
            "role": "REVIEWER",
            "active": True,
            "permissions": [
                "documents:read",
                "documents:correct_classification",
                "documents:read_extraction",
                "documents:run_extraction",
                "documents:validate",
            ],
        }
        app.dependency_overrides[auth_api.get_current_user] = lambda: rev_identity

        # GET /api/documents/{id} without local JSON hits DB fallback including Extractions
        meta_res = client_with_db.get("/api/documents/doc_db_only")
        assert meta_res.status_code == 200
        assert meta_res.json()["extracted_fields"] == {"invoice_number": "INV-500"}
        assert meta_res.json()["status"] == "EXTRACTED"

        # GET /api/documents/{id}/extract hits DB extraction summary fallback
        ext_get = client_with_db.get("/api/documents/doc_db_only/extract")
        assert ext_get.status_code == 200
        assert ext_get.json()["fields"] == {"invoice_number": "INV-500"}

        # Create local metadata JSON with unknown category -> POST /extract auto-classifies & handles extraction error audit
        meta_dir = tmp_path / "metadata"
        meta_dir.mkdir(exist_ok=True)
        (meta_dir / "doc_db_only.json").write_text(
            json.dumps({"document_id": "doc_db_only", "organization_id": "org-d", "submitter_id": "sub-1", "category": "unknown", "status": "UPLOADED"}),
            encoding="utf-8",
        )
        monkeypatch.setattr(documents_api, "extract_text", lambda *_a: "Invoice INV-500")
        monkeypatch.setattr(documents_api, "classify_document", lambda _t: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.94))
        monkeypatch.setattr(documents_api, "extract_structured_fields", MagicMock(side_effect=StructuredExtractionError("parse err")))

        fail_ext = client_with_db.post("/api/documents/doc_db_only/extract")
        assert fail_ext.status_code == 422
        assert sqlite_db.query(AuditEvent).filter(AuditEvent.document_id == "doc_db_only", AuditEvent.event_type == "EXTRACTION_FAILED").count() == 1

        # Reclassify failure (ClassificationError -> 422) & success with DB persistence
        monkeypatch.setattr(documents_api, "classify_document", MagicMock(side_effect=ClassificationError("offline")))
        assert client_with_db.post("/api/documents/doc_db_only/classify").status_code == 422

        fake_ext = InvoiceExtraction(
            invoice_number={"value": "INV-500", "confidence": 0.99},
            supplier_name={"value": "Acme", "confidence": 0.95},
            total_amount={"value": 250.0, "confidence": 0.97},
        )
        monkeypatch.setattr(documents_api, "classify_document", lambda _t: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.95))
        monkeypatch.setattr(documents_api, "extract_structured_fields", lambda *_a: fake_ext)
        ok_reclass = client_with_db.post("/api/documents/doc_db_only/classify")
        assert ok_reclass.status_code == 200

        # Validate endpoint: GET before validation -> 404, POST -> 200, GET -> 200 from DB
        assert client_with_db.get("/api/documents/doc_db_only/validate").status_code == 404
        val_post = client_with_db.post("/api/documents/doc_db_only/validate")
        assert val_post.status_code == 200 and val_post.json()["status"] == "PASS"
        val_get = client_with_db.get("/api/documents/doc_db_only/validate")
        assert val_get.status_code == 200 and val_get.json()["status"] == "PASS"

    def test_db_unavailable_503_guards_across_routes(self, monkeypatch):
        saved = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = lambda: None
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "admin-1",
            "organization_id": "org-1",
            "role": "ORG_ADMIN",
            "active": True,
            "permissions": [
                "documents:validate_policy",
                "assistant:query",
                "notifications:read",
                "policies:admin",
                "admin:users_manage",
            ],
        }
        try:
            with TestClient(app) as client:
                assert client.post("/api/documents/doc-1/validate-policy").status_code == 503
                assert client.post("/api/documents/doc-1/assistant", json={"question": "Why?"}).status_code == 503
                assert client.get("/api/notifications").status_code == 503
                assert client.get("/api/policies/p-1/versions").status_code == 503
                assert client.post("/api/policies/p-1/versions/v-1/retry").status_code == 503
                assert client.get("/api/admin/invites").status_code == 503
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(saved)
