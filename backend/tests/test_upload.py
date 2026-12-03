import io
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import jwt
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app.db.session import get_db
from main import app
from services.extraction import extract_text
from services import upload
from storage.document_storage import DocumentStorage

SECRET = "test-secret-only-not-for-production-0123456789"


def token(**overrides):
    return jwt.encode({
        "sub": "user_1", "role": "SUBMITTER", "organization_id": "org_1",
        "active": True, "iss": "kagaz", "aud": "kagaz-api",
        "iat": int(time.time()), "exp": int(time.time()) + 300, **overrides,
    }, SECRET, algorithm="HS256")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("JWT_ISSUER", "kagaz")
    monkeypatch.setenv("JWT_AUDIENCE", "kagaz-api")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-key")
    
    from services.classification import ClassificationResult, DocumentCategory
    from services.structured_extraction import StructuredExtractionError
    monkeypatch.setattr("services.upload.classify_document", lambda text: ClassificationResult(category=DocumentCategory.INVOICE, confidence=0.95))
    def no_structured_extraction(*args, **kwargs):
        raise StructuredExtractionError("Structured extraction is not part of these tests")
    monkeypatch.setattr("services.upload.extract_structured_fields", no_structured_extraction)
    monkeypatch.setattr("api.documents.extract_structured_fields", no_structured_extraction)

    app.dependency_overrides[get_db] = lambda: None
    try:
        with TestClient(app, headers={"Authorization": f"Bearer {token()}"}) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def pdf():
    stream = io.BytesIO()
    document = canvas.Canvas(stream)
    document.drawString(72, 800, "Upload integration test")
    document.save()
    return stream.getvalue()


def test_upload_persists_and_can_be_extracted(client, pdf, tmp_path):
    response = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")},
                           data={"organization_id": "forged_org"})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"document_id", "filename", "file_type", "status", "uploaded_at", "category", "confidence", "file_size"}
    assert body["status"] == "CLASSIFIED"
    assert body["category"] == "financial"
    assert body["confidence"] == 0.95
    assert body["file_size"] == len(pdf)
    document_id = body["document_id"]
    assert (tmp_path / f"{document_id}.pdf").read_bytes() == pdf
    metadata = json.loads((tmp_path / "metadata" / f"{document_id}.json").read_text())
    assert metadata["file_size"] == len(pdf)
    assert metadata["submitter_id"] == "user_1"
    assert metadata["organization_id"] == "org_1"
    assert metadata["category"] == "financial"
    assert metadata["confidence"] == 0.95
    assert "Upload integration test" in extract_text(document_id, DocumentStorage(tmp_path))
    another = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")})
    assert another.json()["document_id"] != document_id


@pytest.mark.parametrize("filename,content,mime,status", [
    ("empty.pdf", b"", "application/pdf", 400),
    ("fake.pdf", b"not a PDF", "application/pdf", 400),
    ("broken.pdf", b"%PDF-1.4\nbroken", "application/pdf", 400),
    ("note.txt", b"text", "text/plain", 415),
    ("fake.pdf", b"text", "text/plain", 415),
])
def test_invalid_uploads(client, tmp_path, filename, content, mime, status):
    response = client.post("/api/documents", files={"file": (filename, content, mime)})
    assert response.status_code == status
    assert "code" in response.json()["error"]
    assert not list(tmp_path.rglob("*.pdf"))
    assert not list(tmp_path.rglob("*.json"))


def test_missing_file(client):
    response = client.post("/api/documents")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_FILE"


def test_oversized_upload_is_removed(client, pdf, monkeypatch, tmp_path):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", len(pdf) - 1)
    response = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")})
    assert response.status_code == 413
    assert not list(tmp_path.rglob("*.pdf"))


def test_filename_cannot_control_storage_path(client, pdf, tmp_path):
    response = client.post("/api/documents", files={"file": ("../../invoice.pdf", pdf, "application/pdf")})
    assert response.status_code == 201
    assert response.json()["filename"] == "invoice.pdf"
    assert (tmp_path / f"{response.json()['document_id']}.pdf").is_file()


def test_metadata_failure_rolls_back_document(client, pdf, monkeypatch, tmp_path):
    def fail_metadata(*args, **kwargs):
        raise OSError("simulated storage failure")

    monkeypatch.setattr("services.upload.save_metadata", fail_metadata)
    response = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "STORAGE_FAILURE"
    assert not list(tmp_path.rglob("*.pdf"))
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("claims,status", [
    ({"exp": 1}, 401), ({"aud": "wrong"}, 401), ({"iss": "wrong"}, 401),
    ({"organization_id": ""}, 401), ({"role": "REVIEWER"}, 403),
    ({"active": False}, 403),
])
def test_rejects_invalid_identity(client, pdf, claims, status):
    response = client.post("/api/documents", headers={"Authorization": f"Bearer {token(**claims)}"},
                           files={"file": ("invoice.pdf", pdf, "application/pdf")})
    assert response.status_code == status
    assert "error" in response.json()


def test_rejects_missing_or_empty_authentication(client, pdf):
    response = client.post(
        "/api/documents",
        headers={"Authorization": ""},
        files={"file": ("auth.pdf", pdf, "application/pdf")},
    )
    assert response.status_code == 401


@pytest.mark.skip(reason="Token signatures are verified by Supabase Auth now; self-issued JWT signatures no longer exist.")
def test_rejects_wrong_signature(client):
    forged = jwt.encode({"sub": "user_1"}, "different-secret-that-is-long-enough", algorithm="HS256")
    assert client.post("/api/documents", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


@pytest.mark.skip(reason="Token signatures are verified by Supabase Auth now; self-issued JWT signatures no longer exist.")
def test_missing_secret_fails_closed(client, monkeypatch):
    monkeypatch.delenv("JWT_SECRET")
    assert client.post("/api/documents").status_code == 503
    assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("extra,status", [(0, 201), (1, 413)])
def test_file_size_boundary_with_multipart_overhead(client, pdf, extra, status):
    # Pad before the PDF header (after its signature line) to retain a readable
    # PDF rather than adding trailing bytes that hide its EOF marker.
    # A PDF comment can carry the padding; pypdf repairs the shifted xref.
    header, rest = pdf.split(b"\n", 1)
    padding = upload.MAX_UPLOAD_BYTES + extra - len(pdf) - 2
    content = header + b"\n%" + b" " * padding + b"\n" + rest
    assert len(content) == upload.MAX_UPLOAD_BYTES + extra
    response = client.post("/api/documents", files={"file": ("boundary.pdf", content, "application/pdf")})
    assert response.status_code == status


def test_correct_classification_success(client, pdf, tmp_path, authorize_test_document):
    # First upload a document
    upload_res = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")})
    assert upload_res.status_code == 201
    doc_id = upload_res.json()["document_id"]
    authorize_test_document(doc_id, tmp_path, reviewer_id="user_1")

    reviewer_headers = {"Authorization": f"Bearer {token(role='REVIEWER')}"}

    # Unauthorized submitter cannot correct classification
    unauth_res = client.patch(
        f"/api/documents/{doc_id}/classification",
        json={"category": "general_confidential"},
    )
    assert unauth_res.status_code == 403

    # Now correct its classification with reviewer token
    patch_res = client.patch(
        f"/api/documents/{doc_id}/classification",
        headers=reviewer_headers,
        json={"category": "general_confidential", "notes": "Reclassified by reviewer"},
    )
    assert patch_res.status_code == 200
    body = patch_res.json()
    assert body["category"] == "general_confidential"
    assert body["confidence"] == 1.0
    assert body["is_manually_corrected"] is True
    assert len(body["classification_history"]) == 1
    assert body["classification_history"][0]["previous_category"] == "financial"
    assert body["classification_history"][0]["updated_category"] == "general_confidential"
    assert body["classification_history"][0]["notes"] == "Reclassified by reviewer"

    # Verify GET returns updated data
    get_res = client.get(f"/api/documents/{doc_id}")
    assert get_res.status_code == 200
    assert get_res.json()["category"] == "general_confidential"
    assert get_res.json()["is_manually_corrected"] is True


def test_correct_classification_invalid_category(client, pdf, tmp_path, authorize_test_document):
    upload_res = client.post("/api/documents", files={"file": ("invoice.pdf", pdf, "application/pdf")})
    doc_id = upload_res.json()["document_id"]
    authorize_test_document(doc_id, tmp_path, reviewer_id="user_1")
    reviewer_headers = {"Authorization": f"Bearer {token(role='REVIEWER')}"}

    patch_res = client.patch(
        f"/api/documents/{doc_id}/classification",
        headers=reviewer_headers,
        json={"category": "non_existent_category"},
    )
    assert patch_res.status_code == 422
    assert "Invalid category" in patch_res.text


def test_correct_classification_not_found(client):
    reviewer_headers = {"Authorization": f"Bearer {token(role='REVIEWER')}"}
    patch_res = client.patch(
        "/api/documents/non_existent_doc_id/classification",
        headers=reviewer_headers,
        json={"category": "contract"},
    )
    assert patch_res.status_code == 404


# QA-02: Isolated backend unit tests

import io
import json
from pathlib import Path

import pytest
from fastapi import UploadFile
from reportlab.pdfgen import canvas
from starlette.datastructures import Headers

from services import upload
from services.classification import ClassificationError, ClassificationResult, DocumentCategory
from services.extraction import ExtractionError
from storage.document_storage import DocumentStorage


@pytest.fixture
def storage(tmp_path):
    return DocumentStorage(tmp_path)


@pytest.fixture
def user():
    return {"sub": "submitter_1", "organization_id": "org_1"}


@pytest.fixture
def pdf_bytes():
    stream = io.BytesIO()
    doc = canvas.Canvas(stream)
    doc.drawString(72, 780, "QA-02 unit test")
    doc.save()
    return stream.getvalue()


def make_upload(filename, content, mime="application/pdf"):
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": mime}),
    )


def mock_processing(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-key")
    monkeypatch.setattr(upload, "extract_text", lambda document_id, storage: "Invoice 123")
    monkeypatch.setattr(
        upload,
        "classify_document",
        lambda text: ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.93),
    )
    monkeypatch.setattr(
        upload,
        "extract_structured_fields",
        lambda text, doc_type: (_ for _ in ()).throw(upload.StructuredExtractionError("offline")),
    )


def test_service_persists_file_and_metadata(monkeypatch, storage, user, pdf_bytes):
    mock_processing(monkeypatch)

    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)

    assert result["status"] == "CLASSIFIED"
    assert result["category"] == "financial"
    assert result["confidence"] == 0.93
    assert result["file_size"] == len(pdf_bytes)
    assert result["uploaded_at"].endswith("Z")
    assert (storage.base_dir / f"{result['document_id']}.pdf").read_bytes() == pdf_bytes
    metadata_path = storage.base_dir / "metadata" / f"{result['document_id']}.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["filename"] == "invoice.pdf"
    assert metadata["file_type"] == "application/pdf"
    assert metadata["file_size"] == len(pdf_bytes)
    assert metadata["submitter_id"] == "submitter_1"
    assert metadata["organization_id"] == "org_1"
    assert metadata["storage_path"] == str((storage.base_dir / f"{result['document_id']}.pdf").resolve())


def test_service_removes_path_components_from_filename(monkeypatch, storage, user, pdf_bytes):
    mock_processing(monkeypatch)

    result = upload.save_upload(make_upload(r"C:\user\invoices\invoice.pdf", pdf_bytes), storage, user)

    assert result["filename"] == "invoice.pdf"
    assert (storage.base_dir / f"{result['document_id']}.pdf").is_file()


@pytest.mark.parametrize("filename", [None, "", "   ", "bad\x00name.pdf"])
def test_service_rejects_invalid_filename(storage, user, filename):
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload(filename, b"example"), storage, user)

    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_FILE"
    assert str(exc.value) == "A valid filename is required."
    assert not list(storage.base_dir.rglob("*.json"))


@pytest.mark.parametrize("filename,mime", [("doc.txt", "text/plain"), ("doc.pdf", "image/png")])
def test_service_rejects_unsupported_or_mismatched_type(storage, user, filename, mime):
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload(filename, b"invalid", mime), storage, user)

    assert exc.value.status_code == 415
    assert exc.value.code == "UNSUPPORTED_FILE_TYPE"
    assert str(exc.value) == "Only PDF, PNG, JPG and JPEG files are supported."
    assert not list(storage.base_dir.rglob("*.json"))


@pytest.mark.parametrize(
    "filename,content,mime",
    [
        ("fake.png", b"not a png", "image/png"),
        ("fake.jpeg", b"not a jpeg", "image/jpeg"),
        ("fake.pdf", b"not a pdf", "application/pdf"),
    ],
)
def test_service_rejects_invalid_file_content(storage, user, filename, content, mime):
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload(filename, content, mime), storage, user)

    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_FILE"
    assert not list(storage.base_dir.glob("doc_*"))


def test_service_rejects_upload_beyond_limit(monkeypatch, storage, user):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 10)

    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", b"x" * 11), storage, user)

    assert exc.value.status_code == 413
    assert exc.value.code == "FILE_TOO_LARGE"
    assert str(exc.value) == "Maximum file size is 10 MiB."
    assert not list(storage.base_dir.glob("doc_*"))


def test_service_keeps_upload_when_classification_fails(monkeypatch, storage, user, pdf_bytes):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-key")
    monkeypatch.setattr(upload, "extract_text", lambda document_id, storage: "Invoice text")

    def fail_classification(text):
        raise ClassificationError("provider unavailable")

    monkeypatch.setattr(upload, "classify_document", fail_classification)

    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)

    assert result["status"] == "UPLOADED"
    assert result["category"] == "unknown"
    assert result["confidence"] == 0.0
    assert (storage.base_dir / f"{result['document_id']}.pdf").is_file()
    metadata = json.loads((storage.base_dir / "metadata" / f"{result['document_id']}.json").read_text())
    assert metadata["status"] == "UPLOADED"
    assert metadata["category"] == "unknown"


def test_service_skips_classification_when_extraction_fails(monkeypatch, storage, user, pdf_bytes):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-openrouter-key")
    def fail_extraction(document_id, storage):
        raise ExtractionError("cannot read document")

    def unexpected_classification(text):
        pytest.fail("classification must not run after extraction fails")

    monkeypatch.setattr(upload, "extract_text", fail_extraction)
    monkeypatch.setattr(upload, "classify_document", unexpected_classification)

    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)

    assert result["status"] == "UPLOADED"
    assert result["category"] == "unknown"
    assert result["confidence"] == 0.0


def test_service_rolls_back_document_on_metadata_write_failure(monkeypatch, storage, user, pdf_bytes):
    mock_processing(monkeypatch)

    def fail_metadata(*args, **kwargs):
        raise OSError("simulated metadata storage failure")

    monkeypatch.setattr(upload, "save_metadata", fail_metadata)

    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)

    assert exc.value.status_code == 500
    assert exc.value.code == "STORAGE_FAILURE"
    assert str(exc.value) == "The document could not be stored."
    assert not list(storage.base_dir.glob("doc_*"))
    assert not list((storage.base_dir / "metadata").glob("*.json"))


pytestmark = pytest.mark.usefixtures("stateless_identity")


# QA-16: Exercise the database path and its observable records. These tests
# use a recording session so they do not need PostgreSQL.
class _RecordingUploadSession:
    def __init__(self, *, fail_commit=False):
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.fail_commit = fail_commit

    def add(self, row):
        self.added.append(row)

    def add_all(self, rows):
        self.added.extend(rows)

    def commit(self):
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("simulated database failure")

    def rollback(self):
        self.rollbacks += 1


def _persist_upload_for_mutation_test(db, *, response=None, extraction=None, user=None):
    return upload._persist_to_db(
        db,
        document_id="doc_mutation_test",
        filename="invoice.pdf",
        mime="application/pdf",
        size=123,
        storage_path="/test/invoice.pdf",
        user=user or {"sub": "submitter_1", "organization_id": "org_1", "role": "SUBMITTER"},
        response=response or {"status": "UPLOADED"},
        extraction=extraction,
    )


def test_persist_to_db_without_session_is_a_noop():
    assert _persist_upload_for_mutation_test(None) is True


def test_persist_to_db_saves_document_identity_and_upload_audit():
    import uuid

    from app.models.document import Document, DocumentStatus
    from app.models.workflow import AuditEvent

    db = _RecordingUploadSession()
    actor = str(uuid.uuid4())
    organization = str(uuid.uuid4())
    user = {"sub": actor, "organization_id": organization, "role": "SUBMITTER"}

    assert _persist_upload_for_mutation_test(db, user=user) is True

    documents = [row for row in db.added if isinstance(row, Document)]
    events = [row for row in db.added if isinstance(row, AuditEvent)]
    assert len(documents) == 1
    document = documents[0]
    assert document.id == "doc_mutation_test"
    assert document.organization_id == organization
    assert document.uploaded_by == actor
    assert document.filename == "invoice.pdf"
    assert document.file_type == "application/pdf"
    assert document.file_size == 123
    assert document.storage_path == "/test/invoice.pdf"
    assert document.status == DocumentStatus.UPLOADED
    assert len(events) == 1
    event = events[0]
    assert event.event_type == "DOCUMENT_UPLOADED"
    assert event.document_id == document.id
    assert event.organization_id == organization
    assert event.actor_id == actor
    assert event.actor_type == "USER"
    assert event.actor_role == "SUBMITTER"
    assert event.to_status == "UPLOADED"
    assert event.details == {
        "filename": "invoice.pdf",
        "file_type": "application/pdf",
        "file_size": 123,
    }
    assert db.commits == 1
    assert db.rollbacks == 0


def test_persist_to_db_preserves_legacy_actor_and_organization_ids():
    from app.models.document import Document

    db = _RecordingUploadSession()
    assert _persist_upload_for_mutation_test(db) is True
    document = next(row for row in db.added if isinstance(row, Document))
    assert document.organization_id == "org_1"
    assert document.uploaded_by == "submitter_1"


def test_persist_to_db_saves_classification_and_classified_audit():
    from app.models.document import Document, DocumentStatus
    from app.models.workflow import AuditEvent

    db = _RecordingUploadSession()
    response = {"status": "CLASSIFIED", "category": "financial", "confidence": 0.93}
    assert _persist_upload_for_mutation_test(db, response=response) is True

    document = next(row for row in db.added if isinstance(row, Document))
    events = [row for row in db.added if isinstance(row, AuditEvent)]
    assert document.status == DocumentStatus.CLASSIFIED
    assert document.classification == "financial"
    assert document.classification_confidence == 0.93
    assert [event.event_type for event in events] == [
        "DOCUMENT_UPLOADED",
        "DOCUMENT_CLASSIFIED",
    ]
    classified = events[1]
    assert classified.document_id == document.id
    assert classified.organization_id == document.organization_id
    assert classified.actor_id == "system"
    assert classified.actor_type == "SYSTEM"
    assert classified.actor_role == "SYSTEM"
    assert classified.from_status == "UPLOADED"
    assert classified.to_status == "CLASSIFIED"
    assert classified.details == {"category": "financial", "confidence": 0.93}
    assert db.commits == 1


def test_persist_to_db_saves_nonempty_extracted_fields_and_audit():
    from app.models.document import Document, DocumentStatus
    from app.models.extraction import Extraction
    from app.models.workflow import AuditEvent

    class ExtractedFields:
        def to_flat_dict(self):
            return {
                "vendor": " Acme ", "items": ["pen", "paper"], "empty": None,
                "total": 0, "blank": "   ", "empty_list": [],
            }

        def get_field_confidences(self):
            return {"vendor": 0.9, "items": 0.8}

    db = _RecordingUploadSession()
    response = {"status": "EXTRACTED", "category": "financial", "confidence": 0.93}
    assert _persist_upload_for_mutation_test(
        db, response=response, extraction=ExtractedFields()
    ) is True

    document = next(row for row in db.added if isinstance(row, Document))
    fields = {row.field_name: row for row in db.added if isinstance(row, Extraction)}
    events = [row for row in db.added if isinstance(row, AuditEvent)]
    assert document.status == DocumentStatus.EXTRACTED
    assert set(fields) == {"vendor", "items", "total"}
    assert all(field.document_id == document.id for field in fields.values())
    assert fields["vendor"].value == "Acme"
    assert fields["vendor"].confidence == 0.9
    assert fields["items"].value == "pen, paper"
    assert fields["items"].confidence == 0.8
    assert fields["total"].value == "0"
    assert fields["total"].confidence == 0.0
    extraction_event = next(
        event for event in events if event.event_type == "EXTRACTION_COMPLETED"
    )
    assert extraction_event.document_id == document.id
    assert extraction_event.organization_id == document.organization_id
    assert extraction_event.actor_id == "system"
    assert extraction_event.actor_type == "SYSTEM"
    assert extraction_event.actor_role == "SYSTEM"
    assert extraction_event.from_status == "CLASSIFIED"
    assert extraction_event.to_status == "EXTRACTED"
    assert extraction_event.details == {
        "document_type": "financial",
        "field_count": 5,
        "field_names": ["blank", "empty_list", "items", "total", "vendor"],
    }
    assert [event.event_type for event in events] == [
        "EXTRACTION_COMPLETED", "DOCUMENT_UPLOADED", "DOCUMENT_CLASSIFIED",
    ]
    assert db.commits == 1


def test_persist_to_db_rolls_back_and_reports_commit_failure(caplog):
    db = _RecordingUploadSession(fail_commit=True)
    assert _persist_upload_for_mutation_test(db) is False
    assert db.commits == 1
    assert db.rollbacks == 1
    assert ("services.upload", logging.WARNING,
            "Failed to persist to DB for doc_mutation_test: simulated database failure") in caplog.record_tuples


@pytest.mark.parametrize(
    "identity",
    [
        {},
        {"sub": "submitter_1"},
        {"organization_id": "org_1"},
        {"sub": None, "organization_id": "org_1"},
        {"sub": "submitter_1", "organization_id": None},
        {"sub": "", "organization_id": "org_1"},
        {"sub": "   ", "organization_id": "org_1"},
        {"sub": "submitter_1", "organization_id": ""},
        {"sub": "submitter_1", "organization_id": "   "},
    ],
)
def test_service_rejects_missing_or_blank_membership(storage, identity):
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", b"not processed"), storage, identity)
    assert exc.value.status_code == 403
    assert exc.value.code == "MEMBERSHIP_REQUIRED"
    assert str(exc.value) == "Authenticated organization membership is required."
    assert not list(storage.base_dir.iterdir())


def test_service_with_database_session_persists_document(monkeypatch, storage, user, pdf_bytes):
    from app.models.document import Document

    mock_processing(monkeypatch)
    monkeypatch.setattr(upload, "save_metadata", lambda *args, **kwargs: None)
    db = _RecordingUploadSession()

    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user, db=db)

    documents = [row for row in db.added if isinstance(row, Document)]
    assert len(documents) == 1
    assert documents[0].id == result["document_id"]
    assert documents[0].filename == "invoice.pdf"
    assert documents[0].file_size == len(pdf_bytes)
    assert db.commits == 1
    assert db.rollbacks == 0
    assert (storage.base_dir / f"{result['document_id']}.pdf").read_bytes() == pdf_bytes


def test_service_cleans_stored_file_when_database_commit_fails(
    monkeypatch, storage, user, pdf_bytes
):
    mock_processing(monkeypatch)
    db = _RecordingUploadSession(fail_commit=True)

    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user, db=db)

    assert exc.value.status_code == 500
    assert exc.value.code == "PERSISTENCE_FAILURE"
    assert str(exc.value) == "The document could not be saved. Please upload it again."
    assert db.commits == 1
    assert db.rollbacks == 1
    assert not list(storage.base_dir.glob("doc_*.pdf"))
    assert not list((storage.base_dir / "metadata").glob("*.json"))


@pytest.fixture
def upload_pipeline(monkeypatch):
    """Keep upload processing deterministic and check the data passed between steps."""
    processing = SimpleNamespace(
        ocr=Mock(return_value="Invoice 123\nTotal: 42"),
        classifier=Mock(return_value=ClassificationResult(
            category=DocumentCategory.FINANCIAL, confidence=0.93,
        )),
        fields=Mock(side_effect=upload.StructuredExtractionError("offline")),
    )
    monkeypatch.setattr(upload, "classification_is_configured", lambda: True)
    monkeypatch.setattr(upload, "extract_text", processing.ocr)
    monkeypatch.setattr(upload, "classify_document", processing.classifier)
    monkeypatch.setattr(upload, "extract_structured_fields", processing.fields)
    return processing


def _upload_metadata(storage, result):
    return json.loads(
        (storage.base_dir / "metadata" / f"{result['document_id']}.json").read_text(encoding="utf-8")
    )


def test_upload_error_preserves_message_and_attributes():
    error = upload.UploadError(400, "INVALID_FILE", "Please select a readable file.")
    assert error.status_code == 400
    assert error.code == "INVALID_FILE"
    assert error.args == ("Please select a readable file.",)
    assert str(error) == "Please select a readable file."


@pytest.mark.parametrize("status", ["FAILED", "EXTRACTED", "CLASSIFIED", "UPLOADED", "OTHER"])
@pytest.mark.parametrize("category", [None, "financial"])
def test_database_status_and_classification_audit_require_both_status_and_category(status, category):
    from app.models.document import Document, DocumentStatus
    from app.models.workflow import AuditEvent

    db = _RecordingUploadSession()
    assert _persist_upload_for_mutation_test(
        db, response={"status": status, "category": category, "confidence": 0.7},
    ) is True
    document = next(row for row in db.added if isinstance(row, Document))
    assert document.status == {
        "FAILED": DocumentStatus.FAILED,
        "EXTRACTED": DocumentStatus.EXTRACTED,
        "CLASSIFIED": DocumentStatus.CLASSIFIED,
    }.get(status, DocumentStatus.UPLOADED)
    events = [row for row in db.added if isinstance(row, AuditEvent)]
    expected = ["DOCUMENT_UPLOADED"]
    if category and status in ("EXTRACTED", "CLASSIFIED"):
        expected.append("DOCUMENT_CLASSIFIED")
    assert [event.event_type for event in events] == expected


@pytest.mark.parametrize("role", [None, "", "ORG_ADMIN"])
def test_database_upload_audit_keeps_legacy_actor_and_resolves_role(role):
    from app.models.workflow import AuditEvent

    db = _RecordingUploadSession()
    identity = {"sub": "legacy_actor", "organization_id": "legacy_org"}
    if role is not None:
        identity["role"] = role
    assert _persist_upload_for_mutation_test(db, user=identity) is True
    event = next(row for row in db.added if isinstance(row, AuditEvent))
    assert event.actor_id == "legacy_actor"
    assert event.actor_role == (role or "SUBMITTER")
    assert event.organization_id == "legacy_org"


def test_database_extraction_without_flat_dict_has_no_fields():
    from app.models.extraction import Extraction
    from app.models.workflow import AuditEvent

    db = _RecordingUploadSession()
    fields = SimpleNamespace(get_field_confidences=lambda: {})
    assert _persist_upload_for_mutation_test(db, extraction=fields) is True
    assert not any(isinstance(row, Extraction) for row in db.added)
    event = next(row for row in db.added if isinstance(row, AuditEvent)
                 and row.event_type == "EXTRACTION_COMPLETED")
    assert event.details == {"document_type": None, "field_names": [], "field_count": 0}
    assert db.commits == 1
    assert db.rollbacks == 0


@pytest.mark.parametrize("mime", [None, "", "application/octet-stream", " Application/PDF ; charset=binary"])
def test_upload_accepts_optional_or_parameterized_content_type(
    upload_pipeline, storage, user, pdf_bytes, mime,
):
    file = make_upload("INVOICE.PDF", pdf_bytes, mime or "")
    if mime is None:
        file.headers = Headers()
    result = upload.save_upload(file, storage, user)
    assert result["file_type"] == "application/pdf"
    assert result["filename"] == "INVOICE.PDF"
    assert result["file_size"] == len(pdf_bytes)
    assert (storage.base_dir / f"{result['document_id']}.pdf").read_bytes() == pdf_bytes


def test_upload_response_and_metadata_keep_processing_results(
    upload_pipeline, storage, user, pdf_bytes, caplog,
):
    before = datetime.now(timezone.utc)
    with caplog.at_level(logging.INFO, logger="services.upload"):
        result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    after = datetime.now(timezone.utc)
    assert set(result) == {
        "document_id", "filename", "file_type", "status", "uploaded_at",
        "category", "confidence", "file_size",
    }
    assert result["document_id"].startswith("doc_")
    assert result["filename"] == "invoice.pdf"
    assert result["file_type"] == "application/pdf"
    assert result["status"] == "CLASSIFIED"
    assert result["category"] == "financial"
    assert result["confidence"] == 0.93
    assert result["file_size"] == len(pdf_bytes)
    assert result["uploaded_at"].endswith("Z")
    assert before <= datetime.fromisoformat(result["uploaded_at"]) <= after
    metadata = _upload_metadata(storage, result)
    assert metadata == {
        **result, "submitter_id": user["sub"], "organization_id": user["organization_id"],
        "storage_path": str((storage.base_dir / f"{result['document_id']}.pdf").resolve()),
        "ocr_text_length": len(upload_pipeline.ocr.return_value),
    }
    upload_pipeline.ocr.assert_called_once_with(result["document_id"], storage)
    upload_pipeline.classifier.assert_called_once_with(upload_pipeline.ocr.return_value)
    upload_pipeline.fields.assert_called_once_with(upload_pipeline.ocr.return_value, "financial")
    assert ("services.upload", logging.INFO,
            f"OCR complete for {result['document_id']}: 21 chars") in caplog.record_tuples
    assert ("services.upload", logging.INFO,
            f"Classified {result['document_id']} as 'financial' (confidence=0.93)") in caplog.record_tuples


def test_upload_without_classification_configuration_keeps_ocr(
    monkeypatch, upload_pipeline, storage, user, pdf_bytes, caplog,
):
    monkeypatch.setattr(upload, "classification_is_configured", lambda: False)
    with caplog.at_level(logging.INFO, logger="services.upload"):
        result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    assert result["status"] == "UPLOADED"
    assert "category" not in result
    assert "confidence" not in result
    assert _upload_metadata(storage, result)["ocr_text_length"] == len(upload_pipeline.ocr.return_value)
    upload_pipeline.ocr.assert_called_once_with(result["document_id"], storage)
    upload_pipeline.classifier.assert_not_called()
    upload_pipeline.fields.assert_not_called()
    assert ("services.upload", logging.INFO,
            f"Skipping AI classification for {result['document_id']}; no classification API key is configured") in caplog.record_tuples


def test_upload_passes_filtered_fields_and_confidences_to_metadata_and_database(
    monkeypatch, upload_pipeline, storage, user, pdf_bytes, caplog,
):
    extraction = SimpleNamespace(
        to_flat_dict=lambda: {"vendor": "Acme", "total": 0, "paid": False, "missing": None},
        get_field_confidences=lambda: {"vendor": 0.95, "total": 0.8, "paid": 0.6, "missing": 0.1},
    )
    upload_pipeline.fields.side_effect = None
    upload_pipeline.fields.return_value = extraction
    persist = Mock(return_value=True)
    metadata = Mock()
    monkeypatch.setattr(upload, "_persist_to_db", persist)
    monkeypatch.setattr(upload, "save_metadata", metadata)
    db = object()
    with caplog.at_level(logging.INFO, logger="services.upload"):
        result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user, db=db)
    assert result["status"] == "EXTRACTED"
    assert result["category"] == "financial"
    assert result["confidence"] == 0.93
    upload_pipeline.fields.assert_called_once_with(upload_pipeline.ocr.return_value, "financial")
    persist.assert_called_once_with(
        db, document_id=result["document_id"], filename="invoice.pdf", mime="application/pdf",
        size=len(pdf_bytes), storage_path=str((storage.base_dir / f"{result['document_id']}.pdf").resolve()),
        user=user, response=result, extraction=extraction,
    )
    metadata.assert_called_once_with(result["document_id"], {
        **result, "storage_path": str((storage.base_dir / f"{result['document_id']}.pdf").resolve()),
        "submitter_id": user["sub"], "organization_id": user["organization_id"],
        "ocr_text_length": len(upload_pipeline.ocr.return_value),
        "extracted_fields": {"vendor": "Acme", "total": 0, "paid": False},
        "extracted_confidence": {"vendor": 0.95, "total": 0.8, "paid": 0.6},
    }, storage, db)
    assert ("services.upload", logging.INFO,
            f"Field extraction complete for {result['document_id']}: 3 field(s) found") in caplog.record_tuples


@pytest.mark.parametrize("fields", [{}, {"vendor": None}])
def test_upload_with_no_extracted_values_stays_classified(
    monkeypatch, upload_pipeline, storage, user, pdf_bytes, fields,
):
    upload_pipeline.fields.side_effect = None
    upload_pipeline.fields.return_value = SimpleNamespace(
        to_flat_dict=lambda: fields, get_field_confidences=lambda: {"vendor": 0.1},
    )
    persist = Mock(return_value=True)
    monkeypatch.setattr(upload, "_persist_to_db", persist)
    monkeypatch.setattr(upload, "save_metadata", Mock())
    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user, db=object())
    assert result["status"] == "CLASSIFIED"
    assert persist.call_args.kwargs["extraction"] is None
    metadata = upload.save_metadata.call_args.args[1]
    assert "extracted_fields" not in metadata
    assert "extracted_confidence" not in metadata


@pytest.mark.parametrize("step,error", [
    ("ocr", ExtractionError("OCR unavailable")),
    ("classifier", ClassificationError("classification unavailable")),
])
def test_upload_processing_failure_keeps_file_and_records_unknown_category(
    upload_pipeline, storage, user, pdf_bytes, step, error, caplog,
):
    getattr(upload_pipeline, step).side_effect = error
    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    assert result["status"] == "UPLOADED"
    assert result["category"] == "unknown"
    assert result["confidence"] == 0.0
    metadata = _upload_metadata(storage, result)
    assert metadata["ocr_text_length"] == (0 if step == "ocr" else len(upload_pipeline.ocr.return_value))
    assert metadata["category"] == "unknown"
    assert "extracted_fields" not in metadata
    assert (storage.base_dir / f"{result['document_id']}.pdf").read_bytes() == pdf_bytes
    upload_pipeline.fields.assert_not_called()
    if step == "ocr":
        upload_pipeline.classifier.assert_not_called()
    assert ("services.upload", logging.WARNING,
            f"Document processing did not complete for {result['document_id']}: {error}") in caplog.record_tuples


@pytest.mark.parametrize("error", [
    upload.StructuredExtractionError("missing fields"),
    upload.UnsupportedDocumentTypeError("unsupported category"),
    RuntimeError("provider failure"),
])
def test_upload_field_extraction_errors_preserve_classification(
    upload_pipeline, storage, user, pdf_bytes, error,
):
    upload_pipeline.fields.side_effect = error
    result = upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    assert result["status"] == "CLASSIFIED"
    assert result["category"] == "financial"
    assert result["confidence"] == 0.93
    assert "extracted_fields" not in _upload_metadata(storage, result)


def test_empty_upload_has_specific_error_and_does_not_delete_unpublished_document(monkeypatch, storage, user):
    delete = Mock()
    monkeypatch.setattr(storage, "delete", delete)
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", b""), storage, user)
    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_FILE"
    assert str(exc.value) == "The uploaded file is empty."
    delete.assert_not_called()
    assert not list(storage.base_dir.iterdir())


def test_failed_storage_reports_cause_without_deleting_unpublished_document(
    monkeypatch, upload_pipeline, storage, user, pdf_bytes, caplog,
):
    error = RuntimeError("storage offline")
    monkeypatch.setattr(storage, "store", Mock(side_effect=error))
    delete = Mock()
    monkeypatch.setattr(storage, "delete", delete)
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    assert exc.value.status_code == 500
    assert exc.value.code == "STORAGE_FAILURE"
    assert str(exc.value) == "The document could not be stored."
    assert exc.value.__cause__ is error
    delete.assert_not_called()
    upload_pipeline.ocr.assert_not_called()
    records = [r for r in caplog.records if r.name == "services.upload"]
    assert len(records) == 1
    document_id = storage.store.call_args.args[1]
    assert records[0].getMessage() == f"Failed to store upload {document_id}"
    assert records[0].exc_info[1] is error


@pytest.mark.parametrize("failure", [OSError("disk full"), upload.UploadError(500, "CUSTOM", "failed")])
def test_upload_cleans_both_file_and_partial_metadata_after_publication(
    monkeypatch, upload_pipeline, storage, user, pdf_bytes, failure,
):
    def partial_metadata(document_id, metadata, storage, db):
        directory = storage.base_dir / "metadata"
        directory.mkdir(exist_ok=True)
        (directory / f"{document_id}.json").write_text("partial", encoding="utf-8")
        raise failure

    monkeypatch.setattr(upload, "save_metadata", partial_metadata)
    with pytest.raises(upload.UploadError) as exc:
        upload.save_upload(make_upload("invoice.pdf", pdf_bytes), storage, user)
    if isinstance(failure, OSError):
        assert exc.value.status_code == 500
        assert exc.value.code == "STORAGE_FAILURE"
        assert str(exc.value) == "The document could not be stored."
        assert exc.value.__cause__ is failure
    else:
        assert exc.value is failure
    assert not list(storage.base_dir.glob("doc_*"))
    assert not list((storage.base_dir / "metadata").glob("*.json"))


def test_upload_reads_in_bounded_chunks(upload_pipeline, storage, user, pdf_bytes):
    stream = Mock(wraps=io.BytesIO(pdf_bytes + b" " * (2 * upload.CHUNK_BYTES)))
    file = make_upload("invoice.pdf", b"")
    file.file = stream
    result = upload.save_upload(file, storage, user)
    assert result["file_size"] == len(pdf_bytes) + 2 * upload.CHUNK_BYTES
    assert stream.read.call_count >= 4
    assert all(call.args == (upload.CHUNK_BYTES,) for call in stream.read.call_args_list)


@pytest.mark.parametrize("kind", ["bad_header", "empty", "encrypted"])
def test_pdf_validation_rejects_unreadable_documents_with_specific_cause(tmp_path, kind):
    from pypdf import PdfWriter

    path = tmp_path / "invalid.pdf"
    if kind == "bad_header":
        path.write_bytes(b"not a PDF")
    else:
        writer = PdfWriter()
        if kind == "encrypted":
            writer.add_blank_page(width=72, height=72)
            writer.encrypt("secret")
        with path.open("wb") as destination:
            writer.write(destination)
    with pytest.raises(upload.UploadError) as exc:
        upload._validate_pdf(path)
    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_FILE"
    assert str(exc.value) == "Provide a readable, unencrypted PDF with at least one page."
    assert isinstance(exc.value.__cause__, ValueError)
    assert str(exc.value.__cause__) == (
        "Missing PDF header" if kind == "bad_header" else "Encrypted or empty PDF"
    )


@pytest.mark.parametrize("ext", [".png", ".jpg", ".jpeg"])
def test_image_validation_error_names_expected_format(tmp_path, ext):
    path = tmp_path / f"invalid{ext}"
    path.write_bytes(b"invalid image data")
    with pytest.raises(upload.UploadError) as exc:
        upload._validate_image(path, ext)
    assert exc.value.status_code == 400
    assert exc.value.code == "INVALID_FILE"
    assert str(exc.value) == f"The uploaded file does not appear to be a valid {ext[1:].upper()} image."


@pytest.mark.parametrize("validator,args", [(upload._validate_pdf, ()), (upload._validate_image, (".png",))])
def test_validation_preserves_storage_read_errors(tmp_path, validator, args):
    with pytest.raises(FileNotFoundError):
        validator(tmp_path / "missing", *args)
