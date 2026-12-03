"""QA-16: exact-behaviour tests for services/upload.py (service level, no HTTP, OCR/AI stubbed)."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import UploadFile
from pypdf import PdfWriter
from starlette.datastructures import Headers

from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.workflow import AuditEvent
from services import upload
from services.classification import ClassificationError, ClassificationResult, DocumentCategory
from services.extraction import ExtractionError
from services.structured_extraction import StructuredExtractionError, UnsupportedDocumentTypeError
from services.upload import UploadError
from storage.document_storage import DocumentStorage
from tests.qa16.workflow_world import wf_db  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 24
USER = {"sub": "user-1", "organization_id": "org-1", "role": "SUBMITTER"}


def make_pdf(pages: int = 1, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    if password:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


_CT_BY_EXT = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def make_upload(filename, content: bytes, content_type="auto") -> UploadFile:
    if content_type == "auto":
        content_type = _CT_BY_EXT.get(Path(filename or "").suffix.lower(), "application/octet-stream")
    headers =Headers({"content-type": content_type}) if content_type is not None else Headers({})
    return UploadFile(file=io.BytesIO(content), filename=filename, headers=headers)


class FakeExtraction:
    def __init__(self, fields: dict, confidences: dict | None = None) -> None:
        self._fields, self._conf = fields, confidences or {}

    def to_flat_dict(self) -> dict:
        return dict(self._fields)

    def get_field_confidences(self) -> dict:
        return dict(self._conf)


@pytest.fixture()
def storage(tmp_path: Path) -> DocumentStorage:
    return DocumentStorage(str(tmp_path / "store"))


@pytest.fixture(autouse=True)
def _stub_processing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(upload, "extract_text", lambda document_id, storage: "ocr text")
    monkeypatch.setattr(upload, "classification_is_configured", lambda: False)


def _configure_ai(monkeypatch, *, category=DocumentCategory.FINANCIAL, confidence=0.93, extraction=None, extraction_exc=None):
    monkeypatch.setattr(upload, "classification_is_configured", lambda: True)
    monkeypatch.setattr(
        upload, "classify_document", lambda text: ClassificationResult(category=category, confidence=confidence)
    )

    def _extract(text, doc_type):
        if extraction_exc is not None:
            raise extraction_exc
        return extraction

    monkeypatch.setattr(upload, "extract_structured_fields", _extract)


def _meta(storage: DocumentStorage, document_id: str) -> dict:
    return json.loads((storage.base_dir / "metadata" / f"{document_id}.json").read_text(encoding="utf-8"))


def _fail(exc: pytest.ExceptionInfo) -> tuple:
    return exc.value.status_code, exc.value.code, str(exc.value)


# ======================================================================================
# UploadError
# ======================================================================================


def test_upload_error_fields() -> None:
    e = UploadError(418, "TEAPOT", "short and stout")
    assert (e.status_code, e.code, str(e)) == (418, "TEAPOT", "short and stout")
    assert isinstance(e, Exception)


# ======================================================================================
# _validate_pdf
# ======================================================================================


def test_validate_pdf_accepts_readable_pdf(tmp_path: Path) -> None:
    p = tmp_path / "a.pdf"
    p.write_bytes(make_pdf())
    assert upload._validate_pdf(p) is None


@pytest.mark.parametrize(
    "content",
    [b"", b"hello world", b"%PDF", b"%pdf-1.4 lowercase", b" %PDF-1.4", b"%PDF-garbage-not-a-real-pdf"],
)
def test_validate_pdf_rejects_bad_content(tmp_path: Path, content: bytes) -> None:
    p = tmp_path / "a.pdf"
    p.write_bytes(content)
    with pytest.raises(UploadError) as exc:
        upload._validate_pdf(p)
    assert _fail(exc) == (400, "INVALID_FILE", "Provide a readable, unencrypted PDF with at least one page.")


def test_validate_pdf_rejects_encrypted(tmp_path: Path) -> None:
    p = tmp_path / "a.pdf"
    p.write_bytes(make_pdf(password="secret"))
    with pytest.raises(UploadError) as exc:
        upload._validate_pdf(p)
    assert exc.value.code == "INVALID_FILE"


def test_validate_pdf_rejects_zero_page_pdf(tmp_path: Path) -> None:
    p = tmp_path / "a.pdf"
    p.write_bytes(make_pdf(pages=0))
    with pytest.raises(UploadError) as exc:
        upload._validate_pdf(p)
    assert exc.value.status_code == 400


def test_validate_pdf_chains_original_cause(tmp_path: Path) -> None:
    p = tmp_path / "a.pdf"
    p.write_bytes(b"nope")
    with pytest.raises(UploadError) as exc:
        upload._validate_pdf(p)
    assert isinstance(exc.value.__cause__, ValueError) and "Missing PDF header" in str(exc.value.__cause__)


def test_validate_pdf_reraises_os_errors_unchanged(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        upload._validate_pdf(tmp_path / "missing.pdf")


# ======================================================================================
# _validate_image
# ======================================================================================


@pytest.mark.parametrize("content,ext", [(PNG, ".png"), (JPEG, ".jpg"), (JPEG, ".jpeg"), (b"\xff\xd8\xff", ".jpg")])
def test_validate_image_accepts_known_signatures(tmp_path: Path, content, ext) -> None:
    p = tmp_path / f"a{ext}"
    p.write_bytes(content)
    assert upload._validate_image(p, ext) is None


@pytest.mark.parametrize(
    "content,ext,label",
    [
        (b"not an image", ".png", "PNG"),
        (b"GIF89a-------", ".jpg", "JPG"),
        (b"", ".jpeg", "JPEG"),
        (b"\x89PNG", ".png", "PNG"),  # truncated signature
        (b"junk" + PNG, ".png", "PNG"),  # signature must be at the start
        (b"\xff\xd8", ".jpg", "JPG"),
    ],
)
def test_validate_image_rejects_wrong_content(tmp_path: Path, content, ext, label) -> None:
    p = tmp_path / f"a{ext}"
    p.write_bytes(content)
    with pytest.raises(UploadError) as exc:
        upload._validate_image(p, ext)
    assert _fail(exc) == (400, "INVALID_FILE", f"The uploaded file does not appear to be a valid {label} image.")


def test_validate_image_only_reads_the_header(tmp_path: Path) -> None:
    p = tmp_path / "a.png"
    p.write_bytes(PNG + b"\x00" * 100_000)
    assert upload._validate_image(p, ".png") is None


def test_validate_image_reraises_os_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        upload._validate_image(tmp_path / "missing.png", ".png")


def test_supported_extension_table() -> None:
    assert upload.SUPPORTED_MIME_BY_EXT == {
        ".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    }
    assert upload.MAX_UPLOAD_BYTES == 10 * 1024 * 1024 and upload.CHUNK_BYTES == 64 * 1024


# ======================================================================================
# save_upload - request validation
# ======================================================================================


@pytest.mark.parametrize(
    "user",
    [{}, {"sub": "u"}, {"organization_id": "o"}, {"sub": "", "organization_id": "o"}, {"sub": "u", "organization_id": "  "},
     {"sub": None, "organization_id": "o"}, {"sub": "u", "organization_id": None}],
)
def test_save_upload_requires_membership(storage, user) -> None:
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.pdf", make_pdf()), storage, user)
    assert _fail(exc) == (403, "MEMBERSHIP_REQUIRED", "Authenticated organization membership is required.")


@pytest.mark.parametrize("filename", [None, "", "   ", "dir/", "dir\\", "a\x00.pdf"])
def test_save_upload_requires_valid_filename(storage, filename) -> None:
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload(filename, make_pdf()), storage, USER)
    assert _fail(exc) == (400, "INVALID_FILE", "A valid filename is required.")


@pytest.mark.parametrize("filename", ["a.txt", "a", "a.gif", "a.pdf.exe", "pdf", ".pdfx", "a.docx"])
def test_save_upload_rejects_unsupported_extension(storage, filename) -> None:
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload(filename, b"data"), storage, USER)
    assert _fail(exc) == (415, "UNSUPPORTED_FILE_TYPE", "Only PDF, PNG, JPG and JPEG files are supported.")


@pytest.mark.parametrize(
    "filename,content,mime",
    [("a.pdf", make_pdf(), "image/png"), ("a.png", PNG, "application/pdf"), ("a.jpg", JPEG, "text/plain"),
     ("a.pdf", make_pdf(), "application/json")],
)
def test_save_upload_rejects_content_type_mismatch(storage, filename, content, mime) -> None:
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload(filename, content, mime), storage, USER)
    assert _fail(exc) == (415, "UNSUPPORTED_FILE_TYPE", "Only PDF, PNG, JPG and JPEG files are supported.")


@pytest.mark.parametrize(
    "mime",
    ["application/pdf", "APPLICATION/PDF", "application/pdf; charset=binary", "  application/pdf ",
     "application/octet-stream", "", None],
)
def test_save_upload_accepts_consistent_or_ambiguous_content_type(storage, mime) -> None:
    res = upload.save_upload(make_upload("a.pdf", make_pdf(), mime), storage, USER)
    assert res["file_type"] == "application/pdf"


def test_save_upload_accepts_octet_stream_for_images(storage) -> None:
    res = upload.save_upload(make_upload("a.png", PNG, "application/octet-stream"), storage, USER)
    assert res["file_type"] == "image/png"


@pytest.mark.parametrize(
    "filename,content,mime_expected",
    [("a.pdf", make_pdf(), "application/pdf"), ("A.PDF", make_pdf(), "application/pdf"), ("a.png", PNG, "image/png"),
     ("a.JPG", JPEG, "image/jpeg"), ("a.jpeg", JPEG, "image/jpeg")],
)
def test_save_upload_canonical_mime_comes_from_extension(storage, filename, content, mime_expected) -> None:
    ct = {"application/pdf": "application/pdf", "image/png": "image/png", "image/jpeg": "image/jpeg"}[mime_expected]
    assert upload.save_upload(make_upload(filename, content, ct), storage, USER)["file_type"] == mime_expected


@pytest.mark.parametrize(
    "raw,expected",
    [("a.pdf", "a.pdf"), ("some/dir/a.pdf", "a.pdf"), ("some\\dir\\a.pdf", "a.pdf"), ("..\\..\\etc\\a.pdf", "a.pdf"),
     ("/abs/a.pdf", "a.pdf"), ("  spaced.pdf  ", "spaced.pdf"), ("mixed/dir\\a.pdf", "a.pdf")],
)
def test_save_upload_strips_path_components(storage, raw, expected) -> None:
    assert upload.save_upload(make_upload(raw, make_pdf()), storage, USER)["filename"] == expected


# ======================================================================================
# save_upload - size handling
# ======================================================================================


def test_save_upload_rejects_empty_file(storage) -> None:
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.png", b""), storage, USER)
    assert _fail(exc) == (400, "INVALID_FILE", "The uploaded file is empty.")


def test_save_upload_size_limit_boundary(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 40)
    ok = upload.save_upload(make_upload("a.png", PNG + b"\x00" * 8, "image/png"), storage, USER)  # exactly 40 bytes
    assert ok["file_size"] == 40
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.png", PNG + b"\x00" * 9, "image/png"), storage, USER)  # 41 bytes
    assert _fail(exc) == (413, "FILE_TOO_LARGE", "Maximum file size is 10 MiB.")


def test_save_upload_counts_size_across_chunks(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "CHUNK_BYTES", 7)
    content = PNG + b"\x01" * 13
    res = upload.save_upload(make_upload("a.png", content, "image/png"), storage, USER)
    assert res["file_size"] == len(content)
    assert storage.resolve(res["document_id"]).read_bytes() == content


def test_save_upload_limit_applies_across_chunks(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "CHUNK_BYTES", 5)
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 20)
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.png", PNG + b"\x00" * 20, "image/png"), storage, USER)
    assert exc.value.code == "FILE_TOO_LARGE"


def test_oversize_upload_is_never_stored(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 10)
    with pytest.raises(UploadError):
        upload.save_upload(make_upload("a.png", PNG, "image/png"), storage, USER)
    assert not storage.base_dir.exists() or list(storage.base_dir.glob("*")) == []


@pytest.mark.parametrize("filename,content", [("a.pdf", b"%PDF-1.4 but broken"), ("a.png", b"plain text"), ("a.jpg", PNG)])
def test_save_upload_validates_content_by_extension(storage, filename, content) -> None:
    if filename == "a.jpg":
        res = upload.save_upload(make_upload(filename, content, "image/jpeg"), storage, USER)  # PNG magic passes the image check
        assert res["file_type"] == "image/jpeg"
        return
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload(filename, content, None), storage, USER)
    assert exc.value.code == "INVALID_FILE" and exc.value.status_code == 400


def test_invalid_content_is_never_stored(storage) -> None:
    with pytest.raises(UploadError):
        upload.save_upload(make_upload("a.png", b"not an image"), storage, USER)
    assert not storage.base_dir.exists() or list(storage.base_dir.glob("*.png")) == []


# ======================================================================================
# save_upload - success paths
# ======================================================================================


def test_save_upload_without_ai_returns_uploaded_response_and_metadata(storage) -> None:
    content = make_pdf()
    res = upload.save_upload(make_upload("Invoice.PDF", content), storage, USER)
    assert set(res) == {"document_id", "filename", "file_type", "status", "uploaded_at", "file_size"}
    assert re.fullmatch(r"doc_[0-9a-f]{32}", res["document_id"])
    assert res["filename"] == "Invoice.PDF" and res["status"] == "UPLOADED" and res["file_size"] == len(content)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", res["uploaded_at"])
    stored = storage.resolve(res["document_id"])
    assert stored.suffix == ".pdf" and stored.read_bytes() == content
    meta = _meta(storage, res["document_id"])
    assert meta["submitter_id"] == "user-1" and meta["organization_id"] == "org-1"
    assert meta["file_size"] == len(content) and meta["ocr_text_length"] == len("ocr text")
    assert meta["storage_path"] == str(stored.resolve()) and meta["status"] == "UPLOADED"
    assert "extracted_fields" not in meta and "category" not in meta


def test_save_upload_generates_unique_ids(storage) -> None:
    ids = {upload.save_upload(make_upload("a.png", PNG), storage, USER)["document_id"] for _ in range(3)}
    assert len(ids) == 3


def test_save_upload_passes_document_id_and_storage_to_ocr(storage, monkeypatch) -> None:
    seen = {}

    def fake_ocr(document_id, st):
        seen["args"] = (document_id, st)
        assert st.resolve(document_id).exists()  # the file is stored before OCR runs
        return "x" * 5

    monkeypatch.setattr(upload, "extract_text", fake_ocr)
    res = upload.save_upload(make_upload("a.png", PNG), storage, USER)
    assert seen["args"] == (res["document_id"], storage)
    assert _meta(storage, res["document_id"])["ocr_text_length"] == 5


def test_save_upload_classifies_when_configured(storage, monkeypatch) -> None:
    _configure_ai(monkeypatch, extraction=FakeExtraction({}))
    res = upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert (res["category"], res["confidence"], res["status"]) == ("financial", 0.93, "CLASSIFIED")
    meta = _meta(storage, res["document_id"])
    assert meta["category"] == "financial" and meta["status"] == "CLASSIFIED" and "extracted_fields" not in meta


def test_save_upload_passes_ocr_text_to_classifier_and_extractor(storage, monkeypatch) -> None:
    calls = {}
    monkeypatch.setattr(upload, "classification_is_configured", lambda: True)
    monkeypatch.setattr(upload, "classify_document", lambda text: calls.setdefault("cls", text) and ClassificationResult(category=DocumentCategory.HR_DOCUMENTS, confidence=0.5))
    monkeypatch.setattr(upload, "extract_structured_fields", lambda text, t: calls.update(ext=(text, t)) or FakeExtraction({}))
    upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert calls["cls"] == "ocr text" and calls["ext"] == ("ocr text", "hr_documents")


def test_save_upload_extracts_fields_and_filters_none_values(storage, monkeypatch) -> None:
    extraction = FakeExtraction(
        {"vendor": "ACME", "total": 10.5, "po": None}, {"vendor": 0.9, "total": 0.8, "po": 0.1, "ghost": 0.7}
    )
    _configure_ai(monkeypatch, extraction=extraction)
    res = upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert res["status"] == "EXTRACTED"
    meta = _meta(storage, res["document_id"])
    assert meta["status"] == "EXTRACTED"
    assert meta["extracted_fields"] == {"vendor": "ACME", "total": 10.5}
    assert meta["extracted_confidence"] == {"vendor": 0.9, "total": 0.8}


def test_save_upload_all_none_fields_stays_classified(storage, monkeypatch) -> None:
    _configure_ai(monkeypatch, extraction=FakeExtraction({"vendor": None}, {"vendor": 0.5}))
    res = upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert res["status"] == "CLASSIFIED"
    assert "extracted_fields" not in _meta(storage, res["document_id"])


@pytest.mark.parametrize(
    "exc", [StructuredExtractionError("x"), UnsupportedDocumentTypeError("y"), RuntimeError("unexpected")]
)
def test_save_upload_survives_field_extraction_errors(storage, monkeypatch, exc) -> None:
    _configure_ai(monkeypatch, extraction_exc=exc)
    res = upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert res["status"] == "CLASSIFIED" and res["category"] == "financial"
    assert storage.exists(res["document_id"])


@pytest.mark.parametrize("exc", [ExtractionError("ocr down"), ClassificationError("llm down")])
def test_save_upload_keeps_document_when_processing_fails(storage, monkeypatch, exc) -> None:
    def boom(*a, **k):
        raise exc

    if isinstance(exc, ExtractionError):
        monkeypatch.setattr(upload, "extract_text", boom)
    else:
        monkeypatch.setattr(upload, "classification_is_configured", lambda: True)
        monkeypatch.setattr(upload, "classify_document", boom)
    res = upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert (res["category"], res["confidence"], res["status"]) == ("unknown", 0.0, "UPLOADED")
    assert storage.exists(res["document_id"])
    assert _meta(storage, res["document_id"])["category"] == "unknown"


# ======================================================================================
# save_upload - storage, persistence, cleanup
# ======================================================================================


def test_storage_store_failure_maps_to_storage_failure_without_cleanup(storage) -> None:
    mock_storage = MagicMock()
    mock_storage.store.side_effect = RuntimeError("disk gone")
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.pdf", make_pdf()), mock_storage, USER)
    assert _fail(exc) == (500, "STORAGE_FAILURE", "The document could not be stored.")
    assert isinstance(exc.value.__cause__, RuntimeError)
    mock_storage.delete.assert_not_called()


def test_storage_store_called_with_staged_file_id_and_extension(storage, monkeypatch) -> None:
    calls = {}
    real_store = storage.store

    def spy(local_path, document_id, extension):
        calls.update(path=local_path, id=document_id, ext=extension, data=Path(local_path).read_bytes())
        return real_store(local_path, document_id, extension)

    monkeypatch.setattr(storage, "store", spy)
    res = upload.save_upload(make_upload("a.PNG", PNG, "image/png"), storage, USER)
    assert calls["id"] == res["document_id"] and calls["ext"] == ".png" and calls["data"] == PNG
    assert Path(calls["path"]).name == "document.png"


def test_metadata_failure_rolls_back_document_and_sidecar(storage, monkeypatch) -> None:
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(upload, "save_metadata", boom)
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER)
    assert _fail(exc) == (500, "STORAGE_FAILURE", "The document could not be stored.")
    assert list(storage.base_dir.glob("doc_*")) == []


def test_oserror_cleanup_calls_delete_and_discard_with_ids(storage, monkeypatch) -> None:
    deleted, discarded = [], []
    monkeypatch.setattr(storage, "delete", lambda doc_id, ext: deleted.append((doc_id, ext)))
    monkeypatch.setattr(upload, "discard_metadata", lambda doc_id, st: discarded.append((doc_id, st)))
    monkeypatch.setattr(upload, "save_metadata", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(UploadError):
        upload.save_upload(make_upload("a.png", PNG), storage, USER)
    assert len(deleted) == 1 and deleted[0][1] == ".png" and deleted[0][0].startswith("doc_")
    assert discarded == [(deleted[0][0], storage)]


def test_cleanup_failure_does_not_mask_original_error(storage, monkeypatch) -> None:
    monkeypatch.setattr(storage, "delete", lambda *a: (_ for _ in ()).throw(RuntimeError("cleanup broke")))
    monkeypatch.setattr(upload, "save_metadata", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.png", PNG), storage, USER)
    assert exc.value.code == "STORAGE_FAILURE"


def test_save_metadata_receives_document_id_metadata_storage_and_db(storage, wf_db, monkeypatch) -> None:
    captured = {}
    monkeypatch.setattr(upload, "save_metadata", lambda doc_id, meta, st, db: captured.update(id=doc_id, meta=meta, st=st, db=db))
    res = upload.save_upload(make_upload("a.png", PNG), storage, USER, db=wf_db)
    assert captured["id"] == res["document_id"] and captured["st"] is storage and captured["db"] is wf_db
    assert captured["meta"]["submitter_id"] == "user-1" and captured["meta"]["file_size"] == len(PNG)


def test_save_upload_persists_document_when_db_given(storage, wf_db) -> None:
    res = upload.save_upload(make_upload("a.png", PNG), storage, USER, db=wf_db)
    doc = wf_db.get(Document, res["document_id"])
    assert doc.filename == "a.png" and doc.file_type == "image/png" and doc.file_size == len(PNG)
    assert doc.organization_id == "org-1" and doc.uploaded_by == "user-1"
    assert doc.status == DocumentStatus.UPLOADED and doc.storage_path == str(storage.resolve(res["document_id"]).resolve())


def test_persistence_failure_fails_the_upload_and_removes_the_file(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "_persist_to_db", lambda *a, **k: False)
    with pytest.raises(UploadError) as exc:
        upload.save_upload(make_upload("a.png", PNG), storage, USER, db=MagicMock())
    assert _fail(exc) == (500, "PERSISTENCE_FAILURE", "The document could not be saved. Please upload it again.")
    assert list(storage.base_dir.glob("doc_*")) == []
    assert not (storage.base_dir / "metadata").exists() or list((storage.base_dir / "metadata").glob("*.json")) == []


def test_persist_receives_extraction_only_when_fields_found(storage, monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(upload, "_persist_to_db", lambda db, **kw: calls.append(kw) or True)
    extraction = FakeExtraction({"vendor": "ACME"}, {"vendor": 0.9})
    _configure_ai(monkeypatch, extraction=extraction)
    upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER, db=MagicMock())
    assert calls[0]["extraction"] is extraction and calls[0]["mime"] == "application/pdf"
    assert calls[0]["filename"] == "a.pdf" and calls[0]["user"] is USER and calls[0]["size"] == calls[0]["response"]["file_size"]
    _configure_ai(monkeypatch, extraction=FakeExtraction({"vendor": None}))
    upload.save_upload(make_upload("a.pdf", make_pdf()), storage, USER, db=MagicMock())
    assert calls[1]["extraction"] is None


def test_db_is_not_touched_when_none(storage, monkeypatch) -> None:
    monkeypatch.setattr(upload, "_persist_to_db", lambda *a, **k: pytest.fail("must not persist without a db"))
    assert upload.save_upload(make_upload("a.png", PNG), storage, USER, db=None)["status"] == "UPLOADED"


# ======================================================================================
# _persist_to_db
# ======================================================================================


def _persist(db, *, response=None, extraction=None, user=None, size=321):
    return upload._persist_to_db(
        db, "doc-x", "f.pdf", "application/pdf", size, "/p/f.pdf", user or USER, response or {"status": "UPLOADED"}, extraction
    )


def test_persist_returns_true_without_db() -> None:
    assert upload._persist_to_db(None, "d", "f", "m", 1, "p", USER, {}) is True


def test_persist_writes_document_and_upload_audit(wf_db) -> None:
    assert _persist(wf_db, response={"status": "UPLOADED"}) is True
    doc = wf_db.get(Document, "doc-x")
    assert (doc.organization_id, doc.uploaded_by, doc.filename) == ("org-1", "user-1", "f.pdf")
    assert (doc.file_type, doc.file_size, doc.storage_path) == ("application/pdf", 321, "/p/f.pdf")
    assert doc.status == DocumentStatus.UPLOADED and doc.classification is None and doc.classification_confidence is None
    events = wf_db.query(AuditEvent).filter_by(document_id="doc-x").all()
    assert len(events) == 1
    e = events[0]
    assert (e.event_type, e.actor_id, e.actor_type, e.actor_role) == ("DOCUMENT_UPLOADED", "user-1", "USER", "SUBMITTER")
    assert (e.from_status, e.to_status, e.organization_id) == (None, "UPLOADED", "org-1")
    assert e.details == {"filename": "f.pdf", "file_type": "application/pdf", "file_size": 321}


def test_persist_uses_actor_role_from_user(wf_db) -> None:
    _persist(wf_db, user={**USER, "role": "ORG_ADMIN"})
    assert wf_db.query(AuditEvent).one().actor_role == "ORG_ADMIN"
    wf_db.query(AuditEvent).delete(); wf_db.query(Document).delete(); wf_db.commit()
    _persist(wf_db, user={"sub": "u", "organization_id": "o"})
    e = wf_db.query(AuditEvent).one()
    assert e.actor_role == "SUBMITTER" and e.actor_id == "u"


@pytest.mark.parametrize(
    "status,expected",
    [("EXTRACTED", DocumentStatus.EXTRACTED), ("CLASSIFIED", DocumentStatus.CLASSIFIED), ("FAILED", DocumentStatus.FAILED),
     ("UPLOADED", DocumentStatus.UPLOADED), ("WHATEVER", DocumentStatus.UPLOADED), (None, DocumentStatus.UPLOADED)],
)
def test_persist_maps_response_status(wf_db, status, expected) -> None:
    _persist(wf_db, response={"status": status})
    assert wf_db.get(Document, "doc-x").status == expected


def test_persist_stores_classification_and_audits_it(wf_db) -> None:
    _persist(wf_db, response={"status": "CLASSIFIED", "category": "financial", "confidence": 0.77})
    doc = wf_db.get(Document, "doc-x")
    assert doc.classification == "financial" and doc.classification_confidence == pytest.approx(0.77)
    events = {e.event_type: e for e in wf_db.query(AuditEvent).filter_by(document_id="doc-x")}
    assert set(events) == {"DOCUMENT_UPLOADED", "DOCUMENT_CLASSIFIED"}
    c = events["DOCUMENT_CLASSIFIED"]
    assert (c.actor_id, c.actor_type, c.actor_role) == ("system", "SYSTEM", "SYSTEM")
    assert (c.from_status, c.to_status) == ("UPLOADED", "CLASSIFIED")
    assert c.details == {"category": "financial", "confidence": 0.77}


@pytest.mark.parametrize(
    "response",
    [{"status": "UPLOADED", "category": "unknown"}, {"status": "FAILED", "category": "financial"}, {"status": "CLASSIFIED"},
     {"status": "CLASSIFIED", "category": ""}],
)
def test_persist_skips_classification_audit_when_not_classified(wf_db, response) -> None:
    _persist(wf_db, response=response)
    assert [e.event_type for e in wf_db.query(AuditEvent)] == ["DOCUMENT_UPLOADED"]


def test_persist_audits_classification_for_extracted_status(wf_db) -> None:
    _persist(wf_db, response={"status": "EXTRACTED", "category": "hr_documents", "confidence": 0.5})
    assert {e.event_type for e in wf_db.query(AuditEvent)} == {"DOCUMENT_UPLOADED", "DOCUMENT_CLASSIFIED"}


def test_persist_writes_extraction_rows_and_audit(wf_db) -> None:
    extraction = FakeExtraction(
        {"vendor": " ACME ", "items": ["a", "b", 3], "blank": "   ", "none": None, "total": 10.5, "zero": 0},
        {"vendor": 0.9, "items": 0.8},
    )
    assert _persist(wf_db, response={"status": "EXTRACTED", "category": "financial", "confidence": 0.9}, extraction=extraction)
    rows = {r.field_name: r for r in wf_db.query(Extraction).filter_by(document_id="doc-x")}
    assert set(rows) == {"vendor", "items", "total", "zero"}  # blank and None are dropped; zero is kept
    assert rows["vendor"].value == "ACME" and rows["vendor"].confidence == pytest.approx(0.9)
    assert rows["items"].value == "a, b, 3" and rows["items"].confidence == pytest.approx(0.8)
    assert rows["total"].value == "10.5" and rows["total"].confidence == 0.0  # missing confidence defaults to 0.0
    assert rows["zero"].value == "0"
    audit = [e for e in wf_db.query(AuditEvent) if e.event_type == "EXTRACTION_COMPLETED"]
    assert len(audit) == 1
    a = audit[0]
    assert (a.actor_id, a.actor_type, a.actor_role) == ("system", "SYSTEM", "SYSTEM")
    assert (a.from_status, a.to_status) == ("CLASSIFIED", "EXTRACTED")
    assert a.details["document_type"] == "financial"
    assert a.details["field_names"] == ["blank", "items", "total", "vendor", "zero"]  # sorted non-None names
    assert a.details["field_count"] == 5


def test_persist_extraction_without_to_flat_dict_writes_no_rows(wf_db) -> None:
    class Bare:
        def get_field_confidences(self):
            return {}

    assert _persist(wf_db, response={"status": "EXTRACTED", "category": "financial"}, extraction=Bare())
    assert wf_db.query(Extraction).count() == 0
    audit = [e for e in wf_db.query(AuditEvent) if e.event_type == "EXTRACTION_COMPLETED"][0]
    assert audit.details["field_count"] == 0 and audit.details["field_names"] == []


def test_persist_without_extraction_writes_no_extraction_rows_or_audit(wf_db) -> None:
    _persist(wf_db, response={"status": "CLASSIFIED", "category": "financial"})
    assert wf_db.query(Extraction).count() == 0
    assert "EXTRACTION_COMPLETED" not in {e.event_type for e in wf_db.query(AuditEvent)}


def test_persist_commits_everything_in_one_transaction(wf_db) -> None:
    _persist(wf_db, response={"status": "EXTRACTED", "category": "financial"}, extraction=FakeExtraction({"a": "1"}, {"a": 0.5}))
    wf_db.rollback()  # nothing should be left uncommitted
    assert wf_db.get(Document, "doc-x") is not None and wf_db.query(Extraction).count() == 1
    assert wf_db.query(AuditEvent).count() == 3


def test_persist_failure_returns_false_and_rolls_back(wf_db, monkeypatch) -> None:
    _persist(wf_db)  # occupy the primary key so the second insert fails at commit
    before = wf_db.query(AuditEvent).count()
    assert _persist(wf_db) is False
    assert wf_db.query(Document).count() == 1
    assert wf_db.query(AuditEvent).count() == before


def test_persist_failure_calls_rollback_once(monkeypatch) -> None:
    db = MagicMock()
    db.commit.side_effect = RuntimeError("commit failed")
    assert upload._persist_to_db(db, "d", "f", "m", 1, "p", USER, {"status": "UPLOADED"}) is False
    db.rollback.assert_called_once_with()
    db.commit.assert_called_once_with()


def test_persist_missing_user_fields_returns_false(wf_db) -> None:
    assert _persist(wf_db, user={"sub": "u"}) is False
    assert wf_db.query(Document).count() == 0
