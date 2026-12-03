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


# ---------------------------------------------------------------------------
# 4. Extended White-Box API Edges: Documents List/File, Admin, Policies & Auth (QA-17)
# ---------------------------------------------------------------------------

class TestExtendedApiRoutesWhiteBox:
    def test_list_count_and_download_documents_paths(self, client_with_db, sqlite_db, tmp_path, monkeypatch):
        org = Organization(id="org-l", name="List Org", slug="list-org")
        other_org = Organization(id="org-other", name="Other Org", slug="other-org")
        u_sub = User(id="sub-l", email="subl@x.com", is_active=True)
        u_rev = User(id="rev-l", email="revl@x.com", is_active=True)
        u_app = User(id="app-l", email="appl@x.com", is_active=True)
        sqlite_db.add_all([org, other_org, u_sub, u_rev, u_app])
        sqlite_db.flush()

        doc = Document(
            id="doc-list-1",
            organization_id="org-l",
            uploaded_by="sub-l",
            assigned_reviewer_id="rev-l",
            assigned_approver_id="app-l",
            filename="inv.pdf",
            file_type="application/pdf",
            file_size=123,
            storage_path=str(tmp_path / "doc-list-1.pdf"),
            status=DocumentStatus.PENDING_APPROVAL,
            classification="financial",
            classification_confidence=0.9,
        )
        sqlite_db.add(doc)
        sqlite_db.commit()
        (tmp_path / "doc-list-1.pdf").write_bytes(_make_pdf("List download test"))

        # Empty organization_id -> 403
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "sub-l", "organization_id": "", "role": "SUBMITTER", "active": True, "permissions": ["documents:read"]
        }
        assert client_with_db.get("/api/documents").status_code == 403

        # SUBMITTER, REVIEWER, APPROVER document list & count queries
        for role, uid in [("SUBMITTER", "sub-l"), ("REVIEWER", "rev-l"), ("APPROVER", "app-l")]:
            app.dependency_overrides[auth_api.get_current_user] = lambda r=role, u=uid: {
                "sub": u, "organization_id": "org-l", "role": r, "active": True, "permissions": ["documents:read"]
            }
            list_res = client_with_db.get("/api/documents")
            expected_count = 0 if role == "REVIEWER" else 1
            assert list_res.status_code == 200 and len(list_res.json()["documents"]) == expected_count
            cnt_res = client_with_db.get("/api/documents/count")
            assert cnt_res.status_code == 200 and cnt_res.json()["total"] == expected_count

        # Download file 404 missing, 403 wrong reviewer, 200 happy path
        assert client_with_db.get("/api/documents/missing-doc/file").status_code == 404

        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "other-rev", "organization_id": "org-l", "role": "REVIEWER", "active": True, "permissions": ["documents:read"]
        }
        assert client_with_db.get("/api/documents/doc-list-1/file").status_code == 403

        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "sub-l", "organization_id": "org-l", "role": "SUBMITTER", "active": True, "permissions": ["documents:read"]
        }
        dl_res = client_with_db.get("/api/documents/doc-list-1/file")
        assert dl_res.status_code == 200 and dl_res.headers["content-type"] == "application/pdf"

        # 503 when db is None on list & count
        saved_db = app.dependency_overrides[get_db]
        app.dependency_overrides[get_db] = lambda: None
        assert client_with_db.get("/api/documents").status_code == 503
        assert client_with_db.get("/api/documents/count").status_code == 503
        app.dependency_overrides[get_db] = saved_db

    def test_documents_error_and_fallback_edge_branches(self, client_with_db, sqlite_db, tmp_path, monkeypatch):
        org = Organization(id="org-e", name="Err Org", slug="err-org")
        owner = User(id="sub-e", email="sube@x.com", is_active=True)
        reviewer = User(id="rev-e", email="reve@x.com", is_active=True)
        sqlite_db.add_all([org, owner, reviewer])
        sqlite_db.flush()
        sqlite_db.add(Document(
            id="doc_e1", organization_id="org-e", uploaded_by="sub-e", assigned_reviewer_id="rev-e",
            filename="doc_e1.pdf", file_type="application/pdf", file_size=1,
            storage_path=str(tmp_path / "doc_e1.pdf"), status=DocumentStatus.UPLOADED,
        ))
        sqlite_db.commit()

        meta_dir = tmp_path / "metadata"
        meta_dir.mkdir(exist_ok=True)
        (meta_dir / "doc_bad_json.json").write_text("{corrupt json", encoding="utf-8")

        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "rev-e",
            "organization_id": "org-e",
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

        # Corrupt JSON metadata -> 500
        assert client_with_db.get("/api/documents/doc_bad_json").status_code == 500
        assert client_with_db.post("/api/documents/doc_bad_json/classify").status_code == 500

        # Missing docs -> 404
        assert client_with_db.post("/api/documents/missing-doc/classify").status_code == 404
        assert client_with_db.post("/api/documents/missing-doc/validate").status_code == 404

        # Extract errors: ExtractionError -> 422, unknown category classification failure -> 422, save_metadata crash -> 500
        (meta_dir / "doc_e1.json").write_text(
            json.dumps({"document_id": "doc_e1", "organization_id": "org-e", "submitter_id": "sub-e", "category": "unknown", "status": "UPLOADED"}),
            encoding="utf-8",
        )
        monkeypatch.setattr(documents_api, "extract_text", MagicMock(side_effect=ExtractionError("unreadable")))
        assert client_with_db.post("/api/documents/doc_e1/extract").status_code == 422

        monkeypatch.setattr(documents_api, "extract_text", lambda *_a: "text")
        monkeypatch.setattr(documents_api, "classify_document", MagicMock(side_effect=ClassificationError("fail")))
        assert client_with_db.post("/api/documents/doc_e1/extract").status_code == 422

        # ClassificationError skipped or unexpected exception -> 500 in /classify
        monkeypatch.setattr(documents_api, "classify_document", MagicMock(side_effect=RuntimeError("boom")))
        assert client_with_db.post("/api/documents/doc_e1/classify").status_code == 500

        # save_metadata failure on /classify -> 500
        monkeypatch.setattr(documents_api, "classify_document", lambda _t: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.9))
        monkeypatch.setattr(documents_api, "extract_structured_fields", MagicMock(side_effect=StructuredExtractionError("no")))
        monkeypatch.setattr(documents_api, "save_metadata", MagicMock(side_effect=OSError("disk err")))
        assert client_with_db.post("/api/documents/doc_e1/classify").status_code == 500

    def test_admin_policies_rag_and_auth_error_branches(self, client_with_db, sqlite_db, tmp_path, monkeypatch):
        from app.api.routes import policies as rag_policies_route
        from services import policy_retrieval

        org = Organization(id="org-ad", name="Ad Org", slug="ad-org")
        u_adm = User(id="adm-1", email="adm@x.com", is_active=True)
        sqlite_db.add_all([org, u_adm])
        sqlite_db.commit()

        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "adm-1",
            "organization_id": "org-ad",
            "role": "ORG_ADMIN",
            "active": True,
            "permissions": ["admin:org_read", "admin:users_read", "admin:users_manage", "policies:admin", "policies:read"],
        }

        # Admin edge branches: non-invitable role (AUDITOR -> 422), collision exhaustion (-> 503), empty PUT (-> 422), missing org (-> 404)
        assert client_with_db.post("/api/admin/invites", json={"role": "AUDITOR"}).status_code == 422
        assert client_with_db.put("/api/admin/users/adm-1", json={}).status_code == 422

        # Force invite code collision across all 5 retries
        from app.api.routes import admin as admin_route
        sqlite_db.add(OrganizationInvite(organization_id="org-ad", code="KGZ-DUP", role=MembershipRole.REVIEWER, created_by="adm-1"))
        sqlite_db.commit()
        monkeypatch.setattr(admin_route, "_new_invite_code", lambda: "KGZ-DUP")
        assert client_with_db.post("/api/admin/invites", json={"role": "REVIEWER"}).status_code == 503

        # Missing org on GET /api/admin/organization -> 404
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "adm-1", "organization_id": "missing-org", "role": "ORG_ADMIN", "active": True,
            "permissions": ["admin:org_read", "admin:users_manage", "policies:admin", "policies:read"],
        }
        assert client_with_db.get("/api/admin/organization").status_code == 404

        # Policies RAG route edges: blank metadata -> 422, duplicate version -> 409, retry missing/non-failed, retrieve empty
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "adm-1", "organization_id": "org-ad", "role": "ORG_ADMIN", "active": True,
            "permissions": ["policies:admin", "policies:read"],
        }
        res_blank = client_with_db.post(
            "/api/policies/ingest",
            data={"policy_name": "   ", "version": "1.0"},
            files={"file": ("p.txt", b"Rule 1", "text/plain")},
        )
        assert res_blank.status_code == 422

        # _index_in_background with missing policy and exception handling
        rag_policies_route._index_in_background(sqlite_db.get_bind(), "missing", "missing", "p.txt", "org-ad")

        doc_other = Document(
            id="src-other-org", organization_id="other-org", uploaded_by="u1",
            filename="s.pdf", file_type="application/pdf", file_size=1, storage_path="/s", status=DocumentStatus.UPLOADED,
        )
        pol = Policy(id="pol-r", organization_id="org-ad", name="Pol", domain="financial", current_version="v1", classification=PolicyClassification.INTERNAL)
        ver_act = PolicyVersion(id="ver-act", policy_id="pol-r", version="v1", status=PolicyVersionStatus.ACTIVE)
        ver_fail_nosrc = PolicyVersion(id="ver-nosrc", policy_id="pol-r", version="v2", status=PolicyVersionStatus.FAILED, source_document_id="src-other-org")
        sqlite_db.add_all([doc_other, pol, ver_act, ver_fail_nosrc])
        sqlite_db.commit()

        assert client_with_db.post("/api/policies/pol-r/versions/ver-act/retry").status_code == 409
        assert client_with_db.post("/api/policies/pol-r/versions/ver-nosrc/retry").status_code == 404

        # Duplicate policy version -> 409 on ingest
        res_dup = client_with_db.post(
            "/api/policies/ingest",
            data={"policy_name": "Pol", "version": "v1", "domain": "financial"},
            files={"file": ("p.txt", b"Rule 1", "text/plain")},
        )
        assert res_dup.status_code == 409

        # retrieve returning non-results outcome message (line 463)
        monkeypatch.setattr(rag_policies_route, "create_query_embedding", lambda _q: [0.1, 0.2])
        monkeypatch.setattr(rag_policies_route, "retrieve_policy_evidence", lambda *_a, **_kw: policy_retrieval.RetrievalResult("no_results", []))
        ret_res = client_with_db.post("/api/policies/retrieve", json={"query": "anything"})
        assert ret_res.status_code == 200 and ret_res.json()["outcome"] == "no_results"

    def test_auth_admin_and_policy_validation_100_percent_edges(self, client_with_db, sqlite_db, monkeypatch):
        from fastapi import HTTPException

        # 1. auth dependencies & guards
        assert auth_api.get_active_organization_id({"organization_id": " org-1 "}) == "org-1"
        assert auth_api._require_role_access({"role": "REVIEWER"}, {"REVIEWER"}, forbidden_code="E", message="M")["role"] == "REVIEWER"
        approver_id = {"role": "APPROVER", "permissions": ["workflow:decide"]}
        admin_id = {"role": "ORG_ADMIN", "permissions": ["admin:users_manage"]}
        assert auth_api.require_approver(approver_id) is approver_id
        assert auth_api.require_org_admin(admin_id) is admin_id
        assert auth_api.require_workflow_actor(approver_id) is approver_id

        # db=None 503 on /organizations and /invites/redeem
        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {"id": "sb-u", "email": "u@org.com", "email_confirmed_at": "2026-12-01T00:00:00Z"},
        )
        hdr = {"Authorization": "Bearer tok"}
        saved_db = app.dependency_overrides[get_db]
        app.dependency_overrides[get_db] = lambda: None
        assert client_with_db.post("/api/auth/organizations", json={"name": "Org X"}, headers=hdr).status_code == 503
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "ABC"}, headers=hdr).status_code == 503
        app.dependency_overrides[get_db] = saved_db

        # Inactive user & linked subject on /organizations and /invites/redeem
        inactive_u = User(id="inact-1", email="inact@org.com", provider="supabase", provider_subject="sb-inact", is_active=False)
        org = Organization(id="org-pv", name="PV Org", slug="pv-org")
        u_owner = User(id="own-1", email="own@org.com", is_active=True)
        sqlite_db.add_all([inactive_u, org, u_owner])
        sqlite_db.flush()
        sqlite_db.add(OrganizationInvite(organization_id="org-pv", code="KGZ-PV", role=MembershipRole.SUBMITTER, created_by="own-1"))
        sqlite_db.add(
            Document(
                id="doc-pv", organization_id="org-pv", uploaded_by="own-1", assigned_reviewer_id="other-rev",
                filename="pv.pdf", file_type="application/pdf", file_size=1, storage_path="/pv", status=DocumentStatus.PENDING_APPROVAL,
            )
        )
        sqlite_db.commit()

        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {"id": "sb-inact", "email": "inact@org.com", "email_confirmed_at": "2026-12-01T00:00:00Z"},
        )
        assert client_with_db.post("/api/auth/organizations", json={"name": "Org X"}, headers=hdr).status_code == 403
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "KGZ-PV"}, headers=hdr).status_code == 403

        monkeypatch.setattr(
            auth_api,
            "_supabase_user_from_token",
            lambda _tok: {"id": "sb-other", "email": "inact@org.com", "email_confirmed_at": "2026-12-01T00:00:00Z"},
        )
        assert client_with_db.post("/api/auth/invites/redeem", json={"code": "KGZ-PV"}, headers=hdr).status_code == 409

        # 2. admin.py line 71 (empty active org) & policy_validation.py line 30 (403 unassigned doc)
        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "adm-empty", "organization_id": "", "role": "ORG_ADMIN", "active": True, "permissions": ["admin:org_read"]
        }
        assert client_with_db.get("/api/admin/organization").status_code == 403

        app.dependency_overrides[auth_api.get_current_user] = lambda: {
            "sub": "rev-unassigned", "organization_id": "org-pv", "role": "REVIEWER", "active": True, "permissions": ["documents:validate_policy"]
        }
        assert client_with_db.post("/api/documents/doc-pv/validate-policy").status_code == 403
