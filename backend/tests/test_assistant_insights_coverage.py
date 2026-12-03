"""Document insight fallbacks and model output validation."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.document import Document, DocumentStatus
from services import assistant
from services.llm import LLMServiceError


@pytest.fixture
def document_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        doc = Document(
            id="doc-insights", organization_id="org-a", uploaded_by="owner-a",
            filename="invoice.pdf", file_type="application/pdf", file_size=10,
            storage_path="invoice.pdf", classification="financial", status=DocumentStatus.CLASSIFIED,
            metadata_json={"ocr_text": "Invoice total: $100"},
        )
        db.add(doc)
        db.commit()
        yield db, doc
    engine.dispose()


def _actor(**changes):
    return {"sub": "owner-a", "organization_id": "org-a", "role": "SUBMITTER", "active": True, **changes}


def test_insights_accepts_usable_model_output(document_db, monkeypatch):
    db, doc = document_db
    monkeypatch.setattr(assistant, "_fetch_applicable_policies", lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(assistant, "chat_json", lambda *_: {
        "overview": "  Invoice summary  ", "key_points": ["  Total: $100  ", "", 3],
        "policy_status_note": "  No relevant policy  ", "suggested_questions": ["  What is due?  ", ""],
    })

    result = assistant.get_document_insights(db, doc.id, _actor())

    assert result.generated_by == "ai"
    assert result.overview == "Invoice summary"
    assert result.key_points == ["Total: $100"]
    assert result.policy_status_note == "No relevant policy"
    assert result.suggested_questions == ["What is due?"]


@pytest.mark.parametrize("reply", [{}, {"overview": "  "}, {"overview": 7}])
def test_insights_falls_back_when_model_overview_is_unusable(document_db, monkeypatch, reply):
    db, doc = document_db
    monkeypatch.setattr(assistant, "_fetch_applicable_policies", lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(assistant, "chat_json", lambda *_: reply)

    result = assistant.get_document_insights(db, doc.id, _actor())

    assert result.generated_by == "structured_fallback"
    assert "Invoice total: $100" in result.overview
    assert result.key_points


def test_insights_falls_back_when_model_is_unavailable(document_db, monkeypatch):
    db, doc = document_db
    monkeypatch.setattr(assistant, "_fetch_applicable_policies", lambda *args, **kwargs: ([], []))
    def unavailable(*args):
        raise LLMServiceError("Model unavailable")
    monkeypatch.setattr(assistant, "chat_json", unavailable)
    assert assistant.get_document_insights(db, doc.id, _actor()).generated_by == "structured_fallback"


@pytest.mark.parametrize("changes, status", [
    ({"organization_id": "other-org"}, 404),
    ({"active": False}, 403),
    ({"sub": "other-user"}, 403),
])
def test_insights_rejects_inaccessible_documents_before_calling_model(document_db, monkeypatch, changes, status):
    db, doc = document_db
    monkeypatch.setattr(assistant, "chat_json", lambda *_: pytest.fail("Model must not be called"))
    with pytest.raises(HTTPException) as error:
        assistant.get_document_insights(db, doc.id, _actor(**changes))
    assert error.value.status_code == status


def test_fallback_flags_low_confidence_fields_and_policy_findings():
    doc = SimpleNamespace(id="d1", filename="invoice.pdf", classification="financial", status=DocumentStatus.EXTRACTED)
    extraction = SimpleNamespace(field_name="total_amount", value="100", confidence=0.5)
    policy = SimpleNamespace(name="Expense Policy")
    # Use the response schema's policy type for pydantic validation.
    brief = assistant.ApplicablePolicyBrief(id="p1", name=policy.name, version="v1", domain="financial")
    result = assistant._build_deterministic_insights(
        document=doc, extractions=[extraction], applicable_policies=[brief],
        validation_run=SimpleNamespace(status="FAIL", summary="One check failed"),
        validation_findings=[{"status": "FAIL", "requirement": "Approval required"}],
    )
    assert "lower confidence" in " ".join(result.key_points)
    assert "One check failed" in result.policy_status_note
    assert any("Approval required" in question for question in result.suggested_questions)
