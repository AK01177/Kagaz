"""QA-17 White-Box Unit Tests: Services, CRUD, DB Session, Schemas & Guard Branches.

Targets uncovered statements, branch edges, boundary conditions, and exception-handling
paths identified during the QA-17 white-box coverage audit.
"""
from __future__ import annotations

import importlib
import io
import json
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi import UploadFile
from pypdf.errors import PdfReadError
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.datastructures import Headers

from app.core.permissions import Permission, identity_has_permission
from app.crud.document import create_document_metadata, get_document_metadata, update_document_status
from app.crud.membership import create_membership, get_membership, get_user_memberships
from app.crud.organization import create_organization, get_organization, get_organization_by_slug, unique_slug
from app.crud.policy import _next_version, create_policy, update_policy
from app.crud.user import (
    create_user,
    create_user_provider_mapping,
    get_user,
    get_user_by_email,
    get_user_by_provider_subject,
)
from app.db import session as db_session_module
from app.db.base import Base
from app.models.document import Document, DocumentStatus
from app.models.membership import MembershipRole
from app.models.organization import Organization
from app.models.policy import Policy, PolicyClassification, PolicyVersion, PolicyVersionStatus
from app.models.user import User
from app.schemas.document import DocumentMetadataCreate, DocumentStatusUpdate
from app.schemas.extraction import BaseDocumentExtraction, ExtractedField
from app.schemas.membership import MembershipCreate
from app.schemas.organization import OrganizationCreate
from app.schemas.policy import PolicyCreate, PolicyRetrievalRequest, PolicyUpdate
from app.schemas.user import UserCreate, UserProviderMappingCreate
from services import audit, document_metadata, extraction, notification, ocr, password, policy_retrieval, structured_extraction, token_cache, upload, validation
from storage.document_storage import DocumentStorage
from storage.s3_policy_storage import S3PolicyStorage


@pytest.fixture
def sqlite_db():
    """Isolated SQLite database with foreign keys enabled."""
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
    db = Session()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


# ---------------------------------------------------------------------------
# 1. Password Hashing & Verification (services/password.py)
# ---------------------------------------------------------------------------

class TestPasswordWhiteBox:
    def test_hash_and_verify_round_trip(self):
        hashed = password.hash_password("CorrectHorse!1")
        assert hashed.startswith("scrypt$")
        assert password.verify_password("CorrectHorse!1", hashed) is True
        assert password.verify_password("WrongPassword!1", hashed) is False

    @pytest.mark.parametrize("bad_input", ["", None, 12345])
    def test_hash_password_rejects_invalid_inputs(self, bad_input):
        with pytest.raises(ValueError):
            password.hash_password(bad_input)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "plain,stored",
        [
            ("", "scrypt$16384$8$1$salt$hash"),
            (None, "scrypt$16384$8$1$salt$hash"),
            ("abc", None),
            ("abc", "pbkdf2$1$2$3$a$b"),
            ("abc", "scrypt$badint$8$1$c2FsdA==$aGFzaA=="),
            ("abc", "scrypt$1$8$1$c2FsdA==$aGFzaA=="),  # n <= 1 guard
            ("abc", "scrypt$16384$0$1$c2FsdA==$aGFzaA=="),  # r <= 0 guard
            ("abc", "scrypt$16384$8$1$$aGFzaA=="),  # empty salt guard
            ("abc", "scrypt$999999999999$8$1$c2FsdA==$aGFzaA=="),  # invalid scrypt cost -> except branch
        ],
    )
    def test_verify_password_guards_malformed_hashes(self, plain, stored):
        assert password.verify_password(plain, stored) is False


# ---------------------------------------------------------------------------
# 2. Token Cache & DB Session Fallback Branches
# ---------------------------------------------------------------------------

class TestTokenCacheAndSessionWhiteBox:
    def test_token_cache_redis_roundtrip_and_failure_resilience(self, monkeypatch):
        values = {}
        fake = MagicMock()
        fake.setex.side_effect = lambda key, ttl, value: values.update({key: value})
        fake.get.side_effect = values.get
        monkeypatch.setattr(token_cache, "_client", None)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
        redis_pkg = SimpleNamespace(Redis=SimpleNamespace(from_url=lambda *args, **kwargs: fake))
        monkeypatch.setitem(sys.modules, "redis", redis_pkg)

        client = token_cache.get_redis()
        assert client is fake
        token = jwt.encode({"exp": int(time.time()) + 120}, "x" * 32, algorithm="HS256")
        token_cache.cache_user(token, {"id": "u1", "email": "u1@example.com"})
        assert token_cache.get_cached_user(token) == {"id": "u1", "email": "u1@example.com"}

        # Cache read/write errors swallow safely
        broken = MagicMock()
        broken.get.side_effect = RuntimeError("redis down")
        broken.setex.side_effect = RuntimeError("redis down")
        monkeypatch.setattr(token_cache, "_client", broken)
        assert token_cache.get_cached_user(token) is None
        token_cache.cache_user(token, {"id": "u1"})  # must not raise
        monkeypatch.setattr(token_cache, "_client", None)

    def test_get_db_all_connection_branches(self, monkeypatch):
        # 1. SessionLocal is None
        monkeypatch.setattr(db_session_module, "SessionLocal", None)
        gen = db_session_module.get_db()
        assert next(gen) is None

        # 2. SessionLocal raises on instantiation
        monkeypatch.setattr(db_session_module, "SessionLocal", MagicMock(side_effect=RuntimeError("boom")))
        assert next(db_session_module.get_db()) is None

        # 3. SELECT 1 fails -> closes session cleanly and yields None
        bad_session = MagicMock()
        bad_session.execute.side_effect = RuntimeError("db unreachable")
        monkeypatch.setattr(db_session_module, "SessionLocal", lambda: bad_session)
        assert next(db_session_module.get_db()) is None
        bad_session.close.assert_called_once()

        # 4. Healthy session yields and closes in finally
        good_session = MagicMock()
        monkeypatch.setattr(db_session_module, "SessionLocal", lambda: good_session)
        gen = db_session_module.get_db()
        assert next(gen) is good_session
        with pytest.raises(StopIteration):
            next(gen)
        good_session.close.assert_called_once()


# ---------------------------------------------------------------------------
# 3. CRUD & Schema Edge Branches
# ---------------------------------------------------------------------------

class TestCrudAndSchemasWhiteBox:
    def test_user_org_membership_and_document_crud(self, sqlite_db):
        org = create_organization(sqlite_db, OrganizationCreate(name="Acme Labs", slug="acme-labs"))
        assert get_organization(sqlite_db, org.id).id == org.id
        assert get_organization_by_slug(sqlite_db, " ACME-LABS ").id == org.id
        assert unique_slug(sqlite_db, "Acme Labs") == "acme-labs-2"

        user = create_user(sqlite_db, UserCreate(email="  Alice@Acme.com ", full_name="Alice", provider="supabase", provider_subject="sup-1"))
        assert get_user(sqlite_db, user.id).email == "alice@acme.com"
        assert get_user_by_email(sqlite_db, " ALICE@ACME.COM ").id == user.id
        assert get_user_by_provider_subject(sqlite_db, "supabase", "sup-1").id == user.id

        # Mapping table lookup & missing user fallback
        user2 = create_user(sqlite_db, UserCreate(email="bob@acme.com", full_name="Bob"))
        create_user_provider_mapping(
            sqlite_db,
            UserProviderMappingCreate(user_id=user2.id, provider="google", provider_subject="g-2"),
        )
        assert get_user_by_provider_subject(sqlite_db, "google", "g-2").id == user2.id
        assert get_user_by_provider_subject(sqlite_db, "google", "missing") is None

        m = create_membership(
            sqlite_db,
            MembershipCreate(organization_id=org.id, user_id=user.id, role=MembershipRole.REVIEWER, is_active=True),
        )
        assert get_membership(sqlite_db, org.id, user.id).id == m.id
        assert len(get_user_memberships(sqlite_db, user.id)) == 1

        # Document CRUD: string status fallback to UPLOADED + update_document_status branches
        raw_bad_status = SimpleNamespace(
            id=None,
            organization_id=org.id,
            uploaded_by=user.id,
            filename="test.pdf",
            file_type="application/pdf",
            file_size=100,
            storage_path="/tmp/test.pdf",
            status="NOT_A_VALID_STATUS",
            classification=None,
            classification_confidence=None,
        )
        doc = create_document_metadata(sqlite_db, raw_bad_status)  # type: ignore[arg-type]
        assert doc.status == DocumentStatus.UPLOADED
        assert get_document_metadata(sqlite_db, doc.id, org.id).id == doc.id
        assert update_document_status(sqlite_db, "nonexistent", org.id) is None

        updated = update_document_status(
            sqlite_db,
            doc.id,
            org.id,
            DocumentStatusUpdate(
                status=DocumentStatus.CLASSIFIED,
                classification="financial",
                classification_confidence=0.91,
            ),
        )
        assert updated.status == DocumentStatus.CLASSIFIED
        assert updated.classification == "financial"

    def test_policy_crud_version_increment_and_field_updates(self, sqlite_db):
        assert _next_version("1") == "v2"
        assert _next_version("1.0") == "1.0.1"
        assert _next_version("v4") == "v5"

        pol = create_policy(
            sqlite_db,
            "org-1",
            PolicyCreate(name="Rules", domain="financial", content="Limit $100", document_type="  "),
        )
        assert pol.document_type is None
        updated = update_policy(
            sqlite_db,
            pol,
            PolicyUpdate(
                domain="hr",
                is_active=False,
                document_type="invoice",
                classification=PolicyClassification.CONFIDENTIAL,
            ),
        )
        assert updated.domain == "hr"
        assert updated.is_active is False
        assert updated.document_type == "financial"
        assert updated.classification == PolicyClassification.CONFIDENTIAL

    def test_schema_and_permission_edge_cases(self):
        with pytest.raises(ValueError, match="query must not be blank"):
            PolicyRetrievalRequest(query="   ")

        class CustomModel(BaseDocumentExtraction):
            custom_scalar: str = "raw"

        inst = CustomModel()
        assert inst.to_flat_dict()["custom_scalar"] == "raw"
        assert "custom_scalar" not in inst.get_field_confidences()

        assert identity_has_permission({"role": "UNKNOWN", "permissions": "not-a-list"}, Permission.DOCUMENTS_READ) is False


# ---------------------------------------------------------------------------
# 4. OCR & Extraction Services (services/ocr.py, services/extraction.py, services/structured_extraction.py)
# ---------------------------------------------------------------------------

class TestOcrAndExtractionWhiteBox:
    def test_ocr_error_and_fallback_branches(self, monkeypatch, tmp_path):
        # Corrupted PDF -> OcrExtractionError
        bad_pdf = tmp_path / "corrupt.pdf"
        bad_pdf.write_bytes(b"%PDF-1.4 corrupt")
        with pytest.raises(ocr.OcrExtractionError, match="Cannot read PDF"):
            ocr.extract_text_from_file(bad_pdf)

        # Valid text PDF returns text cleanly
        from reportlab.pdfgen import canvas
        text_pdf = tmp_path / "text.pdf"
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(72, 750, "Embedded   PDF   Text")
        c.save()
        text_pdf.write_bytes(buf.getvalue())
        assert "Embedded PDF Text" in ocr.extract_text_from_file(text_pdf)

        # Empty scanned PDF checks _PDF2IMAGE_AVAILABLE and _PADDLE_AVAILABLE
        scanned_pdf = tmp_path / "blank.pdf"
        buf2 = io.BytesIO()
        c2 = canvas.Canvas(buf2)
        c2.showPage()
        c2.save()
        scanned_pdf.write_bytes(buf2.getvalue())

        monkeypatch.setattr(ocr, "_PDF2IMAGE_AVAILABLE", False)
        with pytest.raises(ocr.OcrExtractionError, match="pdf2image is not installed"):
            ocr._ocr_pdf(scanned_pdf)

        monkeypatch.setattr(ocr, "_PDF2IMAGE_AVAILABLE", True)
        monkeypatch.setattr(ocr, "_PADDLE_AVAILABLE", False)
        with pytest.raises(ocr.OcrExtractionError, match="PaddleOCR is not installed"):
            ocr._ocr_pdf(scanned_pdf)

        # Page limit exceeded (> MAX_OCR_PDF_PAGES)
        monkeypatch.setattr(ocr, "_PADDLE_AVAILABLE", True)
        monkeypatch.setattr(ocr, "MAX_OCR_PDF_PAGES", 0)
        with pytest.raises(ocr.OcrExtractionError, match="limited to 0 pages"):
            ocr._ocr_pdf(scanned_pdf)
        monkeypatch.setattr(ocr, "MAX_OCR_PDF_PAGES", 50)

        # Empty images list from convert_from_path -> empty normalized string
        monkeypatch.setattr(ocr, "_ocr_instance", MagicMock())
        monkeypatch.setattr(ocr, "convert_from_path", lambda *a, **kw: [])
        assert ocr._ocr_pdf(scanned_pdf) == ""

        # Generic exception in _ocr_pdf wraps in OcrExtractionError
        monkeypatch.setattr(ocr, "convert_from_path", MagicMock(side_effect=RuntimeError("render crash")))
        with pytest.raises(ocr.OcrExtractionError, match="OCR failed for scanned PDF"):
            ocr._ocr_pdf(scanned_pdf)

        # _get_ocr singleton init + _extract_via_ocr_from_image exception
        fake_cls = MagicMock(return_value=MagicMock())
        monkeypatch.setattr(ocr, "PaddleOCR", fake_cls)
        monkeypatch.setattr(ocr, "_ocr_instance", None)
        inst = ocr._get_ocr()
        assert inst is ocr._get_ocr()
        fake_cls.assert_called_once()

        monkeypatch.setattr(ocr, "_ocr_instance", MagicMock(ocr=MagicMock(side_effect=RuntimeError("img crash"))))
        img = tmp_path / "pic.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        with pytest.raises(ocr.OcrExtractionError, match="OCR failed for image"):
            ocr._extract_via_ocr_from_image(img)

        # _flatten_paddle_result ignores malformed tuples
        lines = ocr._flatten_paddle_result([[[[[0, 0]], ("Valid Line", 0.9)], []]])
        assert lines == ["Valid Line"]

    def test_structured_extraction_edge_parsing(self):
        from app.schemas.extraction import InvoiceExtraction, ResumeExtraction

        # Non-dict input returns empty schema
        assert structured_extraction.parse_and_validate_fields("bad", InvoiceExtraction).invoice_number.is_present is False  # type: ignore[arg-type]

        # European decimal format, invalid currency, invalid confidence, comma-separated skills
        parsed_inv = structured_extraction.parse_and_validate_fields(
            {
                "invoice_number": {"value": "INV-9", "confidence": "not-float"},
                "total_amount": "1234,56",
                "supplier_name": "  ",
            },
            InvoiceExtraction,
        )
        assert parsed_inv.invoice_number.confidence == 0.95
        assert parsed_inv.total_amount.value == 1234.56
        assert parsed_inv.supplier_name.is_present is False

        assert structured_extraction._sanitize_field_value("total_amount", "no-digits") is None
        assert structured_extraction._sanitize_field_value("raw_obj", {"k": 1}) == {"k": 1}

        parsed_res = structured_extraction.parse_and_validate_fields(
            {"skills": "Python, SQL; FastAPI\nDocker"},
            ResumeExtraction,
        )
        assert parsed_res.skills.value == ["Python", "SQL", "FastAPI", "Docker"]

        # Response content extraction errors & markdown JSON fence stripping
        with pytest.raises(ValueError, match="Unexpected response structure"):
            structured_extraction._extract_completion_content("not-a-dict")
        with pytest.raises(ValueError, match="No choices"):
            structured_extraction._extract_completion_content({"choices": []})
        with pytest.raises(ValueError, match="empty content"):
            structured_extraction._extract_completion_content({"choices": [{"message": {"content": ""}}]})
        assert structured_extraction._parse_model_json("```json\n{\"a\": 1}\n```") == {"a": 1}
        with pytest.raises(ValueError, match="not valid JSON"):
            structured_extraction._parse_model_json("{bad json")


# ---------------------------------------------------------------------------
# 5. Upload, Metadata, Validation, Audit & Notification Edge Cases
# ---------------------------------------------------------------------------

class TestPipelineServicesWhiteBox:
    def test_upload_error_and_cleanup_branches(self, monkeypatch, tmp_path):
        assert upload._persist_to_db(None, "d1", "a.pdf", "application/pdf", 10, "/p", {}, {}) is True

        class BrokenStorage(DocumentStorage):
            def store(self, staged_document, document_id, ext):
                raise RuntimeError("disk full")

        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(72, 750, "Hello")
        c.save()
        pdf_bytes = buf.getvalue()

        up = UploadFile(file=io.BytesIO(pdf_bytes), filename="test.pdf", headers=Headers({"content-type": "application/pdf"}))
        with pytest.raises(upload.UploadError) as exc:
            upload.save_upload(up, BrokenStorage(tmp_path), {"sub": "u1", "organization_id": "o1"})
        assert exc.value.code == "STORAGE_FAILURE"

        # OSError during save_metadata cleans up published file; delete failure is logged not fatal
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        monkeypatch.setattr(upload, "extract_text", lambda *a: "Invoice")
        monkeypatch.setattr(upload, "classify_document", lambda *a: (_ for _ in ()).throw(upload.ClassificationError("err")))
        monkeypatch.setattr(upload, "save_metadata", MagicMock(side_effect=OSError("io fail")))

        storage = DocumentStorage(tmp_path)
        monkeypatch.setattr(storage, "delete", MagicMock(side_effect=RuntimeError("delete fail")))
        up2 = UploadFile(file=io.BytesIO(pdf_bytes), filename="test2.pdf", headers=Headers({"content-type": "application/pdf"}))
        with pytest.raises(upload.UploadError) as exc2:
            upload.save_upload(up2, storage, {"sub": "u1", "organization_id": "o1"})
        assert exc2.value.code == "STORAGE_FAILURE"

    def test_document_metadata_s3_vs_local_db_error_paths(self, sqlite_db, tmp_path):
        org = Organization(id="org-m", name="Meta Org", slug="meta-org")
        doc = Document(
            id="doc-m1",
            organization_id="org-m",
            uploaded_by="u1",
            filename="a.pdf",
            file_type="application/pdf",
            file_size=10,
            storage_path="s3://b/a.pdf",
            status=DocumentStatus.UPLOADED,
        )
        sqlite_db.add_all([org, doc])
        sqlite_db.commit()

        # S3 storage (no base_dir): DB commit failure must raise
        s3_like = SimpleNamespace(base_dir=None)
        broken_db = MagicMock()
        broken_db.query.return_value.filter.return_value.first.return_value = doc
        broken_db.commit.side_effect = RuntimeError("db write fail")
        with pytest.raises(RuntimeError, match="db write fail"):
            document_metadata.save_metadata("doc-m1", {"status": "OK"}, s3_like, broken_db)

        # Local disk fallback: DB failure logs warning & rolls back cleanly
        local_storage = DocumentStorage(tmp_path)
        document_metadata.save_metadata("doc-m1", {"status": "OK"}, local_storage, broken_db)
        broken_db.rollback.assert_called_once()
        assert (tmp_path / "metadata" / "doc-m1.json").exists()

    def test_validation_guards_and_workflow_status_preservation(self, sqlite_db, tmp_path):
        with pytest.raises(ValueError, match="organization_id"):
            validation.validate_document("d1", "   ")

        pol = Policy(id="pol-other", organization_id="org-other", name="P", domain="financial", current_version="v1", content="Limit $100")
        with pytest.raises(PermissionError, match="Policy belongs to a different organization"):
            validation.validate_document("d1", "org-1", policy=pol)

        org = Organization(id="org-1", name="Org 1", slug="org-1")
        org2 = Organization(id="org-2", name="Org 2", slug="org-2")
        doc = Document(
            id="doc-v1",
            organization_id="org-2",
            uploaded_by="u1",
            filename="x.pdf",
            file_type="application/pdf",
            file_size=10,
            storage_path="/x",
            status=DocumentStatus.UPLOADED,
        )
        sqlite_db.add_all([org, org2, doc])
        sqlite_db.commit()
        with pytest.raises(PermissionError, match="Document belongs to a different organization"):
            validation.validate_document("doc-v1", "org-1", db=sqlite_db)

        # Unparseable total_amount skipped safely; sidecar in IN_REVIEW status is NOT overwritten
        assert validation._extract_policy_threshold("Limit $bad") is None
        storage = DocumentStorage(tmp_path)
        meta_dir = tmp_path / "metadata"
        meta_dir.mkdir(parents=True, exist_ok=True)
        (meta_dir / "doc-v2.json").write_text(json.dumps({"status": "IN_REVIEW", "organization_id": "org-1"}), encoding="utf-8")

        p1 = Policy(id="p-1", organization_id="org-1", name="Fin", domain="financial", current_version="v1", content="Max $500")
        sqlite_db.add(p1)
        sqlite_db.commit()
        out = validation.validate_document(
            "doc-v2",
            "org-1",
            domain="financial",
            extracted_fields={"invoice_number": "1", "supplier_name": "S", "total_amount": "not-a-number"},
            policy=p1,
            db=sqlite_db,
            storage=storage,
        )
        assert out["status"] == "PASS"
        assert json.loads((meta_dir / "doc-v2.json").read_text())["status"] == "IN_REVIEW"

    def test_audit_sanitization_and_notification_safety(self, sqlite_db):
        # Audit text truncation & nested depth truncation
        long_text = "Bearer secret123 " + ("A" * 600)
        cleaned = audit.sanitize_audit_text(long_text)
        assert "[REDACTED]" in cleaned and cleaned.endswith("...")

        deep = {"a": {"b": {"c": {"d": {"e": ["too deep"]}}}}, "ocr_text": "secret", "obj": object()}
        san = audit.sanitize_audit_metadata(deep)
        assert "ocr_text" not in san
        assert san["a"]["b"]["c"]["d"]["e"] == ["[TRUNCATED]"]

        assert audit.record_audit_event(None, document_id="d", organization_id="o", event_type="X", actor_id="a", actor_role="R") is None
        assert audit.record_audit_event(
            sqlite_db, document_id="missing-doc", organization_id="o", event_type="X", actor_id="a", actor_role="R", ensure_document_exists=True
        ) is None

        # Notifications safety
        assert notification.notify(None, recipient_user_id="u", organization_id="o", notification_type="T", title="Hi") is None
        assert notification._create_notification(
            sqlite_db, recipient_user_id="", organization_id="o", notification_type="T", title="Hi"
        ) is None

        # Seed user & org for FK-safe IntegrityError + rollback test
        org = Organization(id="org-n", name="N", slug="n")
        u = User(id="u-n", email="un@example.com")
        sqlite_db.add_all([org, u])
        sqlite_db.commit()

        # commit=False flush path
        n1 = notification._create_notification(
            sqlite_db,
            recipient_user_id="u-n",
            organization_id="org-n",
            notification_type="INFO",
            title="Title",
            idempotency_key="k-1",
            commit=False,
        )
        sqlite_db.commit()
        assert n1 is not None and n1.idempotency_key == "k-1"

        # Simulated DB error rolls back cleanly and returns None
        bad_db = MagicMock()
        bad_db.query.return_value.filter.return_value.first.return_value = None
        bad_db.commit.side_effect = RuntimeError("db error")
        assert notification._create_notification(
            bad_db, recipient_user_id="u-n", organization_id="org-n", notification_type="INFO", title="Title"
        ) is None
        bad_db.rollback.assert_called()

        # IntegrityError with idempotency_key returns existing row
        int_db = MagicMock()
        int_db.query.return_value.filter.return_value.first.side_effect = [None, n1]
        int_db.commit.side_effect = IntegrityError("dup", None, None)
        assert notification._create_notification(
            int_db,
            recipient_user_id="u-n",
            organization_id="org-n",
            notification_type="INFO",
            title="Title",
            idempotency_key="k-1",
        ) is n1

    def test_policy_retrieval_pure_helpers_and_empty_keywords(self, sqlite_db):
        assert policy_retrieval.exact_terms("Invoice for $1,250.00 Net 30 and 5% tax!") == ["1,250.00", "30", "5%"]
        assert policy_retrieval._escape_like("100%_test\\") == "100\\%\\_test\\\\"
        assert policy_retrieval.search_policies_by_keywords(sqlite_db, "o1", "SUBMITTER", [], None, 5) == []

        c1 = SimpleNamespace(id="c1", content="Policy  clause  one.")
        c2 = SimpleNamespace(id="c2", content="policy clause one.")
        c3 = SimpleNamespace(id="c3", content="Clause with $500 limit.")
        r1 = (None, None, c1, 0.80, None)
        r2 = (None, None, c2, 0.70, None)
        r3 = (None, None, c3, 0.75, None)
        merged = policy_retrieval._merge_rows([r1], [r1, r3])
        assert len(merged) == 2
        ranked = policy_retrieval._rank_by_exact_terms([r1, r3], ["500"])
        assert ranked[0][2].id == "c3"
        unique = policy_retrieval._distinct_by_content([r1, r2, r3])
        assert [u[2].id for u in unique] == ["c1", "c3"]

        # PolicyScope with explicit version allows ACTIVE and ARCHIVED
        scope = policy_retrieval.PolicyScope("org-1", "REVIEWER", version="v1", embedding_model="text-embedding")
        conds = scope.chunk_conditions()
        assert len(conds) >= 5

    def test_s3_policy_storage_delete_and_resolve_missing(self):
        fake_s3 = MagicMock()
        fake_s3.list_objects_v2.return_value = {"Contents": []}
        fake_s3.delete_object.side_effect = RuntimeError("s3 delete fail")

        st = S3PolicyStorage(bucket="b", client=fake_s3)
        st.delete("doc_1", ".pdf")  # must swallow error
        with pytest.raises(Exception):
            st.resolve("doc_missing")

    def test_main_production_startup_guards(self, monkeypatch):
        import dotenv
        import main as main_module
        try:
            monkeypatch.setattr(dotenv, "load_dotenv", lambda: None)
            monkeypatch.setenv("ENVIRONMENT", "production")
            monkeypatch.delenv("DATABASE_URL", raising=False)
            with pytest.raises(RuntimeError, match="Missing required environment variables"):
                importlib.reload(main_module)

            monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
            monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
            monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
            monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://insecure.example.com")
            with pytest.raises(RuntimeError, match="must be https URLs"):
                importlib.reload(main_module)

            monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://kagaz.example.com")
            monkeypatch.setenv("ENABLE_API_DOCS", "true")
            reloaded = importlib.reload(main_module)
            assert reloaded.app.docs_url == "/docs"
        finally:
            monkeypatch.delenv("ENVIRONMENT", raising=False)
            monkeypatch.delenv("ENABLE_API_DOCS", raising=False)
            importlib.reload(main_module)


# ---------------------------------------------------------------------------
# 6. Seeds, Scripts, Models __repr__, OCR Threads & Embeddings/HTTP (QA-17)
# ---------------------------------------------------------------------------

class TestSeedsScriptsModelsAndInfraWhiteBox:
    def test_seed_two_organizations_is_idempotent(self, sqlite_db):
        from app.db.seed import seed_two_organizations

        first = seed_two_organizations(sqlite_db)
        second = seed_two_organizations(sqlite_db)
        assert first["org_a"].id == second["org_a"].id
        assert first["org_b"].id == second["org_b"].id
        assert len(second["users_a"]) == 3
        assert len(second["memberships_b"]) == 3

    def test_seed_demo_logins_and_database_idempotency(self, sqlite_db, monkeypatch):
        from app.db import seed_demo

        monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
        monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
        monkeypatch.setattr(seed_demo.httpx, "post", lambda *a, **kw: SimpleNamespace(status_code=200))
        seed_demo.create_supabase_logins()

        # Patch SessionLocal so seed_database uses sqlite_db without closing the outer fixture prematurely
        session_wrapper = MagicMock()
        session_wrapper.query = sqlite_db.query
        session_wrapper.add = sqlite_db.add
        session_wrapper.flush = sqlite_db.flush
        session_wrapper.commit = sqlite_db.commit
        monkeypatch.setattr(db_session_module, "SessionLocal", lambda: session_wrapper)

        seed_demo.seed_database()
        seed_demo.seed_database()  # Second run hits all existing-record branches
        assert sqlite_db.query(Organization).filter(Organization.slug == "kagaz-demo").count() == 1
        assert sqlite_db.query(User).count() >= 8

    def test_reindex_policies_script_all_branches(self, monkeypatch, tmp_path):
        from scripts import reindex_policies

        monkeypatch.setattr(reindex_policies, "SessionLocal", None)
        with pytest.raises(SystemExit):
            reindex_policies.main()

        fake_ctx = MagicMock()
        fake_ctx.__enter__.return_value = MagicMock()
        fake_ctx.__exit__.return_value = False
        monkeypatch.setattr(reindex_policies, "SessionLocal", lambda: fake_ctx)
        monkeypatch.setattr(reindex_policies, "get_policy_storage", lambda: DocumentStorage(tmp_path))

        monkeypatch.setattr(reindex_policies, "reindex_stale_versions", lambda db, st: {})
        reindex_policies.main()

        monkeypatch.setattr(reindex_policies, "reindex_stale_versions", lambda db, st: {"ver-1": 4, "ver-2": 0})
        reindex_policies.main()

    def test_orm_model_reprs_and_session_close_errors(self, monkeypatch):
        from app.models.membership import Membership
        from app.models.notification import Notification
        from app.models.validation import ValidationResult
        from app.models.workflow import AuditEvent, DocumentTransition, ReviewComment

        assert "Organization" in repr(Organization(id="o1", name="Org", slug="org"))
        assert "User" in repr(User(id="u1", email="u@x.com"))
        assert "Membership" in repr(Membership(user_id="u1", organization_id="o1", role=MembershipRole.SUBMITTER))
        assert "Document" in repr(Document(id="d1", filename="f.pdf", status=DocumentStatus.UPLOADED))
        assert "ValidationResult" in repr(ValidationResult(document_id="d1", status="PASS"))
        assert "DocumentTransition" in repr(DocumentTransition(document_id="d1", action="SUBMIT", from_status="UPLOADED", to_status="SUBMITTED"))
        assert "ReviewComment" in repr(ReviewComment(document_id="d1", author_id="u1"))
        assert "AuditEvent" in repr(AuditEvent(document_id="d1", event_type="X", actor_id="u1"))
        assert "Notification" in repr(Notification(recipient_user_id="u1", notification_type="T", is_read=False))

        # Session close() raising during SELECT 1 fallback and finally block
        broken_close_session = MagicMock()
        broken_close_session.execute.side_effect = RuntimeError("ping fail")
        broken_close_session.close.side_effect = RuntimeError("close fail")
        monkeypatch.setattr(db_session_module, "SessionLocal", lambda: broken_close_session)
        assert next(db_session_module.get_db()) is None

        ok_close_fail = MagicMock()
        ok_close_fail.close.side_effect = RuntimeError("close fail")
        monkeypatch.setattr(db_session_module, "SessionLocal", lambda: ok_close_fail)
        gen = db_session_module.get_db()
        assert next(gen) is ok_close_fail
        with pytest.raises(StopIteration):
            next(gen)

        # Session module reload with SQLite URL covers create_engine success path
        monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
        reloaded = importlib.reload(db_session_module)
        assert reloaded.engine is not None
        monkeypatch.delenv("DATABASE_URL", raising=False)
        importlib.reload(db_session_module)

    def test_ocr_thread_count_and_blank_items(self, monkeypatch):
        monkeypatch.setenv("OCR_THREADS", "3")
        assert ocr._onnx_thread_count() == 3

        monkeypatch.setenv("OCR_THREADS", "invalid")
        monkeypatch.setattr(ocr.os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3, 4, 5}, raising=False)
        monkeypatch.setattr(Path, "read_text", lambda self: "50000 100000")
        assert ocr._onnx_thread_count() == 1

        monkeypatch.setattr(Path, "read_text", lambda self: "max 100000")
        assert ocr._onnx_thread_count() == 4

        monkeypatch.delattr(ocr.os, "sched_getaffinity", raising=False)
        monkeypatch.setattr(ocr.os, "cpu_count", lambda: 2)
        monkeypatch.setattr(Path, "read_text", MagicMock(side_effect=OSError("no cgroup")))
        assert ocr._onnx_thread_count() == 2

        assert ocr._flatten_paddle_result([[[[[0, 0]], ("   ", 0.9)], [[[0, 0]], ("Keep", 0.9)]]]) == ["Keep"]

    def test_gemini_http_embeddings_and_identity_cache_edges(self, monkeypatch):
        import httpx
        from services import embeddings, gemini_http, identity_cache

        class CustomErr(RuntimeError):
            pass

        monkeypatch.setattr(gemini_http, "_sleep", lambda _s: None)
        assert gemini_http.backoff_seconds(1, "invalid-float") == 2.0
        assert gemini_http.backoff_seconds(2, "5.0") == 5.0

        monkeypatch.setattr(gemini_http.httpx, "post", MagicMock(side_effect=httpx.ConnectError("down")))
        with pytest.raises(CustomErr, match="The request failed"):
            gemini_http.post_json("https://example.com", {}, {}, attempts=2, error_cls=CustomErr)

        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.setattr(embeddings, "_embed", lambda texts, task_type, attempts: [[0.1, 0.2] for _ in texts])
        assert embeddings.create_query_embeddings(["a", "b"]) == [[0.1, 0.2], [0.1, 0.2]]

        broken = MagicMock()
        broken.get.side_effect = RuntimeError("redis err")
        broken.setex.side_effect = RuntimeError("redis err")
        monkeypatch.setattr(identity_cache, "get_redis", lambda: broken)
        assert identity_cache.get_cached_identity("k") is None
        identity_cache.cache_identity("k", {"sub": "u1"})  # must swallow exception


# ---------------------------------------------------------------------------
# 7. Assistant, Policy Retrieval, Policy Ingestion/Text, Workflow & Extraction Persistence
# ---------------------------------------------------------------------------

class TestAssistantRetrievalAndWorkflowWhiteBox:
    def test_policy_text_chunking_ingestion_and_validation_edges(self, sqlite_db, monkeypatch, tmp_path):
        from services import policy_chunking, policy_ingestion, policy_text, policy_validation

        # policy_text edge branches
        assert policy_text._heading_level("Title") == 1
        bad_txt = tmp_path / "bad.txt"
        bad_txt.write_bytes(b"\x81\x8d\x8f")  # invalid utf-8 & cp1252 undefined bytes -> unsupported encoding
        with pytest.raises(policy_text.PolicyFileError, match="unsupported encoding"):
            policy_text.validate_policy_file(bad_txt, ".txt")

        with pytest.raises(policy_text.PolicyTextError, match="Unsupported policy format"):
            policy_text.extract_policy_pages(tmp_path / "file.xyz")

        # Unexpected exception inside validate_policy_file & extract_policy_pages
        monkeypatch.setattr(policy_text, "_validate_pdf", MagicMock(side_effect=RuntimeError("boom")))
        pdf_p = tmp_path / "p.pdf"
        pdf_p.write_bytes(b"%PDF-1.4")
        with pytest.raises(policy_text.PolicyFileError, match="unreadable or corrupt"):
            policy_text.validate_policy_file(pdf_p, ".pdf")

        monkeypatch.setattr(policy_text, "_read_pdf", MagicMock(side_effect=RuntimeError("boom")))
        with pytest.raises(policy_text.PolicyTextError, match="Policy text extraction failed"):
            policy_text.extract_policy_pages(pdf_p)

        # _read_docx with blank paragraph and table
        import docx
        docx_path = tmp_path / "sample.docx"
        d = docx.Document()
        d.add_paragraph("Title Heading", style="Title")
        d.add_paragraph("   ")  # empty paragraph -> line 134-135
        tbl = d.add_table(rows=1, cols=2)
        tbl.cell(0, 0).text = "Rule"
        tbl.cell(0, 1).text = "$500"
        d.save(str(docx_path))
        docx_pages = policy_text.extract_policy_pages(docx_path)
        assert "# Title Heading" in docx_pages[0].text and "Rule | $500" in docx_pages[0].text

        # policy_chunking: empty line _is_furniture and ALL CAPS inferred heading
        assert policy_chunking._is_furniture("", policy_chunking.SourcePage(1, ""), set()) is False
        heading_res = policy_chunking._heading("EXPENSE LIMITS")
        assert heading_res == ("EXPENSE LIMITS", False)

        # policy_validation invalid env threshold fallback
        monkeypatch.setenv("POLICY_VALIDATION_CONFIDENCE_THRESHOLD", "not-a-float")
        assert policy_validation.confidence_threshold() == policy_validation.DEFAULT_CONFIDENCE_THRESHOLD

        # policy_ingestion guards & _guarded rollback/error propagation
        pol = Policy(id="pol-i", organization_id="  ", name="NoOrg", domain="financial", current_version="v1")
        pol2 = Policy(id="pol-j", organization_id="org-j", name="RealOrg", domain="financial", current_version="v1")
        ver = PolicyVersion(id="ver-j", policy_id="pol-j", version="v1", status=PolicyVersionStatus.PROCESSING, content="Text")
        sqlite_db.add_all([pol, pol2, ver])
        sqlite_db.commit()

        assert policy_ingestion._index_text(sqlite_db, pol, ver) == 0
        ver_other = PolicyVersion(id="ver-k", policy_id="pol-i", version="v1", status=PolicyVersionStatus.PROCESSING)
        sqlite_db.add(ver_other)
        sqlite_db.commit()
        assert policy_ingestion._index_text(sqlite_db, pol2, ver_other) == 0

        # _ingest_uploaded_file guards: missing org, org mismatch, version mismatch, extract crash, empty pages
        assert policy_ingestion._ingest_uploaded_file(sqlite_db, pol, ver, "a.pdf", DocumentStorage(tmp_path), "org-j") == 0
        assert policy_ingestion._ingest_uploaded_file(sqlite_db, pol2, ver, "a.pdf", DocumentStorage(tmp_path), "wrong-org") == 0
        assert policy_ingestion._ingest_uploaded_file(sqlite_db, pol2, ver_other, "a.pdf", DocumentStorage(tmp_path), "org-j") == 0

        doc = Document(
            id="doc-src",
            organization_id="org-j",
            uploaded_by="u1",
            filename="src.pdf",
            file_type="application/pdf",
            file_size=10,
            storage_path=str(tmp_path / "doc-src.pdf"),
            status=DocumentStatus.UPLOADED,
        )
        ver_doc = PolicyVersion(
            id="ver-doc",
            policy_id="pol-j",
            source_document_id="doc-src",
            version="v2",
            status=PolicyVersionStatus.PROCESSING,
        )
        sqlite_db.add_all([doc, ver_doc])
        sqlite_db.commit()

        monkeypatch.setattr(policy_ingestion, "extract_policy_pages", MagicMock(side_effect=policy_text.PolicyTextError("bad")))
        assert policy_ingestion._ingest_uploaded_file(sqlite_db, pol2, ver_doc, "src.pdf", DocumentStorage(tmp_path), "org-j") == 0

        # _guarded double failure raises original/inner DB failure
        broken_db = MagicMock()
        broken_db.query.side_effect = RuntimeError("db lost")
        with pytest.raises(RuntimeError):
            policy_ingestion._guarded(broken_db, ver, lambda: (_ for _ in ()).throw(ValueError("boom")))

        # reindex_stale_versions with source_document_id
        ver_active_doc = PolicyVersion(
            id="ver-stale-doc",
            policy_id="pol-j",
            source_document_id="doc-src",
            version="v3",
            status=PolicyVersionStatus.ACTIVE,
            embedding_model="old-model",
        )
        sqlite_db.add(ver_active_doc)
        sqlite_db.commit()
        monkeypatch.setattr(policy_ingestion, "ingest_policy_version", lambda *a, **kw: 2)
        res = policy_ingestion.reindex_stale_versions(sqlite_db, DocumentStorage(tmp_path))
        assert res["ver-stale-doc"] == 2

    def test_assistant_insights_and_policy_retrieval_branches(self, sqlite_db, monkeypatch):
        from app.models.policy_validation import PolicyValidationFinding, PolicyValidationRun
        from services import assistant

        # Rate limiter expired timestamp eviction
        assistant._REQUEST_HISTORY.clear()
        assistant._REQUEST_HISTORY["o:u"] = assistant.deque([0.0, 1.0])
        assistant._check_rate_limit("o", "u")
        assert len(assistant._REQUEST_HISTORY["o:u"]) == 1

        # Cross-org & inactive actor in check_document_access
        doc_org2 = Document(
            id="doc-x", organization_id="org-2", uploaded_by="u2", filename="f.pdf",
            file_type="application/pdf", file_size=5, storage_path="/f", status=DocumentStatus.UPLOADED,
        )
        with pytest.raises(Exception) as exc1:
            assistant.check_document_access(doc_org2, {"organization_id": "org-1", "active": True, "sub": "u1", "role": "SUBMITTER"})
        assert exc1.value.status_code == 404

        doc_org1 = Document(
            id="doc-a1", organization_id="org-1", uploaded_by="u1", filename="f.pdf",
            file_type="application/pdf", file_size=5, storage_path="/f", status=DocumentStatus.EXTRACTED,
            classification="financial", metadata_json={"ocr_text": "Invoice for Acme " + ("X" * 240)},
        )
        with pytest.raises(Exception) as exc2:
            assistant.check_document_access(doc_org1, {"organization_id": "org-1", "active": False, "sub": "u1", "role": "SUBMITTER"})
        assert exc2.value.status_code == 403

        # Seed org, doc, policy, validation run with flagged finding for insights branches
        sqlite_db.add_all([Organization(id="org-1", name="O1", slug="o1"), doc_org1])
        pol = Policy(id="p-a1", organization_id="org-1", name="Fin Policy", domain="financial", current_version="v1", is_active=True)
        ver = PolicyVersion(id="pv-a1", policy_id="p-a1", version="v1", status=PolicyVersionStatus.ACTIVE)
        val_run = PolicyValidationRun(
            id="vr-1", document_id="doc-a1", organization_id="org-1", requested_by="u1",
            status="NEEDS_HUMAN_REVIEW", summary="Needs check", retrieval_outcome="full_scope", policy_versions=[],
        )
        val_find = PolicyValidationFinding(
            run_id="vr-1", status="FAIL", requirement="Max $500", explanation="Over",
        )
        sqlite_db.add_all([pol, ver, val_run, val_find])
        sqlite_db.commit()

        actor = {"organization_id": "org-1", "sub": "u1", "role": "SUBMITTER", "active": True}

        # Invalid AI overview falls back to deterministic OCR preview insights
        monkeypatch.setattr(assistant, "chat_json", lambda *_a: {"overview": "   "})
        insights_fallback = assistant.get_document_insights(sqlite_db, "doc-a1", actor)
        assert insights_fallback.generated_by == "structured_fallback"
        assert "Extracted text begins with" in insights_fallback.overview

        # Valid AI response populates AI insights
        monkeypatch.setattr(
            assistant,
            "chat_json",
            lambda *_a: {
                "overview": "Invoice summary.",
                "key_points": ["Total $500"],
                "policy_status_note": "Check limit",
                "suggested_questions": ["Is PO attached?"],
            },
        )
        insights_ai = assistant.get_document_insights(sqlite_db, "doc-a1", actor)
        assert insights_ai.generated_by == "ai"
        assert insights_ai.overview == "Invoice summary."

        # Document with no OCR & no extractions returns fallback immediately without LLM
        doc_empty = Document(
            id="doc-empty", organization_id="org-1", uploaded_by="u1", filename="empty.pdf",
            file_type="application/pdf", file_size=5, storage_path="/e", status=DocumentStatus.UPLOADED,
        )
        sqlite_db.add(doc_empty)
        sqlite_db.commit()
        assert assistant.get_document_insights(sqlite_db, "doc-empty", actor).generated_by == "structured_fallback"

        # _find_policy_rows vector path
        monkeypatch.setattr(assistant, "create_query_embedding", lambda _q: [0.1, 0.2])
        monkeypatch.setattr(assistant, "retrieve_policy_evidence", lambda *_a, **_kw: SimpleNamespace(rows=["hit"]))
        assert assistant._find_policy_rows(sqlite_db, "question", "org-1", "SUBMITTER", "financial") == ["hit"]

        # policy_retrieval vector query & subset branches using mocked distance/query
        class FakeCol:
            def cosine_distance(self, _emb):
                class Expr:
                    def label(self, _n):
                        return self
                    def __le__(self, _other):
                        return True
                    def __rsub__(self, _other):
                        return self
                return Expr()

        real_pc = policy_retrieval.PolicyChunk
        monkeypatch.setattr(policy_retrieval, "PolicyChunk", SimpleNamespace(id=real_pc.id, content=real_pc.content, embedding=FakeCol()))
        fake_row = (pol, ver, SimpleNamespace(id="ck-1", content="Limit is $500"), 0.9, None)
        fake_query = MagicMock()
        fake_query.filter.return_value = fake_query
        fake_query.order_by.return_value = fake_query
        fake_query.limit.return_value = fake_query
        fake_query.all.return_value = [fake_row]
        fake_query.first.return_value = None
        monkeypatch.setattr(policy_retrieval, "_chunk_query", lambda *_a, **_kw: fake_query)

        assert policy_retrieval._closest_chunks(sqlite_db, policy_retrieval.PolicyScope("org-1", "SUBMITTER"), [0.1], 5) == [fake_row]

        res_vec = policy_retrieval.retrieve_policy_evidence(sqlite_db, "org-1", "SUBMITTER", [0.1], None, None, None, 5, query_text="Limit $500")
        assert res_vec.outcome == "results" and len(res_vec.rows) == 1

        fake_query.all.return_value = []
        fake_query.first.return_value = ("ck-1",)
        assert policy_retrieval.retrieve_policy_evidence(sqlite_db, "org-1", "SUBMITTER", [0.1], None, None, None, 5).outcome == "low_relevance"
        fake_query.first.return_value = None
        assert policy_retrieval.retrieve_policy_evidence(sqlite_db, "org-1", "SUBMITTER", [0.1], None, None, None, 5).outcome == "no_results"

        # retrieve_policy_validation_evidence relevant_subset branch (> FULL_SCOPE_MAX_CHUNKS)
        count_query = MagicMock()
        count_query.distinct.return_value.all.return_value = [(pol.id,)]
        count_query.scalar.return_value = policy_retrieval.FULL_SCOPE_MAX_CHUNKS + 5
        monkeypatch.setattr(policy_retrieval, "_chunk_query", lambda *_a, **_kw: count_query)
        monkeypatch.setattr(policy_retrieval, "_closest_chunks", lambda *_a, **_kw: [fake_row])
        val_sub = policy_retrieval.retrieve_policy_validation_evidence(sqlite_db, "org-1", "SUBMITTER", None, [[0.1], [0.2]])
        assert val_sub.outcome == "relevant_subset"

    def test_workflow_upload_extraction_persistence_and_classification_edges(self, sqlite_db, monkeypatch, tmp_path):
        from app.models.membership import Membership
        from app.schemas.extraction import InvoiceExtraction
        from services import classification, extraction_persistence, workflow
        from services.classification import ClassificationResult, DocumentCategory

        # workflow _require_role role rejection, _resolve_eligible_member auto-route fallback, queue admin filters, _load_ocr_text
        with pytest.raises(workflow.WorkflowError) as wf_err:
            workflow._require_role({"sub": "u1", "role": "AUDITOR", "active": True}, {"REVIEWER"}, "approve")
        assert wf_err.value.status_code == 403

        org = Organization(id="org-w", name="WF Org", slug="wf-org")
        u_rev = User(id="rev-w", email="revw@x.com", is_active=True)
        u_sub = User(id="sub-w", email="subw@x.com", is_active=True)
        sqlite_db.add_all([org, u_rev, u_sub])
        sqlite_db.flush()
        sqlite_db.add(Membership(organization_id="org-w", user_id="rev-w", role=MembershipRole.REVIEWER, is_active=True))
        doc_w = Document(
            id="doc-w", organization_id="org-w", uploaded_by="sub-w", assigned_reviewer_id="rev-w",
            filename="w.pdf", file_type="application/pdf", file_size=10, storage_path="/w",
            status=DocumentStatus.IN_REVIEW, classification="financial",
        )
        sqlite_db.add(doc_w)
        sqlite_db.commit()

        # primary_role doesn't match allowed role -> returns candidates[0][1].id fallback (line 280)
        picked = workflow._resolve_eligible_member(
            sqlite_db, "org-w", None, {MembershipRole.REVIEWER}, MembershipRole.APPROVER, auto_route=True
        )
        assert picked == "rev-w"

        # Admin queue with assigned_to_me, status_filter, and classification filter
        admin_actor = {"sub": "rev-w", "organization_id": "org-w", "role": "ORG_ADMIN", "active": True}
        q_res = workflow.get_review_queue(sqlite_db, admin_actor, status_filter="IN_REVIEW", assigned_to_me=True, classification="financial")
        assert q_res.total == 1

        with pytest.raises(workflow.WorkflowError) as bad_q:
            workflow.get_review_queue(sqlite_db, admin_actor, status_filter="INVALID_STATUS")
        assert bad_q.value.status_code == 422

        app_q = workflow.get_approval_queue(sqlite_db, admin_actor, assigned_to_me=True)
        assert app_q.total == 0

        # _load_ocr_text reads ocr_text cleanly
        meta_dir = tmp_path / "metadata"
        meta_dir.mkdir(exist_ok=True)
        (meta_dir / "doc-w.json").write_text(json.dumps({"ocr_text": "OCR content here"}), encoding="utf-8")
        assert workflow._load_ocr_text("doc-w", DocumentStorage(tmp_path), sqlite_db) == "OCR content here"

        # extraction_persistence: error wrapping & get_extraction_response wrapper
        bad_db = MagicMock()
        bad_db.query.side_effect = RuntimeError("db fail")
        with pytest.raises(extraction_persistence.ExtractionPersistenceError):
            extraction_persistence.persist_extraction_result(bad_db, "doc-w", InvoiceExtraction())
        assert extraction_persistence.get_extraction_response(sqlite_db, "doc-w", organization_id="org-w") is not None

        # classification edge fallback when valid category not in CATEGORY_ALIASES & probabilities miss
        monkeypatch.setattr(classification, "CATEGORY_ALIASES", {})
        monkeypatch.setenv("OPENROUTER_API_KEY", "k")
        monkeypatch.setattr(
            classification.httpx,
            "post",
            lambda *a, **kw: SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"decision": "financial", "confidence": 0.77, "probabilities": {"other": 0.2}},
            ),
        )
        c_res = classification.classify_document("text")
        assert c_res.category == DocumentCategory.FINANCIAL and c_res.confidence == 0.77

        # upload edge paths: all-None extraction fields & generic extraction exception & UploadError delete failure
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        cv = canvas.Canvas(buf)
        cv.drawString(72, 750, "Invoice")
        cv.save()
        pdf_bytes = buf.getvalue()

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        monkeypatch.setattr(upload, "extract_text", lambda *a: "Invoice")
        monkeypatch.setattr(upload, "classify_document", lambda *a: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.9))
        monkeypatch.setattr(upload, "extract_structured_fields", lambda *a: InvoiceExtraction())  # all None
        res_none = upload.save_upload(
            UploadFile(file=io.BytesIO(pdf_bytes), filename="n.pdf", headers=Headers({"content-type": "application/pdf"})),
            DocumentStorage(tmp_path),
            {"sub": "u1", "organization_id": "o1"},
        )
        assert res_none["status"] == "CLASSIFIED"

        monkeypatch.setattr(upload, "extract_structured_fields", MagicMock(side_effect=RuntimeError("unexpected ext err")))
        res_err = upload.save_upload(
            UploadFile(file=io.BytesIO(pdf_bytes), filename="e.pdf", headers=Headers({"content-type": "application/pdf"})),
            DocumentStorage(tmp_path),
            {"sub": "u1", "organization_id": "o1"},
        )
        assert res_err["status"] == "CLASSIFIED"
