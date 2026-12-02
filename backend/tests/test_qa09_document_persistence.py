"""QA-09 database integration tests. Set QA09_TEST_DATABASE_URL to a migrated QA PostgreSQL DB."""

import io
import json
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import api.documents as routes
import services.upload as upload_service
from api.auth import get_current_user
from app.core.permissions import Permission
from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.workflow import AuditEvent
from app.schemas.extraction import ExtractedField, InvoiceExtraction
from main import app
from services.classification import ClassificationResult, DocumentCategory
from services.structured_extraction import StructuredExtractionError


INVOICE = "INV-QA09-1042"


@dataclass(frozen=True)
class Case:
    storage: Path
    org: str
    user: str


@pytest.fixture
def case(tmp_path):
    url = os.getenv("QA09_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA09_TEST_DATABASE_URL to run QA-09 against PostgreSQL")
    if make_url(url).get_backend_name() != "postgresql":
        pytest.fail("QA09_TEST_DATABASE_URL must point to PostgreSQL")

    sample = Case(tmp_path, str(uuid4()), str(uuid4()))
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT metadata_json FROM documents LIMIT 0"))
        try:
            yield sample
        finally:
            # Each test owns a unique tenant and submitter. Child rows cascade.
            with engine.begin() as conn:
                conn.execute(delete(Document).where(
                    Document.organization_id == sample.org,
                    Document.uploaded_by == sample.user,
                ))
    finally:
        engine.dispose()


def invoice_pdf():
    stream = io.BytesIO()
    canvas = Canvas(stream)
    canvas.drawString(72, 750, f"Invoice number: {INVOICE}")
    canvas.save()
    return stream.getvalue()


def classify_invoice(content):
    assert INVOICE in content, "The classifier did not receive the PDF text"
    return ClassificationResult(category=DocumentCategory.FINANCIAL, confidence=0.98)


def extract_invoice(content, category):
    assert INVOICE in content and category == "financial"
    return InvoiceExtraction(invoice_number=ExtractedField.present(INVOICE, confidence=0.99))


def fail_extraction(content, category):
    raise StructuredExtractionError("QA-09 simulated provider failure")


@contextmanager
def backend(case):
    engine = create_engine(os.environ["QA09_TEST_DATABASE_URL"])

    def request_session():
        with Session(engine) as session:
            yield session

    def identity():
        return {
            "sub": case.user,
            "organization_id": case.org,
            "role": "SUBMITTER",
            "active": True,
            "permissions": [
                Permission.DOCUMENTS_READ_EXTRACTION.value,
                Permission.DOCUMENTS_RUN_EXTRACTION.value,
            ],
        }

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DOCUMENT_STORAGE_DIR", str(case.storage))
            patch.setenv("S3_DOCUMENT_BUCKET", "")
            patch.setitem(app.dependency_overrides, get_db, request_session)
            patch.setitem(app.dependency_overrides, get_current_user, identity)
            patch.setattr(upload_service, "classification_is_configured", lambda: True)
            patch.setattr(upload_service, "classify_document", classify_invoice)
            patch.setattr(upload_service, "extract_structured_fields", extract_invoice)
            patch.setattr(routes, "extract_structured_fields", extract_invoice)
            with TestClient(app) as client:
                yield client, engine
    finally:
        engine.dispose()


def upload(client, expected_status):
    response = client.post("/api/documents", files={"file": ("invoice.pdf", invoice_pdf(), "application/pdf")})
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["status"] == expected_status, result
    assert result["category"] == "financial"
    return result["document_id"]


def field_rows(session, doc_id):
    return session.execute(
        select(Extraction.field_name, Extraction.value).where(Extraction.document_id == doc_id)
    ).all()


def upload_in_backend(case):
    with backend(case) as (client, engine):
        doc_id = upload(client, "EXTRACTED")
        with Session(engine) as session:
            doc = session.get(Document, doc_id)
            assert doc is not None
            assert (doc.organization_id, doc.uploaded_by) == (case.org, case.user)
            assert doc.status == DocumentStatus.EXTRACTED
            assert doc.classification == "financial"
            assert field_rows(session, doc_id) == [("invoice_number", INVOICE)]
        return doc_id


def check_restarted_backend(case, doc_id):
    with backend(case) as (client, _):
        path = f"/api/documents/{doc_id}"
        document = client.get(path)
        assert document.status_code == 200, document.text
        metadata = document.json()
        assert metadata["document_id"] == doc_id
        assert metadata["filename"] == "invoice.pdf"
        assert metadata["status"] == "EXTRACTED"
        assert metadata["category"] == "financial"
        result = client.get(f"{path}/extract")
        assert result.status_code == 200, result.text
        assert result.json()["fields"] == {"invoice_number": INVOICE}


def in_new_process(fn, *args):
    # A completed pool shuts down its worker before the next backend starts.
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(fn, *args).result()


def test_extraction_survives_backend_restart_without_local_json(case):
    doc_id = in_new_process(upload_in_backend, case)
    (case.storage / "metadata" / f"{doc_id}.json").unlink(missing_ok=True)
    in_new_process(check_restarted_backend, case, doc_id)


def test_stale_local_json_cannot_override_postgres(case):
    with backend(case) as (client, engine):
        doc_id = upload(client, "EXTRACTED")
        with Session(engine) as session:
            doc = session.get(Document, doc_id)
            assert doc.filename == "invoice.pdf"
            assert doc.metadata_json["filename"] == "invoice.pdf"
            stale = dict(doc.metadata_json, filename="stale-copy.pdf")
        sidecar = case.storage / "metadata" / f"{doc_id}.json"
        sidecar.parent.mkdir(exist_ok=True)
        sidecar.write_text(json.dumps(stale), encoding="utf-8")
        response = client.get(f"/api/documents/{doc_id}")
        assert response.status_code == 200, response.text
        assert response.json()["filename"] == "invoice.pdf", "Stale local JSON overrode PostgreSQL"


def test_failed_extraction_is_audited_and_retry_saves_fields_once(case, monkeypatch):
    with backend(case) as (client, engine):
        with monkeypatch.context() as patch:
            patch.setattr(upload_service, "extract_structured_fields", fail_extraction)
            doc_id = upload(client, "CLASSIFIED")
            patch.setattr(routes, "extract_structured_fields", fail_extraction)
            path = f"/api/documents/{doc_id}/extract"
            failure = client.post(path)
            assert failure.status_code == 422, failure.text

        with Session(engine) as session:
            assert session.get(Document, doc_id).status == DocumentStatus.CLASSIFIED
            assert field_rows(session, doc_id) == []
            failures = session.scalars(select(AuditEvent.event_type).where(
                AuditEvent.document_id == doc_id,
                AuditEvent.event_type == "EXTRACTION_FAILED",
            )).all()
            assert failures, "The API reported a failure without a durable audit event"

        for _ in range(2):
            retry = client.post(path)
            assert retry.status_code == 200, retry.text
            assert retry.json()["fields"] == {"invoice_number": INVOICE}
            with Session(engine) as session:
                assert session.get(Document, doc_id).status == DocumentStatus.EXTRACTED
                assert field_rows(session, doc_id) == [("invoice_number", INVOICE)]
