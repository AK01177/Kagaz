"""QA-13: Full end-to-end acceptance test.

Real upload -> extraction -> submit -> assign -> policy validation
-> review -> approval, with persisted policy findings and audit history.

External AI calls and pgvector-specific ranking are deterministic.
The actual API routes, policy scope, validation service, and workflow remain active.
"""
from __future__ import annotations

import io
import json
import math

import pytest

from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.policy import (
    EMBEDDING_DIMENSION,
    Policy,
    PolicyClassification,
    PolicyChunk,
    PolicyVersion,
    PolicyVersionStatus,
)
from app.models.policy_validation import PolicyValidationFinding, PolicyValidationRun
from app.models.workflow import AuditEvent, DocumentTransition
from app.schemas.extraction import ExtractedField, InvoiceExtraction
from services.classification import ClassificationResult, DocumentCategory
from services import policy_retrieval, policy_validation
from services.embeddings import EMBEDDING_MODEL
from tests.integration.qa12_fixtures import (
    WorkflowWorld,
    make_pdf_bytes,
    qa12_client,
    qa12_db,
    qa12_env,
    qa12_fake_supabase,
    qa12_session_factory,
    qa12_world,
)


def _unit_vec() -> list[float]:
    return [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)


def _seed_policy(db, org_id: str, owner_id: str) -> None:
    """Seed the active $500 Acme policy and a separate Beta policy."""
    source_a = Document(
        id="qa13-policy-source-a",
        organization_id=org_id,
        uploaded_by=owner_id,
        filename="qa13_expense_policy.pdf",
        file_type="application/pdf",
        file_size=640,
        storage_path="policies/qa13_expense_policy.pdf",
        status=DocumentStatus.CLASSIFIED,
    )
    db.add(source_a)
    db.flush()

    policy_a = Policy(
        id="qa13-policy-a",
        organization_id=org_id,
        name="QA-13 Acme Invoice Policy",
        domain="financial",
        document_type="financial",
        classification=PolicyClassification.INTERNAL,
        current_version="v1",
        is_active=True,
    )
    db.add(policy_a)
    db.flush()

    version_a = PolicyVersion(
        id="qa13-policy-version-a",
        policy_id=policy_a.id,
        source_document_id=source_a.id,
        version="v1",
        status=PolicyVersionStatus.ACTIVE,
        embedding_model=EMBEDDING_MODEL,
    )
    db.add(version_a)
    db.flush()

    db.add_all([
        PolicyChunk(
            id="qa13-chunk-limit",
            policy_version_id=version_a.id,
            chunk_index=0,
            page_number=3,
            section="2.3 Approval Threshold",
            content="Any invoice with a total above $500 requires prior written approval.",
            embedding=_unit_vec(),
        ),
        PolicyChunk(
            id="qa13-chunk-vendor",
            policy_version_id=version_a.id,
            chunk_index=1,
            page_number=4,
            section="3.1 Vendor Identification",
            content="Every invoice must state a valid supplier_name and invoice_number.",
            embedding=_unit_vec(),
        ),
    ])
    db.commit()


def _stub_upload_ai(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace external AI providers, but retain the real upload pipeline."""
    fake_extraction = InvoiceExtraction(
        invoice_number=ExtractedField.present("INV-2026-740", confidence=0.96),
        supplier_name=ExtractedField.present("Acme Supplies", confidence=0.94),
        total_amount=ExtractedField.present(740.0, confidence=0.97),
    )

    monkeypatch.setattr(
        "services.upload.classify_document",
        lambda _text: ClassificationResult(
            category=DocumentCategory.FINANCIAL,
            confidence=0.95,
        ),
    )
    monkeypatch.setattr(
        "services.upload.extract_structured_fields",
        lambda _text, _cat: fake_extraction,
    )


def _judge_over_limit(_prompt: dict) -> dict:
    """Deterministic evaluator for the $740 invoice against the $500 policy."""
    return {
        "summary": "Invoice exceeds the $500 approval threshold.",
        "irrelevant_chunk_ids": ["qa13-chunk-vendor"],
        "findings": [
            {
                "status": "FAIL",
                "requirement": "Approval threshold ($500)",
                "explanation": "Invoice total of 740.00 exceeds $500 without prior written approval.",
                "field_name": "total_amount",
                "document_value": "740.00",
                "confidence": 0.95,
                "source_chunk_ids": ["qa13-chunk-limit"],
                "source_quotes": [
                    {
                        "source_chunk_id": "qa13-chunk-limit",
                        "quote": "total above $500 requires prior written approval",
                    }
                ],
            }
        ],
    }


def _install_policy_test_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep real policy scope/retrieval logic; replace external boundaries."""
    monkeypatch.setattr(
        policy_validation,
        "create_query_embeddings",
        lambda queries: [_unit_vec() for _ in queries],
    )

    def sqlite_closest_chunks(db, scope, embedding, limit):
        rows = policy_retrieval._chunk_query(
            db, scope, Policy, PolicyVersion, PolicyChunk, Document
        ).all()

        scored = []
        for policy, version, chunk, source_doc in rows:
            vector = list(chunk.embedding) if chunk.embedding is not None else _unit_vec()
            dot = sum(a * b for a, b in zip(vector, embedding))
            norm_a = math.sqrt(sum(a * a for a in vector)) or 1.0
            norm_b = math.sqrt(sum(b * b for b in embedding)) or 1.0
            scored.append((policy, version, chunk, dot / (norm_a * norm_b), source_doc))

        scored.sort(key=lambda item: (item[3], -item[2].chunk_index), reverse=True)
        return scored[:limit]

    monkeypatch.setattr(
        policy_retrieval,
        "_closest_chunks",
        sqlite_closest_chunks,
    )
    monkeypatch.setattr(
        policy_validation,
        "chat_json",
        lambda _system, user_message: _judge_over_limit(json.loads(user_message)),
    )


def test_qa13_full_upload_policy_validation_and_approval_acceptance(
    qa12_client,
    qa12_db,
    qa12_world: WorkflowWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify one uploaded document survives the complete integrated pipeline."""
    _stub_upload_ai(monkeypatch)
    _install_policy_test_boundaries(monkeypatch)

    world = qa12_world
    submitter_headers = world.headers(world.submitter_1)
    reviewer_headers = world.headers(world.reviewer_1)
    approver_headers = world.headers(world.approver_1)
    auditor_headers = world.headers(world.auditor)

    # 1. Seed policy data into the same database used by the upload/workflow APIs.
    _seed_policy(qa12_db, world.org_alpha.id, world.reviewer_1.id)

    # 2. Upload a real PDF through the actual intake API.
    upload_response = qa12_client.post(
        "/api/documents",
        files={
            "file": (
                "qa13_invoice.pdf",
                io.BytesIO(make_pdf_bytes("Invoice INV-2026-740 Acme Supplies Total $740")),
                "application/pdf",
            )
        },
        headers=submitter_headers,
    )
    assert upload_response.status_code == 201, upload_response.text

    doc_id = upload_response.json()["document_id"]
    assert upload_response.json()["status"] == "EXTRACTED"

    # Confirm that classification and structured extraction were persisted.
    extractions = (
        qa12_db.query(Extraction)
        .filter(Extraction.document_id == doc_id)
        .all()
    )
    extracted_fields = {item.field_name: item.value for item in extractions}
    assert extracted_fields["invoice_number"] == "INV-2026-740"
    assert extracted_fields["supplier_name"] == "Acme Supplies"
    assert float(extracted_fields["total_amount"]) == 740.0

    # 3. Submit the uploaded document into the workflow.
    submit_response = qa12_client.post(
        f"/api/documents/{doc_id}/submit",
        json={"comment": "Submitted for QA-13 acceptance testing"},
        headers=submitter_headers,
    )
    assert submit_response.status_code == 200, submit_response.text
    assert submit_response.json()["status"] == "SUBMITTED"

    # 4. Assign the document to the reviewer.
    assign_response = qa12_client.post(
        f"/api/documents/{doc_id}/assign",
        json={
            "reviewer_id": world.reviewer_1.id,
            "comment": "Assigned for policy and document review",
        },
        headers=reviewer_headers,
    )
    assert assign_response.status_code == 200, assign_response.text
    assert assign_response.json()["status"] == "IN_REVIEW"

    # 5. Validate the SAME uploaded document against the active policy.
    validation_response = qa12_client.post(
        f"/api/documents/{doc_id}/validate-policy",
        headers=reviewer_headers,
    )
    assert validation_response.status_code == 200, validation_response.text

    validation_body = validation_response.json()
    assert validation_body["status"] == "FAIL"
    assert len(validation_body["findings"]) == 1

    finding = validation_body["findings"][0]
    assert finding["status"] == "FAIL"
    assert finding["field_name"] == "total_amount"
    assert finding["document_value"] == "740.00"

    # Verify that the finding cites the active seeded policy and correct source.
    assert validation_body["policy_versions"][0]["policy_version_id"] == "qa13-policy-version-a"
    source = finding["sources"][0]
    assert source["chunk_id"] == "qa13-chunk-limit"
    assert source["section"] == "2.3 Approval Threshold"

    # 6. Verify tenant isolation: another organization's reviewer cannot validate it.
    beta_headers = world.headers(world.beta_reviewer)
    beta_response = qa12_client.post(
        f"/api/documents/{doc_id}/validate-policy",
        headers=beta_headers,
    )
    assert beta_response.status_code == 404

    # 7. Reviewer records the review and explicitly forwards for human approval.
    comment_response = qa12_client.post(
        f"/api/documents/{doc_id}/comments",
        json={
            "comment": "Policy validation flagged the $740 invoice above the $500 threshold. Escalated for explicit human approval."
        },
        headers=reviewer_headers,
    )
    assert comment_response.status_code == 201, comment_response.text

    approval_request = qa12_client.post(
        f"/api/documents/{doc_id}/submit-for-approval",
        json={
            "approver_id": world.approver_1.id,
            "comment": "Escalated with policy validation finding for human decision",
        },
        headers=reviewer_headers,
    )
    assert approval_request.status_code == 200, approval_request.text
    assert approval_request.json()["status"] == "PENDING_APPROVAL"

    # 8. Human approver explicitly approves the document.
    approve_response = qa12_client.post(
        f"/api/documents/{doc_id}/approve",
        json={"reason": "Approved after explicit review of the policy exception"},
        headers=approver_headers,
    )
    assert approve_response.status_code == 200, approve_response.text
    assert approve_response.json()["status"] == "APPROVED"

    # 9. Verify workflow and audit history through their real API endpoints.
    workflow_response = qa12_client.get(
        f"/api/documents/{doc_id}/workflow",
        headers=submitter_headers,
    )
    assert workflow_response.status_code == 200
    assert workflow_response.json()["status"] == "APPROVED"
    assert [item["action"] for item in workflow_response.json()["history"]] == [
        "SUBMIT",
        "ASSIGN_REVIEWER",
        "SUBMIT_FOR_APPROVAL",
        "APPROVE",
    ]

    auditor_response = qa12_client.get(
        f"/api/audit/{doc_id}",
        headers=auditor_headers,
    )
    assert auditor_response.status_code == 403
    audit_response = qa12_client.get(
        f"/api/audit/{doc_id}",
        headers=submitter_headers,
    )
    assert audit_response.status_code == 200
    audit_types = [item["event_type"] for item in audit_response.json()["events"]]
    assert audit_types == [
        "DOCUMENT_UPLOADED",
        "DOCUMENT_CLASSIFIED",
        "EXTRACTION_COMPLETED",
        "DOCUMENT_SUBMITTED",
        "REVIEWER_ASSIGNED",
        "POLICY_VALIDATION_EXECUTED",
        "REVIEW_COMMENT_ADDED",
        "SUBMITTED_FOR_APPROVAL",
        "DOCUMENT_APPROVED",
    ]

    # 10. Verify all important records from a fresh database session.
    with world.fresh_session() as fresh_db:
        persisted_doc = fresh_db.get(Document, doc_id)
        assert persisted_doc is not None
        assert persisted_doc.status == DocumentStatus.APPROVED
        assert persisted_doc.organization_id == world.org_alpha.id
        assert persisted_doc.assigned_reviewer_id == world.reviewer_1.id
        assert persisted_doc.assigned_approver_id == world.approver_1.id

        run = (
            fresh_db.query(PolicyValidationRun)
            .filter(PolicyValidationRun.id == validation_body["id"])
            .one()
        )
        assert run.document_id == doc_id
        assert run.organization_id == world.org_alpha.id
        assert run.status == "FAIL"
        assert run.retrieval_outcome == "full_scope"

        findings = (
            fresh_db.query(PolicyValidationFinding)
            .filter(PolicyValidationFinding.run_id == run.id)
            .all()
        )
        assert len(findings) == 1
        assert findings[0].status == "FAIL"
        assert findings[0].field_name == "total_amount"
        assert findings[0].document_value == "740.00"
        assert findings[0].source_references[0]["chunk_id"] == "qa13-chunk-limit"

        assert fresh_db.query(DocumentTransition).filter(
            DocumentTransition.document_id == doc_id
        ).count() == 4

        assert fresh_db.query(AuditEvent).filter(
            AuditEvent.document_id == doc_id
        ).count() == 9
