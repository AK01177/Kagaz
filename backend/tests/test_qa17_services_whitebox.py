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
