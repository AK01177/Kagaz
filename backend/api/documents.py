"""
Document API endpoints.

Sprint 2 additions:
- BE-04: PATCH /{id}/classification — correction requires valid reviewer JWT.
- BE-06: GET /{id}/extract — returns stored structured extraction fields.
- BE-07: POST upload accepts PDF, PNG, JPG and JPEG.

Sprint 3 additions:
- DB-03: PostgreSQL document metadata and extraction persistence integration.
"""
from datetime import datetime, timezone
import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from api.auth import (
    require_classifier,
    require_document_reader,
    require_extraction_reader,
    require_extraction_runner,
    require_organization_membership,
    require_reviewer,
    require_submitter,
    require_validator,
)
from api.upload_limit import UploadLimitRoute
from app.db.session import get_db
from services.classification import ClassificationError, DocumentCategory, classify_document
from services.extraction import ExtractionError, extract_text
from services.structured_extraction import (
    StructuredExtractionError,
    UnsupportedDocumentTypeError,
    extract_structured_fields,
)
from services.upload import UploadError, save_upload
from services.document_metadata import load_metadata, save_metadata
from services.policy_visibility import can_read_legacy_validation
from services.rate_limit import limit_processing
from storage.document_storage import DocumentNotFoundError, DocumentStorage
from storage.s3_document_storage import S3DocumentStorage, get_document_storage
from sqlalchemy.orm import Session

from app.crud.validation import get_validation_result
from app.db.session import get_db
from app.schemas.validation import ValidationResultResponse
from services.validation import validate_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/documents", tags=["documents"], route_class=UploadLimitRoute)


class ClassificationCorrectionRequest(BaseModel):
    category: str = Field(..., description="The corrected document category.")
    notes: Optional[str] = Field(None, description="Optional reviewer notes or rationale for correction.")


def _filter_extracted_fields(extraction_result) -> tuple[dict, dict]:
    """Return only present extracted fields and their matching confidence scores."""
    raw_fields = extraction_result.to_flat_dict()
    raw_conf = extraction_result.get_field_confidences()
    extracted_fields = {k: v for k, v in raw_fields.items() if v is not None}
    extracted_confidence = {k: v for k, v in raw_conf.items() if k in extracted_fields}
    return extracted_fields, extracted_confidence


def _reset_status_before_review(doc, has_extraction: bool) -> None:
    """After re-classifying, set EXTRACTED/CLASSIFIED - but never pull a document back out of review."""
    from app.models.document import DocumentStatus

    if doc.status in (
        DocumentStatus.UPLOADED, DocumentStatus.PROCESSING, DocumentStatus.CLASSIFIED,
        DocumentStatus.EXTRACTED, DocumentStatus.VALIDATED, DocumentStatus.REVIEW_REQUIRED,
        DocumentStatus.FAILED,
    ):
        doc.status = DocumentStatus.EXTRACTED if has_extraction else DocumentStatus.CLASSIFIED


# ---------------------------------------------------------------------------
# GET /api/documents — list documents visible in the active workspace
# ---------------------------------------------------------------------------

@router.get("")
async def list_documents(
    user: Annotated[dict, Depends(require_document_reader)],
    db: Annotated[Session | None, Depends(get_db)] = None,
    limit: int = Query(100, ge=1, le=500),
):
    """List the active organization's documents, scoped to the caller's role."""
    if db is None:
        raise HTTPException(status_code=503, detail="Document database is unavailable")

    from app.models.document import Document

    query = _visible_documents_query(db, user)
    documents = query.order_by(Document.upload_timestamp.desc()).limit(limit).all()
    return {
        "documents": [
            {
                "id": document.id,
                "document_id": document.id,
                "filename": document.filename,
                "created_at": document.upload_timestamp.isoformat() if document.upload_timestamp else None,
                "category": document.classification,
                "document_type": document.classification,
                "confidence": document.classification_confidence,
                "status": document.status.value if hasattr(document.status, "value") else str(document.status),
            }
            for document in documents
        ]
    }


@router.get("/count")
async def count_documents(
    user: Annotated[dict, Depends(require_document_reader)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    """How many documents the caller can see in the active workspace, for badges."""
    if db is None:
        raise HTTPException(status_code=503, detail="Document database is unavailable")
    return {"total": _visible_documents_query(db, user).count()}


def _visible_documents_query(db: Session, user: dict):
    """The documents the caller may see, scoped to their organization and role (unordered)."""
    from sqlalchemy import or_

    from app.models.document import Document, DocumentStatus

    org_id = str(user.get("organization_id") or "").strip()
    if not org_id:
        raise HTTPException(status_code=403, detail="An active workspace is required")

    query = db.query(Document).filter(Document.organization_id == org_id)
    role = str(user.get("role") or "").strip().upper()
    actor_id = str(user.get("sub") or "")
    if role == "SUBMITTER":
        query = query.filter(Document.uploaded_by == actor_id)
    elif role == "REVIEWER":
        query = query.filter(or_(
            Document.assigned_reviewer_id == actor_id,
            (Document.assigned_reviewer_id.is_(None)) & (Document.status == DocumentStatus.SUBMITTED),
        ))
    elif role == "APPROVER":
        query = query.filter(or_(
            Document.assigned_approver_id == actor_id,
            (Document.assigned_approver_id.is_(None)) & (Document.status == DocumentStatus.PENDING_APPROVAL),
        ))
    else:
        # A generic read capability does not grant visibility to any document.
        query = query.filter(False)

    return query


# POST /api/documents — upload a document (BE-07 / DB-03)
# ---------------------------------------------------------------------------

@router.post("", status_code=201)
async def upload_document(
    user: Annotated[dict, Depends(require_submitter)],
    file: Annotated[UploadFile | None, File()] = None,
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    try:
        limit_processing(user)
        if file is None:
            raise UploadError(400, "INVALID_FILE", "A file is required.")
        return await run_in_threadpool(save_upload, file, get_document_storage(), user, db=db)
    except UploadError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": str(exc)}},
        )
    finally:
        if file is not None:
            await file.close()


# ---------------------------------------------------------------------------
# GET /api/documents/{document_id} — fetch document metadata (DB-03)
# ---------------------------------------------------------------------------

def _assert_document_org_access(doc_org: Optional[str], user: dict) -> str:
    """Enforce fail-closed tenant isolation between caller and document organization."""
    return require_organization_membership(
        user,
        doc_org,
        forbidden_message="Forbidden: Document belongs to a different organization",
    )


def _read_metadata(document_id: str, storage, db: Optional[Session]) -> Optional[dict]:
    """Load a document's stored metadata (None if it has none); an unreadable copy is a 500."""
    try:
        return load_metadata(document_id, storage, db)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not read metadata")


def _lookup_document_owner(document_id: str, storage: DocumentStorage, db: Optional[Session]) -> Optional[str]:
    try:
        owner = (load_metadata(document_id, storage, db) or {}).get("submitter_id")
        if isinstance(owner, str) and owner.strip():
            return owner.strip()
    except Exception:
        pass
    if db is not None:
        try:
            from app.models.document import Document

            doc = db.query(Document).filter(Document.id == document_id).first()
            if doc is not None and isinstance(doc.uploaded_by, str) and doc.uploaded_by.strip():
                return doc.uploaded_by.strip()
        except Exception:
            pass
    return None


def _assert_submitter_document_owner(
    user: dict,
    owner_id: Optional[str],
) -> None:
    """Ensure SUBMITTER users can only read/validate their own uploaded documents."""
    if str(user.get("role") or "").strip().upper() != "SUBMITTER":
        return
    actor_id = str(user.get("sub") or "").strip()
    if not actor_id or not isinstance(owner_id, str) or owner_id.strip() != actor_id:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "DOCUMENT_ACCESS_FORBIDDEN",
                "message": "Submitters may only access documents they uploaded.",
            },
        )


def _assert_document_visible(user: dict, document_id: str, db: Optional[Session]) -> None:
    """Enforce document visibility, failing closed if assignment cannot be checked."""
    role = str(user.get("role") or "").strip().upper()
    if role == "SUBMITTER":
        return
    if role not in ("REVIEWER", "APPROVER"):
        raise HTTPException(status_code=403, detail={"code": "DOCUMENT_ACCESS_FORBIDDEN", "message": "You cannot access this document."})
    if db is None:
        raise HTTPException(status_code=503, detail={"code": "DATABASE_UNAVAILABLE", "message": "Document access cannot be verified."})
    from app.models.document import Document
    from services.document_access import can_view_document

    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None or not can_view_document(doc, str(user.get("sub") or ""), role):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "DOCUMENT_ACCESS_FORBIDDEN",
                "message": "This document is not assigned to you.",
            },
        )


def _authorize_document_metadata(
    document_id: str,
    metadata: dict,
    storage: DocumentStorage,
    db: Optional[Session],
    user: dict,
) -> str:
    """Authorize against the database, not an orphaned or stale metadata copy."""
    return _authorize_document_record(document_id, db, user)


def _authorize_document_record(document_id: str, db: Optional[Session], user: dict) -> str:
    """Apply the canonical organization and document visibility rules."""
    if db is None:
        raise HTTPException(status_code=503, detail={"code": "DATABASE_UNAVAILABLE", "message": "Document access cannot be verified."})
    from app.models.document import Document
    from services.document_access import can_view_document

    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    verified_org = _assert_document_org_access(doc.organization_id, user)
    if not can_view_document(doc, str(user.get("sub") or ""), str(user.get("role") or "")):
        raise HTTPException(status_code=403, detail={"code": "DOCUMENT_ACCESS_FORBIDDEN", "message": "You cannot access this document."})
    return verified_org


def _visible_metadata(metadata: dict, db: Optional[Session], user: dict) -> dict:
    """Do not expose saved legacy validation from an inaccessible policy."""
    result = dict(metadata)
    validation = result.get("validation")
    if validation and not can_read_legacy_validation(db, validation, str(user.get("organization_id") or ""), str(user.get("role") or "")):
        result.pop("validation", None)
    return result


def _assert_processing_allowed(document_id: str, db: Optional[Session], organization_id: str) -> None:
    """Reject reprocessing a finalized document using its authoritative database status."""
    if db is None:
        raise HTTPException(status_code=503, detail={"code": "DATABASE_UNAVAILABLE", "message": "Document status cannot be verified."})
    from app.models.document import Document, DocumentStatus
    doc = db.query(Document).filter(Document.id == document_id, Document.organization_id == organization_id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if doc.status in (DocumentStatus.APPROVED, DocumentStatus.REJECTED):
        raise HTTPException(status_code=409, detail={"code": "DOCUMENT_FINALIZED", "message": "A finalized document cannot be reprocessed."})


def _lookup_document_org(document_id: str, storage: DocumentStorage, db: Optional[Session]) -> Optional[str]:
    try:
        meta_org = (load_metadata(document_id, storage, db) or {}).get("organization_id")
        if isinstance(meta_org, str) and meta_org.strip():
            return meta_org.strip()
    except Exception:
        return None
    if db is not None:
        try:
            from app.models.document import Document

            doc = db.query(Document).filter(Document.id == document_id).first()
            if doc is not None and isinstance(doc.organization_id, str) and doc.organization_id.strip():
                return doc.organization_id.strip()
        except Exception:
            return None
    return None


@router.get("/{document_id}/file")
async def get_document_file(
    document_id: str,
    user: Annotated[dict, Depends(require_document_reader)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    _authorize_document_record(document_id, db, user)

    storage = get_document_storage()
    s3_file = None
    try:
        if isinstance(storage, S3DocumentStorage):
            s3_file = storage.open_stream(document_id)
            if s3_file is None:
                raise DocumentNotFoundError(document_id)
        else:
            file_path = storage.resolve(document_id)
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document file not found")

    media_types = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }
    if s3_file is not None:
        ext, body = s3_file
        name = f"{document_id}{ext}"
        return StreamingResponse(
            body.iter_chunks(64 * 1024),
            media_type=media_types.get(ext.lower(), "application/octet-stream"),
            headers={"Content-Disposition": f'inline; filename="{name}"'},
        )
    return FileResponse(
        path=str(file_path),
        media_type=media_types.get(file_path.suffix.lower(), "application/octet-stream"),
        filename=file_path.name,
        headers={"Content-Disposition": f'inline; filename="{file_path.name}"'},
    )


@router.get("/{document_id}")
async def get_document(
    document_id: str,
    user: Annotated[dict, Depends(require_document_reader)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    storage = get_document_storage()

    # Return persisted metadata if available (matches QA-03 specification)
    metadata = _read_metadata(document_id, storage, db)
    if metadata is not None:
        _authorize_document_metadata(document_id, metadata, storage, db, user)
        return _visible_metadata(metadata, db, user)

    # DB fallback if metadata JSON file is absent
    if db is not None:
        try:
            from app.models.document import Document
            doc = db.query(Document).filter(Document.id == document_id).first()
            if doc is not None:
                _assert_document_org_access(doc.organization_id, user)
                _assert_submitter_document_owner(user, doc.uploaded_by)
                _assert_document_visible(user, document_id, db)
                data = {
                    "document_id": doc.id,
                    "filename": doc.filename,
                    "file_type": doc.file_type,
                    "file_size": doc.file_size,
                    "storage_path": doc.storage_path,
                    "status": doc.status.value if hasattr(doc.status, "value") else str(doc.status),
                    "uploaded_at": doc.upload_timestamp.isoformat().replace("+00:00", "Z") if doc.upload_timestamp else None,
                    "category": doc.classification,
                    "confidence": doc.classification_confidence,
                    "organization_id": doc.organization_id,
                    "submitter_id": doc.uploaded_by,
                }
                from app.crud.extraction import get_extractions_by_document
                extractions = get_extractions_by_document(
                    db,
                    document_id,
                    organization_id=user["organization_id"],
                )
                if extractions:
                    data["extracted_fields"] = {e.field_name: e.value for e in extractions}
                    data["extracted_confidence"] = {e.field_name: e.confidence for e in extractions}
                    data["status"] = "EXTRACTED"
                return data
        except HTTPException:
            raise
        except Exception as e:
            logger.debug("DB document lookup fallback for %s: %s", document_id, e)

    raise HTTPException(status_code=404, detail="Document not found")


# ---------------------------------------------------------------------------
# PATCH /api/documents/{document_id}/classification — BE-04 / DB-03
# ---------------------------------------------------------------------------

@router.patch("/{document_id}/classification")
async def correct_classification(
    document_id: str,
    payload: ClassificationCorrectionRequest,
    user: Annotated[dict, Depends(require_reviewer)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    """Correct a document's classification."""
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db)
    if metadata is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _authorize_document_metadata(document_id, metadata, storage, db, user)

    _assert_processing_allowed(document_id, db, user["organization_id"])
    limit_processing(user)

    valid_categories = [c.value for c in DocumentCategory]
    normalized_category = payload.category.strip().lower()
    if normalized_category not in valid_categories:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid category '{payload.category}'. Valid categories are: {', '.join(valid_categories)}",
        )

    previous_category = metadata.get("category")
    previous_confidence = metadata.get("confidence")

    history = metadata.get("classification_history", [])
    history.append({
        "previous_category": previous_category,
        "previous_confidence": previous_confidence,
        "updated_category": normalized_category,
        "corrected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "notes": payload.notes,
        "corrected_by": user.get("sub", "reviewer"),
    })

    metadata["category"] = normalized_category
    metadata["confidence"] = 1.0
    metadata["status"] = "CLASSIFIED"
    metadata["is_manually_corrected"] = True
    metadata["last_corrected_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    metadata["classification_history"] = history

    extraction = None
    try:
        text = extract_text(document_id, storage)
        extraction = extract_structured_fields(text, normalized_category)
        extracted_fields, extracted_confidence = _filter_extracted_fields(extraction)
        metadata["extracted_fields"] = extracted_fields
        metadata["extracted_confidence"] = extracted_confidence
        metadata["status"] = "EXTRACTED"
    except Exception:
        metadata.pop("extracted_fields", None)
        metadata.pop("extracted_confidence", None)
        metadata["status"] = "CLASSIFIED"

    # DB-03: Persist classification and extraction update to DB
    if db is not None:
        try:
            from app.models.document import Document, DocumentStatus
            from services.audit import record_audit_event

            doc = (
                db.query(Document)
                .filter(
                    Document.id == document_id,
                    Document.organization_id == user["organization_id"],
                )
                .first()
            )
            if doc is not None:
                prev_status = doc.status.value
                doc.classification = normalized_category
                doc.classification_confidence = 1.0
                _reset_status_before_review(doc, extraction is not None)
                metadata["status"] = doc.status.value  # a document in review stays in review
                record_audit_event(
                    db,
                    document_id=doc.id,
                    organization_id=doc.organization_id,
                    event_type="CLASSIFICATION_CORRECTED",
                    actor_id=str(user.get("sub", "reviewer")),
                    actor_type="USER",
                    actor_role=str(user.get("role", "REVIEWER")),
                    from_status=prev_status,
                    to_status=DocumentStatus.CLASSIFIED.value,
                    reason=payload.notes,
                    details={
                        "previous_category": previous_category,
                        "updated_category": normalized_category,
                        "previous_confidence": previous_confidence,
                    },
                    commit=False,
                )
                if extraction is not None:
                    from services.audit import record_extraction_audit

                    raw_ext = extraction.to_flat_dict() if hasattr(extraction, "to_flat_dict") else {}
                    ext_names = [k for k, v in raw_ext.items() if v is not None]
                    record_extraction_audit(
                        db,
                        document_id=doc.id,
                        organization_id=doc.organization_id,
                        document_type=normalized_category,
                        field_names=ext_names,
                        from_status=DocumentStatus.CLASSIFIED.value,
                        to_status=DocumentStatus.EXTRACTED.value,
                        commit=False,
                    )
                db.commit()
                if extraction is not None:
                    from services.extraction_persistence import persist_extraction_result
                    persist_extraction_result(
                        db,
                        document_id,
                        extraction,
                        organization_id=user["organization_id"],
                    )
        except Exception as e:
            logger.debug("DB classification update fallback for %s: %s", document_id, e)

    try:
        save_metadata(document_id, metadata, storage, db)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not update document metadata")

    return _visible_metadata(metadata, db, user)


# ---------------------------------------------------------------------------
# GET /api/documents/{document_id}/extract — BE-06 / DB-03
# ---------------------------------------------------------------------------

@router.get("/{document_id}/extract")
async def get_extraction_results(
    document_id: str,
    user: Annotated[dict, Depends(require_extraction_reader)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    """Return stored structured extraction fields for a document."""
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db) or {}

    # Enforce tenant isolation before querying DB extraction tables
    doc_org = _lookup_document_org(document_id, storage, db)
    if not metadata and doc_org is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _authorize_document_record(document_id, db, user)

    fields: dict = metadata.get("extracted_fields", {})
    confidence: dict = metadata.get("extracted_confidence", {})
    doc_type = metadata.get("category")

    # DB-03: Check database for stored extractions if not found in JSON
    if db is not None:
        try:
            from app.crud.extraction import get_document_extractions_summary
            summary = get_document_extractions_summary(
                db,
                document_id,
                organization_id=user["organization_id"],
            )
            if summary is not None:
                doc_type = summary.document_type or doc_type
                if summary.fields:
                    fields = summary.fields
                    confidence = summary.confidence
        except Exception as e:
            logger.debug("DB extraction lookup fallback for %s: %s", document_id, e)

    if not metadata and not doc_type:
        raise HTTPException(status_code=404, detail="Document not found")

    extraction_status = "EXTRACTED" if fields else metadata.get("status", "UPLOADED")

    return {
        "document_id": document_id,
        "document_type": doc_type,
        "fields": fields,
        "confidence": confidence,
        "status": extraction_status,
    }


# ---------------------------------------------------------------------------
# POST /api/documents/{document_id}/extract — re-run structured extraction (DB-03)
# ---------------------------------------------------------------------------

@router.post("/{document_id}/extract")
async def run_extraction(
    document_id: str,
    user: Annotated[dict, Depends(require_extraction_runner)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    """Re-run structured field extraction for an already-classified document."""
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db)
    if metadata is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _authorize_document_metadata(document_id, metadata, storage, db, user)

    _assert_processing_allowed(document_id, db, user["organization_id"])
    limit_processing(user)

    try:
        text = await run_in_threadpool(extract_text, document_id, storage)
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=f"Text extraction failed: {exc}")

    document_category = metadata.get("category")
    if not document_category or document_category == "unknown":
        try:
            classification = await run_in_threadpool(classify_document, text)
            document_category = classification.category.value
            metadata["category"] = document_category
            metadata["confidence"] = classification.confidence
            metadata["status"] = "CLASSIFIED"
        except Exception:
            raise HTTPException(
                status_code=422,
                detail="Document must be classified before extraction can run.",
            )

    try:
        extraction_result = await run_in_threadpool(
            extract_structured_fields, text, document_category
        )
        extracted_fields, extracted_confidence = _filter_extracted_fields(extraction_result)
    except Exception as exc:
        if db is not None:
            try:
                from app.models.document import Document
                from services.audit import record_audit_event

                doc = (
                    db.query(Document)
                    .filter(
                        Document.id == document_id,
                        Document.organization_id == user["organization_id"],
                    )
                    .first()
                )
                if doc is not None:
                    record_audit_event(
                        db,
                        document_id=doc.id,
                        organization_id=doc.organization_id,
                        event_type="EXTRACTION_FAILED",
                        actor_id=str(user.get("sub", "reviewer")),
                        actor_type="USER",
                        actor_role=str(user.get("role", "REVIEWER")),
                        from_status=doc.status.value,
                        to_status=doc.status.value,
                        details={
                            "document_type": document_category,
                            "error_type": type(exc).__name__,
                        },
                        commit=True,
                    )
            except Exception as audit_err:
                logger.debug("Non-fatal audit failure record skipped for %s: %s", document_id, audit_err)
        raise HTTPException(status_code=422, detail=f"Structured extraction failed: {exc}")

    current_status = "EXTRACTED"

    # DB-03: Persist extraction to DB
    if db is not None:
        try:
            from app.models.document import Document, DocumentStatus
            from services.audit import record_audit_event
            from services.extraction_persistence import persist_extraction_result

            persist_extraction_result(
                db,
                document_id,
                extraction_result,
                organization_id=user["organization_id"],
            )
            doc = (
                db.query(Document)
                .filter(
                    Document.id == document_id,
                    Document.organization_id == user["organization_id"],
                )
                .first()
            )
            if doc is not None:
                from services.audit import record_extraction_audit

                prev_status = doc.status.value
                _reset_status_before_review(doc, True)
                current_status = doc.status.value
                record_extraction_audit(
                    db,
                    document_id=doc.id,
                    organization_id=doc.organization_id,
                    document_type=document_category,
                    field_names=list(extracted_fields.keys()),
                    actor_id=str(user.get("sub", "reviewer")),
                    actor_type="USER",
                    actor_role=str(user.get("role", "REVIEWER")),
                    from_status=prev_status,
                    to_status=DocumentStatus.EXTRACTED.value,
                    ocr_text_length=len(text),
                    commit=True,
                )
        except Exception as e:
            logger.debug("DB extraction persist fallback for %s: %s", document_id, e)

    metadata["extracted_fields"] = extracted_fields
    metadata["extracted_confidence"] = extracted_confidence
    metadata["status"] = current_status
    metadata["ocr_text_length"] = len(text)

    try:
        save_metadata(document_id, metadata, storage, db)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not update metadata")

    return {
        "document_id": document_id,
        "document_type": document_category,
        "fields": extracted_fields,
        "confidence": extracted_confidence,
        "status": current_status,
        "ocr_text_length": len(text),
    }


# ---------------------------------------------------------------------------
# POST /api/documents/{document_id}/classify — re-run classification (DB-03)
# ---------------------------------------------------------------------------

@router.post("/{document_id}/classify")
async def reclassify_document(
    document_id: str,
    user: Annotated[dict, Depends(require_classifier)],
    db: Annotated[Session | None, Depends(get_db)] = None,
):
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db)
    if metadata is None:
        raise HTTPException(status_code=404, detail="Document not found")

    _authorize_document_metadata(document_id, metadata, storage, db, user)

    _assert_processing_allowed(document_id, db, user["organization_id"])
    limit_processing(user)

    try:
        text = extract_text(document_id, storage)
        result = classify_document(text)
        metadata["category"] = result.category.value
        metadata["confidence"] = result.confidence
        metadata["status"] = "CLASSIFIED"
        metadata["is_manually_corrected"] = False

        extraction = None
        try:
            extraction = extract_structured_fields(text, result.category.value)
            extracted_fields, extracted_confidence = _filter_extracted_fields(extraction)
            metadata["extracted_fields"] = extracted_fields
            metadata["extracted_confidence"] = extracted_confidence
            metadata["status"] = "EXTRACTED"
        except Exception:
            metadata.pop("extracted_fields", None)
            metadata.pop("extracted_confidence", None)
            metadata["status"] = "CLASSIFIED"

        if db is not None:
            try:
                from app.models.document import Document, DocumentStatus
                from services.audit import record_audit_event

                doc = (
                    db.query(Document)
                    .filter(
                        Document.id == document_id,
                        Document.organization_id == user["organization_id"],
                    )
                    .first()
                )
                if doc is not None:
                    prev_status = doc.status.value
                    doc.classification = result.category.value
                    doc.classification_confidence = result.confidence
                    _reset_status_before_review(doc, extraction is not None)
                    metadata["status"] = doc.status.value
                    record_audit_event(
                        db,
                        document_id=doc.id,
                        organization_id=doc.organization_id,
                        event_type="DOCUMENT_CLASSIFIED",
                        actor_id="system",
                        actor_type="SYSTEM",
                        actor_role="SYSTEM",
                        from_status=prev_status,
                        to_status=DocumentStatus.CLASSIFIED.value,
                        details={
                            "category": result.category.value,
                            "confidence": result.confidence,
                            "trigger": "reclassify",
                        },
                        commit=False,
                    )
                    if extraction is not None:
                        from services.audit import record_extraction_audit

                        raw_ext = extraction.to_flat_dict() if hasattr(extraction, "to_flat_dict") else {}
                        ext_names = [k for k, v in raw_ext.items() if v is not None]
                        record_extraction_audit(
                            db,
                            document_id=doc.id,
                            organization_id=doc.organization_id,
                            document_type=result.category.value,
                            field_names=ext_names,
                            from_status=DocumentStatus.CLASSIFIED.value,
                            to_status=DocumentStatus.EXTRACTED.value,
                            commit=False,
                        )
                    db.commit()
                    if extraction is not None:
                        from services.extraction_persistence import persist_extraction_result
                        persist_extraction_result(
                            db,
                            document_id,
                            extraction,
                            organization_id=user["organization_id"],
                        )
            except Exception as e:
                logger.debug("DB reclassify fallback for %s: %s", document_id, e)

    except (ExtractionError, ClassificationError) as exc:
        raise HTTPException(status_code=422, detail=f"Classification failed: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Classification failed: {exc}")

    try:
        save_metadata(document_id, metadata, storage, db)
    except Exception:
        raise HTTPException(status_code=500, detail="Could not update metadata")

    return _visible_metadata(metadata, db, user)
# ---------------------------------------------------------------------------
# POST /api/documents/{document_id}/validate — BE-09: validate document against policy
# ---------------------------------------------------------------------------

@router.post("/{document_id}/validate", response_model=ValidationResultResponse)
async def validate_document_endpoint(
    document_id: str,
    user: Annotated[dict, Depends(require_validator)],
    db: Annotated[Optional[Session], Depends(get_db)] = None,
):
    """BE-09: Validate extracted fields against domain policies and record audit results."""
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db)
    if metadata is None:
        raise HTTPException(status_code=404, detail="Document not found")

    user_org = _authorize_document_metadata(document_id, metadata, storage, db, user)
    limit_processing(user)

    category = metadata.get("category", "financial")
    fields = metadata.get("extracted_fields") or {}
    confidences = metadata.get("extracted_confidence") or {}

    result = validate_document(
        document_id=document_id,
        organization_id=user_org,
        domain=category,
        extracted_fields=fields,
        extracted_confidence=confidences,
        db=db,
        user_id=user.get("sub"),
        storage=storage,
        role=str(user.get("role") or ""),
    )
    return result


# ---------------------------------------------------------------------------
# GET /api/documents/{document_id}/validate — BE-09: retrieve validation outcome
# ---------------------------------------------------------------------------

@router.get("/{document_id}/validate", response_model=ValidationResultResponse)
async def get_document_validation_endpoint(
    document_id: str,
    user: Annotated[dict, Depends(require_document_reader)],
    db: Annotated[Optional[Session], Depends(get_db)] = None,
):
    """BE-09: Fetch persisted validation result for document with organization isolation."""
    user_org = user["organization_id"]

    if db is not None:
        try:
            raw_record = get_validation_result(db, document_id=document_id)
            if raw_record is not None:
                _assert_document_org_access(raw_record.organization_id, user)
                _authorize_document_record(document_id, db, user)
                if not can_read_legacy_validation(db, raw_record, user_org, str(user.get("role") or "")):
                    raise HTTPException(status_code=403, detail={"code": "POLICY_ACCESS_FORBIDDEN", "message": "Validation result is not available to you."})
                return raw_record
        except HTTPException:
            raise
        except Exception:
            pass

    # Fallback to local metadata storage
    storage = get_document_storage()
    metadata = _read_metadata(document_id, storage, db)
    if metadata is None:
        doc_org = _lookup_document_org(document_id, storage, db)
        if doc_org is not None:
            _assert_document_org_access(doc_org, user)
        raise HTTPException(status_code=404, detail="Validation result not found")

    _authorize_document_metadata(document_id, metadata, storage, db, user)

    if "validation" not in metadata:
        raise HTTPException(status_code=404, detail="Document has not been validated yet")

    if not can_read_legacy_validation(db, metadata["validation"], user_org, str(user.get("role") or "")):
        raise HTTPException(status_code=403, detail={"code": "POLICY_ACCESS_FORBIDDEN", "message": "Validation result is not available to you."})
    return metadata["validation"]
