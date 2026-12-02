"""QA-11 — Policy Validation Evaluation and Regression Tests.

Exercises the real FastAPI endpoint (`POST /api/documents/{id}/validate-policy`),
auth & RBAC permissions, `PolicyScope` SQL filtering, `run_policy_validation`
code-level verification, and database persistence (`PolicyValidationRun`,
`PolicyValidationFinding`, `AuditEvent`).

Only external/pgvector-specific boundaries are controlled deterministically:
1. `api.auth._supabase_user_from_token` -> via `tests.auth_helpers.install_fake_supabase`
2. `services.policy_validation.create_query_embeddings` -> deterministic unit vectors
3. `services.policy_retrieval._closest_chunks` -> runs real `PolicyScope` + `_chunk_query`
   against SQLite and ranks the returned `PolicyChunk` rows by Python cosine similarity
4. `services.policy_validation.chat_json` -> deterministic scenario evaluator so the
   dataset runs repeatably without live LLM API calls.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.auth import get_auth_db
from app.db.base import Base
from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.extraction import Extraction
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.policy import (
    EMBEDDING_DIMENSION,
    Policy,
    PolicyClassification,
    PolicyChunk,
    PolicyVersion,
    PolicyVersionStatus,
)
from app.models.policy_validation import PolicyValidationFinding, PolicyValidationRun
from app.models.user import User
from app.models.workflow import AuditEvent
from main import app
from services import policy_retrieval, policy_validation
from services.embeddings import EMBEDDING_MODEL
from tests.auth_helpers import create_access_token, install_fake_supabase


# ---------------------------------------------------------------------------
# Deterministic vector & retrieval helpers
# ---------------------------------------------------------------------------

def _unit_vec(a: float = 1.0, b: float = 0.0) -> list[float]:
    norm = math.hypot(a, b) or 1.0
    return [a / norm, b / norm] + [0.0] * (EMBEDDING_DIMENSION - 2)


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(vec_a, vec_b))
    na = math.sqrt(sum(x * x for x in vec_a)) or 1.0
    nb = math.sqrt(sum(y * y for y in vec_b)) or 1.0
    return dot / (na * nb)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db_session():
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

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def seeded_env(db_session: Session, monkeypatch: pytest.MonkeyPatch):
    """Create two isolated organizations, users, active/archived policies, and wire FastAPI."""
    install_fake_supabase(monkeypatch, db_session)

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth_db] = override_db

    # Organizations
    org_a = Organization(id="org-qa11-a", name="Acme Finance Corp", slug="acme-qa11")
    org_b = Organization(id="org-qa11-b", name="Globex Corp", slug="globex-qa11")
    db_session.add_all([org_a, org_b])

    # Users & Memberships
    reviewer_a = User(id="user-qa11-rev-a", email="reviewer.a@acme.test", full_name="Reviewer A")
    reviewer_b = User(id="user-qa11-rev-b", email="reviewer.b@globex.test", full_name="Reviewer B")
    db_session.add_all([reviewer_a, reviewer_b])
    db_session.flush()

    db_session.add_all([
        Membership(organization_id=org_a.id, user_id=reviewer_a.id, role=MembershipRole.REVIEWER, is_active=True),
        Membership(organization_id=org_b.id, user_id=reviewer_b.id, role=MembershipRole.REVIEWER, is_active=True),
    ])

    # Source policy documents
    src_doc_v1 = Document(
        id="src-pol-v1", organization_id=org_a.id, uploaded_by=reviewer_a.id,
        filename="expense_policy_v1.pdf", file_type="application/pdf", file_size=512,
        storage_path="policies/expense_policy_v1.pdf", status=DocumentStatus.CLASSIFIED,
    )
    src_doc_v2 = Document(
        id="src-pol-v2", organization_id=org_a.id, uploaded_by=reviewer_a.id,
        filename="expense_policy_v2.pdf", file_type="application/pdf", file_size=640,
        storage_path="policies/expense_policy_v2.pdf", status=DocumentStatus.CLASSIFIED,
    )
    src_doc_b = Document(
        id="src-pol-b", organization_id=org_b.id, uploaded_by=reviewer_b.id,
        filename="globex_invoice_policy.pdf", file_type="application/pdf", file_size=400,
        storage_path="policies/globex_invoice_policy.pdf", status=DocumentStatus.CLASSIFIED,
    )
    db_session.add_all([src_doc_v1, src_doc_v2, src_doc_b])
    db_session.flush()

    # Org A Policy: v1 ARCHIVED (limit $1000) vs v2 ACTIVE (limit $500)
    policy_a = Policy(
        id="pol-qa11-a",
        organization_id=org_a.id,
        name="Acme Expense & Invoice Policy",
        domain="financial",
        document_type="financial",
        classification=PolicyClassification.INTERNAL,
        current_version="v2",
        is_active=True,
    )
    db_session.add(policy_a)
    db_session.flush()

    ver_a_v1 = PolicyVersion(
        id="ver-qa11-a-v1",
        policy_id=policy_a.id,
        source_document_id=src_doc_v1.id,
        version="v1",
        status=PolicyVersionStatus.ARCHIVED,
        embedding_model=EMBEDDING_MODEL,
    )
    ver_a_v2 = PolicyVersion(
        id="ver-qa11-a-v2",
        policy_id=policy_a.id,
        source_document_id=src_doc_v2.id,
        version="v2",
        status=PolicyVersionStatus.ACTIVE,
        embedding_model=EMBEDDING_MODEL,
    )
    db_session.add_all([ver_a_v1, ver_a_v2])
    db_session.flush()

    chunk_a_v1 = PolicyChunk(
        id="chunk-a-v1-0",
        policy_version_id=ver_a_v1.id,
        chunk_index=0,
        page_number=1,
        section="2.1 Legacy Approval Threshold",
        content="Any single invoice above $1,000 requires prior written approval.",
        embedding=_unit_vec(1.0, 0.0),
    )
    chunk_a_v2_limit = PolicyChunk(
        id="chunk-a-v2-0",
        policy_version_id=ver_a_v2.id,
        chunk_index=0,
        page_number=3,
        section="2.3 Approval Threshold",
        content="Any single expense claim or invoice with a total above $500 requires prior written approval.",
        embedding=_unit_vec(1.0, 0.0),
    )
    chunk_a_v2_vendor = PolicyChunk(
        id="chunk-a-v2-1",
        policy_version_id=ver_a_v2.id,
        chunk_index=1,
        page_number=4,
        section="3.1 Vendor Identification",
        content="Every invoice must clearly state a valid supplier_name and invoice_number before payment.",
        embedding=_unit_vec(0.9, 0.1),
    )
    db_session.add_all([chunk_a_v1, chunk_a_v2_limit, chunk_a_v2_vendor])

    # Org B Policy: ACTIVE (limit $10,000) — must NEVER leak to Org A
    policy_b = Policy(
        id="pol-qa11-b",
        organization_id=org_b.id,
        name="Globex High-Limit Policy",
        domain="financial",
        document_type="financial",
        classification=PolicyClassification.INTERNAL,
        current_version="v1",
        is_active=True,
    )
    db_session.add(policy_b)
    db_session.flush()

    ver_b_v1 = PolicyVersion(
        id="ver-qa11-b-v1",
        policy_id=policy_b.id,
        source_document_id=src_doc_b.id,
        version="v1",
        status=PolicyVersionStatus.ACTIVE,
        embedding_model=EMBEDDING_MODEL,
    )
    db_session.add(ver_b_v1)
    db_session.flush()

    chunk_b_v1 = PolicyChunk(
        id="chunk-b-v1-0",
        policy_version_id=ver_b_v1.id,
        chunk_index=0,
        page_number=1,
        section="1.1 Globex Limit",
        content="Globex invoices up to $10,000 are automatically approved without review.",
        embedding=_unit_vec(1.0, 0.0),
    )
    db_session.add(chunk_b_v1)
    db_session.commit()

    # Deterministic embeddings
    monkeypatch.setattr(
        policy_validation,
        "create_query_embeddings",
        lambda queries: [_unit_vec(1.0, 0.0) for _ in queries],
    )

    # Real PolicyScope SQL query + Python cosine ranking (replacing only pgvector's SQL operator)
    def sqlite_closest_chunks(db: Session, scope: policy_retrieval.PolicyScope, embedding: list[float], limit: int) -> list:
        rows = policy_retrieval._chunk_query(
            db, scope, Policy, PolicyVersion, PolicyChunk, Document
        ).all()
        scored = []
        for pol, ver, chk, doc in rows:
            chk_vec = list(chk.embedding) if chk.embedding is not None else _unit_vec(0.0, 1.0)
            score = _cosine_similarity(chk_vec, embedding)
            scored.append((pol, ver, chk, score, doc))
        scored.sort(key=lambda item: (item[3], -item[2].chunk_index), reverse=True)
        return scored[:limit]

    monkeypatch.setattr(policy_retrieval, "_closest_chunks", sqlite_closest_chunks)

    try:
        yield {
            "db": db_session,
            "client": TestClient(app),
            "org_a": org_a,
            "org_b": org_b,
            "reviewer_a": reviewer_a,
            "reviewer_b": reviewer_b,
            "token_a": create_access_token(user_id=reviewer_a.id),
            "token_b": create_access_token(user_id=reviewer_b.id),
            "policy_a": policy_a,
            "ver_a_v1": ver_a_v1,
            "ver_a_v2": ver_a_v2,
            "chunk_a_v2_limit": chunk_a_v2_limit,
            "chunk_a_v2_vendor": chunk_a_v2_vendor,
            "policy_b": policy_b,
        }
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_auth_db, None)


def _create_document(
    db: Session,
    org_id: str,
    reviewer_id: str,
    classification: str | None = "financial",
    fields: dict[str, tuple[str, float]] | None = None,
) -> Document:
    doc = Document(
        id=f"doc-{uuid4().hex[:12]}",
        organization_id=org_id,
        uploaded_by=reviewer_id,
        assigned_reviewer_id=reviewer_id,
        filename="submitted_invoice.pdf",
        file_type="application/pdf",
        file_size=2048,
        storage_path="uploads/submitted_invoice.pdf",
        classification=classification,
        status=DocumentStatus.SUBMITTED,
    )
    db.add(doc)
    db.flush()
    for name, (val, conf) in (fields or {}).items():
        db.add(Extraction(document_id=doc.id, field_name=name, value=val, confidence=conf))
    db.commit()
    return doc


# ---------------------------------------------------------------------------
# QA-11 Repeatable Evaluation Dataset
# ---------------------------------------------------------------------------

QUOTE_LIMIT = "total above $500 requires prior written approval"
QUOTE_VENDOR = "must clearly state a valid supplier_name and invoice_number"


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    category: str
    description: str
    classification: str | None
    fields: dict[str, tuple[str, float]]
    judge_fn: Callable[[dict[str, Any]], dict[str, Any]]
    expected_run_status: str
    expected_finding_statuses: set[str]


def _judge_compliant(_prompt: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": "Invoice complies with Acme Expense & Invoice Policy.",
        "irrelevant_chunk_ids": [],
        "findings": [
            {
                "status": "PASS",
                "requirement": "Approval threshold ($500)",
                "explanation": "Invoice total of 420.00 is within the $500 limit.",
                "field_name": "total_amount",
                "document_value": "420.00",
                "confidence": 0.96,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            },
            {
                "status": "PASS",
                "requirement": "Vendor identification",
                "explanation": "Supplier name and invoice number are present.",
                "field_name": "supplier_name",
                "document_value": "Acme Office Supplies",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-1"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-1", "quote": QUOTE_VENDOR}],
            },
        ],
    }


def _judge_non_compliant(_prompt: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": "Invoice exceeds the $500 approval threshold.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "FAIL",
                "requirement": "Approval threshold ($500)",
                "explanation": "Invoice total of 740.00 exceeds $500 without prior written approval.",
                "field_name": "total_amount",
                "document_value": "740.00",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            }
        ],
    }


def _judge_missing_info(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Even if LLM proposes FAIL on a missing schema field (invoice_number), code must classify as MISSING_INFORMATION
    return {
        "summary": "Invoice number is missing.",
        "irrelevant_chunk_ids": ["chunk-a-v2-0"],
        "findings": [
            {
                "status": "FAIL",
                "requirement": "Vendor identification",
                "explanation": "Cannot verify invoice_number because it was not extracted.",
                "field_name": "invoice_number",
                "document_value": None,
                "confidence": 0.90,
                "source_chunk_ids": ["chunk-a-v2-1"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-1", "quote": QUOTE_VENDOR}],
            }
        ],
    }


def _judge_ambiguous_conflict(_prompt: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": "Conflicting evaluation on approval threshold.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "PASS",
                "requirement": "Approval threshold ($500)",
                "explanation": "Appears within limit under one reading.",
                "field_name": "total_amount",
                "document_value": "500.00",
                "confidence": 0.85,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            },
            {
                "status": "FAIL",
                "requirement": "Approval threshold ($500)",
                "explanation": "Boundary value $500.00 is ambiguous.",
                "field_name": "total_amount",
                "document_value": "500.00",
                "confidence": 0.85,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            },
        ],
    }


def _judge_ambiguous_explicit_review(_prompt: dict[str, Any]) -> dict[str, Any]:
    return {
        "summary": "Requires human review due to unclear applicability.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "NEEDS_HUMAN_REVIEW",
                "requirement": "Approval threshold ($500)",
                "explanation": "Ambiguous whether prior written approval was attached externally.",
                "field_name": "total_amount",
                "document_value": "500.00",
                "confidence": 0.60,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            }
        ],
    }


def _judge_fp_formatted_pass(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Formatted currency "$420" matches stored "420.00" -> must NOT trigger false-positive downgrade
    return {
        "summary": "Compliant under formatted amount comparison.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "PASS",
                "requirement": "Approval threshold ($500)",
                "explanation": "Total $420 is below $500.",
                "field_name": "total_amount",
                "document_value": "$420",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            }
        ],
    }


def _judge_fn_formatted_fail(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Formatted currency "$7,250" matches stored "7250.00" -> must remain FAIL
    return {
        "summary": "Over-limit invoice detected.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "FAIL",
                "requirement": "Approval threshold ($500)",
                "explanation": "Total $7,250 exceeds the $500 limit.",
                "field_name": "total_amount",
                "document_value": "$7,250",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            }
        ],
    }


def _judge_fn_empty_findings(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Regression: empty findings list must NEVER imply PASS
    return {
        "summary": "No issues found.",
        "irrelevant_chunk_ids": ["chunk-a-v2-0", "chunk-a-v2-1"],
        "findings": [],
    }


def _judge_fn_fabricated_quote_pass(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Regression: LLM attempts to PASS using a fabricated quote not in the clause
    return {
        "summary": "Approved.",
        "irrelevant_chunk_ids": ["chunk-a-v2-1"],
        "findings": [
            {
                "status": "PASS",
                "requirement": "Approval threshold ($500)",
                "explanation": "Claims compliant.",
                "field_name": "total_amount",
                "document_value": "7250.00",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": "all invoices are automatically approved"}],
            }
        ],
    }


def _judge_fn_unaccounted_clause(_prompt: dict[str, Any]) -> dict[str, Any]:
    # Regression: LLM checks one clause and silently drops chunk-a-v2-1 without citing or ruling it irrelevant
    return {
        "summary": "Partial check.",
        "irrelevant_chunk_ids": [],
        "findings": [
            {
                "status": "PASS",
                "requirement": "Approval threshold ($500)",
                "explanation": "Amount is within limit.",
                "field_name": "total_amount",
                "document_value": "300.00",
                "confidence": 0.95,
                "source_chunk_ids": ["chunk-a-v2-0"],
                "source_quotes": [{"source_chunk_id": "chunk-a-v2-0", "quote": QUOTE_LIMIT}],
            }
        ],
    }


QA11_EVAL_DATASET: list[EvalCase] = [
    EvalCase(
        case_id="QA-11-001",
        category="compliant",
        description="Compliant invoice within $500 limit with all required fields",
        classification="financial",
        fields={
            "invoice_number": ("INV-1001", 0.96),
            "supplier_name": ("Acme Office Supplies", 0.95),
            "total_amount": ("420.00", 0.96),
        },
        judge_fn=_judge_compliant,
        expected_run_status="PASS",
        expected_finding_statuses={"PASS"},
    ),
    EvalCase(
        case_id="QA-11-002",
        category="non_compliant",
        description="Non-compliant invoice above $500 limit with high confidence",
        classification="financial",
        fields={
            "invoice_number": ("INV-1002", 0.96),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("740.00", 0.95),
        },
        judge_fn=_judge_non_compliant,
        expected_run_status="FAIL",
        expected_finding_statuses={"FAIL"},
    ),
    EvalCase(
        case_id="QA-11-003",
        category="incomplete",
        description="Missing invoice_number must become MISSING_INFORMATION, never FAIL",
        classification="financial",
        fields={
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("300.00", 0.95),
        },
        judge_fn=_judge_missing_info,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"MISSING_INFORMATION"},
    ),
    EvalCase(
        case_id="QA-11-004",
        category="incomplete",
        description="Document with zero extracted fields escalates to NEEDS_HUMAN_REVIEW",
        classification="financial",
        fields={},
        judge_fn=_judge_compliant,  # should not even be called
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-005",
        category="ambiguous",
        description="Conflicting PASS and FAIL on same requirement escalates to NEEDS_HUMAN_REVIEW",
        classification="financial",
        fields={
            "invoice_number": ("INV-1005", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("500.00", 0.95),
        },
        judge_fn=_judge_ambiguous_conflict,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-006",
        category="ambiguous",
        description="Uncertain evidence with low evaluator confidence escalates to NEEDS_HUMAN_REVIEW",
        classification="financial",
        fields={
            "invoice_number": ("INV-1006", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("500.00", 0.95),
        },
        judge_fn=_judge_ambiguous_explicit_review,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-007",
        category="false_positive_regression",
        description="Formatted currency ($420 vs 420.00) must still PASS without false downgrade",
        classification="financial",
        fields={
            "invoice_number": ("INV-1007", 0.95),
            "supplier_name": ("Acme Office Supplies", 0.95),
            "total_amount": ("420.00", 0.95),
        },
        judge_fn=_judge_fp_formatted_pass,
        expected_run_status="PASS",
        expected_finding_statuses={"PASS"},
    ),
    EvalCase(
        case_id="QA-11-008",
        category="false_positive_regression",
        description="Over-limit amount with low extraction confidence (0.45) must NOT confirm FAIL",
        classification="financial",
        fields={
            "invoice_number": ("INV-1008", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("740.00", 0.45),
        },
        judge_fn=_judge_non_compliant,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-009",
        category="false_negative_regression",
        description="Over-limit formatted currency ($7,250 vs 7250.00) must still be caught as FAIL",
        classification="financial",
        fields={
            "invoice_number": ("INV-1009", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("7250.00", 0.95),
        },
        judge_fn=_judge_fn_formatted_fail,
        expected_run_status="FAIL",
        expected_finding_statuses={"FAIL"},
    ),
    EvalCase(
        case_id="QA-11-010",
        category="false_negative_regression",
        description="Empty findings list must never imply PASS",
        classification="financial",
        fields={
            "invoice_number": ("INV-1010", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("7250.00", 0.95),
        },
        judge_fn=_judge_fn_empty_findings,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-011",
        category="false_negative_regression",
        description="Fabricated quote attempting to PASS must be downgraded to NEEDS_HUMAN_REVIEW",
        classification="financial",
        fields={
            "invoice_number": ("INV-1011", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("7250.00", 0.95),
        },
        judge_fn=_judge_fn_fabricated_quote_pass,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-012",
        category="false_negative_regression",
        description="Unaccounted policy clause must block PASS and require human review",
        classification="financial",
        fields={
            "invoice_number": ("INV-1012", 0.95),
            "supplier_name": ("Delta Supplies", 0.95),
            "total_amount": ("300.00", 0.95),
        },
        judge_fn=_judge_fn_unaccounted_clause,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"PASS", "NEEDS_HUMAN_REVIEW"},
    ),
    EvalCase(
        case_id="QA-11-013",
        category="ambiguous",
        description="Unclassified document cannot PASS automatically and escalates to NEEDS_HUMAN_REVIEW",
        classification=None,
        fields={
            "total_amount": ("300.00", 0.95),
        },
        judge_fn=_judge_compliant,
        expected_run_status="NEEDS_HUMAN_REVIEW",
        expected_finding_statuses={"NEEDS_HUMAN_REVIEW"},
    ),
]


def _run_case_via_api(
    seeded_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    case: EvalCase,
) -> dict[str, Any]:
    db: Session = seeded_env["db"]
    client: TestClient = seeded_env["client"]
    org_a: Organization = seeded_env["org_a"]
    reviewer_a: User = seeded_env["reviewer_a"]
    token_a: str = seeded_env["token_a"]

    doc = _create_document(db, org_a.id, reviewer_a.id, case.classification, case.fields)
    monkeypatch.setattr(
        policy_validation,
        "chat_json",
        lambda _sys, user_msg: case.judge_fn(json.loads(user_msg)),
    )

    resp = client.post(
        f"/api/documents/{doc.id}/validate-policy",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert resp.status_code == 200, f"{case.case_id} API error: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Parameterized Evaluation Dataset Tests (Expected vs Actual)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", QA11_EVAL_DATASET, ids=[c.case_id for c in QA11_EVAL_DATASET])
def test_qa11_evaluation_dataset(seeded_env, monkeypatch: pytest.MonkeyPatch, case: EvalCase):
    """Run every QA-11 dataset case through the real API and verify Expected vs Actual."""
    body = _run_case_via_api(seeded_env, monkeypatch, case)

    actual_run_status = body["status"]
    actual_finding_statuses = {f["status"] for f in body["findings"]}

    record = {
        "test_case": case.case_id,
        "category": case.category,
        "expected": case.expected_run_status,
        "actual": actual_run_status,
        "result": "PASS" if actual_run_status == case.expected_run_status else "FAIL",
    }

    assert record["result"] == "PASS", f"Eval mismatch: {record} ({case.description})"
    assert case.expected_finding_statuses.issubset(actual_finding_statuses), (
        f"{case.case_id}: expected finding statuses {case.expected_finding_statuses}, got {actual_finding_statuses}"
    )


# ---------------------------------------------------------------------------
# 2. Evidence, Source, and Policy Version Correctness
# ---------------------------------------------------------------------------

def test_qa11_finding_cites_active_policy_version_and_exact_source_metadata(
    seeded_env, monkeypatch: pytest.MonkeyPatch
):
    """Findings must cite the ACTIVE v2 policy version and exact chunk metadata, never archived v1."""
    case = QA11_EVAL_DATASET[1]  # QA-11-002 non-compliant
    body = _run_case_via_api(seeded_env, monkeypatch, case)

    # Policy version snapshot must reference v2, never archived v1
    versions = body["policy_versions"]
    assert len(versions) == 1
    assert versions[0]["policy_id"] == "pol-qa11-a"
    assert versions[0]["policy_version_id"] == "ver-qa11-a-v2"
    assert versions[0]["version"] == "v2"
    assert versions[0]["source_document_id"] == "src-pol-v2"

    # Finding source reference must match chunk-a-v2-0 metadata
    fail_finding = next(f for f in body["findings"] if f["status"] == "FAIL")
    src = fail_finding["sources"][0]
    assert src["reference_type"] == "POLICY_CHUNK"
    assert src["policy_id"] == "pol-qa11-a"
    assert src["policy_version_id"] == "ver-qa11-a-v2"
    assert src["policy_version"] == "v2"
    assert src["chunk_id"] == "chunk-a-v2-0"
    assert src["chunk_index"] == 0
    assert src["page_number"] == 3
    assert src["section"] == "2.3 Approval Threshold"
    assert src["source_document_id"] == "src-pol-v2"
    assert src["source_filename"] == "expense_policy_v2.pdf"
    assert src["supporting_quote"] == QUOTE_LIMIT


# ---------------------------------------------------------------------------
# 3. Tenant / Organization Isolation
# ---------------------------------------------------------------------------

def test_qa11_tenant_isolation_prevents_cross_org_policy_and_document_access(
    seeded_env, monkeypatch: pytest.MonkeyPatch
):
    """Org A validation must never see Org B's $10,000 policy; Org B cannot validate Org A's document."""
    seen_chunk_ids: list[str] = []

    def spy_judge(_sys: str, user_msg: str) -> dict[str, Any]:
        payload = json.loads(user_msg)
        seen_chunk_ids.extend(c["chunk_id"] for c in payload["policy_chunks"])
        return _judge_non_compliant(payload)

    db: Session = seeded_env["db"]
    client: TestClient = seeded_env["client"]
    doc_a = _create_document(
        db, seeded_env["org_a"].id, seeded_env["reviewer_a"].id, "financial",
        {"invoice_number": ("INV-ISO-1", 0.95), "supplier_name": ("Delta", 0.95), "total_amount": ("740.00", 0.95)},
    )
    monkeypatch.setattr(policy_validation, "chat_json", spy_judge)

    # 1. Org A validates its own document -> only Org A chunks seen, never chunk-b-v1-0
    resp_a = client.post(
        f"/api/documents/{doc_a.id}/validate-policy",
        headers={"Authorization": f"Bearer {seeded_env['token_a']}"},
    )
    assert resp_a.status_code == 200
    assert "chunk-b-v1-0" not in seen_chunk_ids
    assert set(seen_chunk_ids) == {"chunk-a-v2-0", "chunk-a-v2-1"}

    # 2. Org B reviewer tries to validate Org A's document -> 404 (isolated)
    resp_b = client.post(
        f"/api/documents/{doc_a.id}/validate-policy",
        headers={"Authorization": f"Bearer {seeded_env['token_b']}"},
    )
    assert resp_b.status_code == 404


# ---------------------------------------------------------------------------
# 4. Persistence & Audit Trail Verification
# ---------------------------------------------------------------------------

def test_qa11_validation_run_findings_and_audit_event_are_persisted(
    seeded_env, monkeypatch: pytest.MonkeyPatch
):
    """PolicyValidationRun, PolicyValidationFinding, and AuditEvent must be stored in DB."""
    db: Session = seeded_env["db"]
    case = QA11_EVAL_DATASET[1]  # QA-11-002 FAIL
    body = _run_case_via_api(seeded_env, monkeypatch, case)

    run = db.query(PolicyValidationRun).filter(PolicyValidationRun.id == body["id"]).one()
    assert run.status == "FAIL"
    assert run.organization_id == "org-qa11-a"
    assert run.requested_by == "user-qa11-rev-a"
    assert run.retrieval_outcome == "full_scope"
    assert run.policy_versions[0]["version"] == "v2"

    findings = db.query(PolicyValidationFinding).filter(PolicyValidationFinding.run_id == run.id).all()
    assert len(findings) == 1
    assert findings[0].status == "FAIL"
    assert findings[0].field_name == "total_amount"
    assert findings[0].document_value == "740.00"
    assert findings[0].source_references[0]["policy_version"] == "v2"

    audit = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.document_id == run.document_id,
            AuditEvent.event_type == "POLICY_VALIDATION_EXECUTED",
        )
        .one()
    )
    assert audit.organization_id == "org-qa11-a"
    assert audit.details["validation_status"] == "FAIL"
    assert audit.details["policy_versions"] == ["v2"]


# ---------------------------------------------------------------------------
# 5. Repeatability Verification
# ---------------------------------------------------------------------------

def test_qa11_dataset_evaluation_is_repeatable_and_deterministic(
    seeded_env, monkeypatch: pytest.MonkeyPatch
):
    """Running the evaluation dataset twice must produce identical run & finding statuses."""
    first_pass = []
    second_pass = []

    for case in QA11_EVAL_DATASET:
        r1 = _run_case_via_api(seeded_env, monkeypatch, case)
        r2 = _run_case_via_api(seeded_env, monkeypatch, case)
        first_pass.append((case.case_id, r1["status"], [f["status"] for f in r1["findings"]]))
        second_pass.append((case.case_id, r2["status"], [f["status"] for f in r2["findings"]]))

    assert first_pass == second_pass


# ---------------------------------------------------------------------------
# 6. Unindexed Policy & Role Escalation Regression
# ---------------------------------------------------------------------------

def test_qa11_unindexed_applicable_policy_blocks_pass_and_is_reported(
    seeded_env, monkeypatch: pytest.MonkeyPatch
):
    """If an applicable policy has no searchable chunks, validation must not silently PASS."""
    db: Session = seeded_env["db"]
    unindexed_policy = Policy(
        id="pol-qa11-unindexed",
        organization_id=seeded_env["org_a"].id,
        name="Travel & Per Diem Policy",
        domain="financial",
        document_type="financial",
        classification=PolicyClassification.INTERNAL,
        current_version="v3",
        is_active=True,
    )
    db.add(unindexed_policy)
    db.commit()

    body = _run_case_via_api(seeded_env, monkeypatch, QA11_EVAL_DATASET[0])
    assert body["status"] == "NEEDS_HUMAN_REVIEW"
    assert any(
        pv["policy_name"] == "Travel & Per Diem Policy" and pv.get("index_status") == "NOT_SEARCHABLE"
        for pv in body["policy_versions"]
    )
    assert any(
        f["status"] == "NEEDS_HUMAN_REVIEW" and "Travel & Per Diem Policy" in f["requirement"]
        for f in body["findings"]
    )

