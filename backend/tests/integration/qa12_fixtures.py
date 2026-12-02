"""Shared fixtures and multi-role test world for QA-12 workflow, approval, audit, and notification integration tests."""
from __future__ import annotations

import io
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.auth import get_auth_db
from app.crud.user import create_user
from app.db.base import Base
from app.db.session import get_db
from app.models.document import Document, DocumentStatus
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.user import User
from app.schemas.user import UserCreate
from main import app
from tests.auth_helpers import create_access_token, install_fake_supabase

QA12_JWT_SECRET = "qa12-workflow-integration-secret-at-least-32-bytes"


def make_pdf_bytes(text: str = "QA-12 Invoice INV-1001 Total $450.00") -> bytes:
    """Create a minimal valid single-page PDF document in memory."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, text)
    c.save()
    return buf.getvalue()


@pytest.fixture(autouse=True)
def qa12_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Isolate storage, secrets, and external service toggles for QA-12 tests."""
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    (storage_dir / "metadata").mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("JWT_SECRET", QA12_JWT_SECRET)
    monkeypatch.setenv("JWT_ISSUER", "kagaz")
    monkeypatch.setenv("JWT_AUDIENCE", "kagaz-api")
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-qa12-openrouter-key")
    monkeypatch.setenv("TYPESAFE_API_KEY", "dummy-qa12-typesafe-key")
    monkeypatch.delenv("S3_DOCUMENT_BUCKET", raising=False)
    monkeypatch.delenv("S3_POLICY_BUCKET", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    return storage_dir


@pytest.fixture()
def qa12_session_factory() -> Iterator[sessionmaker]:
    """Provide a sessionmaker backed by an isolated in-memory SQLite database with FK checks."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    try:
        yield TestingSession
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def qa12_db(qa12_session_factory: sessionmaker) -> Iterator[Session]:
    """Provide the primary SQLAlchemy session for QA-12 test setup and requests."""
    session = qa12_session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def qa12_fake_supabase(monkeypatch: pytest.MonkeyPatch, qa12_db: Session) -> None:
    """Stub only Supabase token lookup while keeping all DB membership, RBAC, and workflow logic real."""
    install_fake_supabase(monkeypatch, qa12_db)


@pytest.fixture()
def qa12_client(qa12_db: Session) -> Iterator[TestClient]:
    """FastAPI TestClient wired to the isolated QA-12 database session."""

    def _override_get_db():
        yield qa12_db

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as tc:
            yield tc
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_auth_db, None)


class WorkflowWorld:
    """Pre-seeded two-tenant organization graph with every workflow role."""

    def __init__(self, db: Session, storage_dir: Path, session_factory: sessionmaker) -> None:
        self.db = db
        self.storage_dir = storage_dir
        self.session_factory = session_factory

        self.org_alpha = Organization(id=str(uuid.uuid4()), name="Alpha Corp", slug=f"alpha-{uuid.uuid4().hex[:8]}", is_active=True)
        self.org_beta = Organization(id=str(uuid.uuid4()), name="Beta LLC", slug=f"beta-{uuid.uuid4().hex[:8]}", is_active=True)
        self.db.add_all([self.org_alpha, self.org_beta])
        self.db.flush()

        # Org Alpha users
        self.submitter_1 = self._add_member(self.org_alpha.id, "sub1@alpha.test", "Alice Submitter", MembershipRole.SUBMITTER)
        self.submitter_2 = self._add_member(self.org_alpha.id, "sub2@alpha.test", "Aaron Submitter", MembershipRole.SUBMITTER)
        self.reviewer_1 = self._add_member(self.org_alpha.id, "rev1@alpha.test", "Bob Reviewer", MembershipRole.REVIEWER)
        self.reviewer_2 = self._add_member(self.org_alpha.id, "rev2@alpha.test", "Bianca Reviewer", MembershipRole.REVIEWER)
        self.approver_1 = self._add_member(self.org_alpha.id, "app1@alpha.test", "Charlie Approver", MembershipRole.APPROVER)
        self.approver_2 = self._add_member(self.org_alpha.id, "app2@alpha.test", "Clara Approver", MembershipRole.APPROVER)
        self.compliance = self._add_member(self.org_alpha.id, "comp@alpha.test", "Dana Compliance", MembershipRole.COMPLIANCE)
        self.auditor = self._add_member(self.org_alpha.id, "aud@alpha.test", "Eve Auditor", MembershipRole.AUDITOR)
        self.org_admin = self._add_member(self.org_alpha.id, "adm@alpha.test", "Frank Admin", MembershipRole.ORG_ADMIN)
        self.system_admin = self._add_member(self.org_alpha.id, "sys@alpha.test", "Grace SysAdmin", MembershipRole.SYSTEM_ADMIN)

        # Inactive reviewer & inactive membership reviewer in Alpha (must never be eligible)
        self.inactive_reviewer = self._add_member(
            self.org_alpha.id, "inact_rev@alpha.test", "Inactive Reviewer", MembershipRole.REVIEWER, user_active=False
        )
        self.inactive_mem_reviewer = self._add_member(
            self.org_alpha.id, "inact_mem@alpha.test", "Inactive Membership Reviewer", MembershipRole.REVIEWER, membership_active=False
        )

        # Org Beta users
        self.beta_submitter = self._add_member(self.org_beta.id, "sub@beta.test", "Beta Submitter", MembershipRole.SUBMITTER)
        self.beta_reviewer = self._add_member(self.org_beta.id, "rev@beta.test", "Beta Reviewer", MembershipRole.REVIEWER)
        self.beta_approver = self._add_member(self.org_beta.id, "app@beta.test", "Beta Approver", MembershipRole.APPROVER)
        self.beta_auditor = self._add_member(self.org_beta.id, "aud@beta.test", "Beta Auditor", MembershipRole.AUDITOR)
        self.beta_admin = self._add_member(self.org_beta.id, "adm@beta.test", "Beta Admin", MembershipRole.ORG_ADMIN)

        self.db.commit()

    def _add_member(
        self,
        org_id: str,
        email: str,
        full_name: str,
        role: MembershipRole,
        *,
        user_active: bool = True,
        membership_active: bool = True,
    ) -> User:
        uid = str(uuid.uuid4())
        user = create_user(
            self.db,
            UserCreate(
                id=uid,
                email=email,
                full_name=full_name,
                is_active=user_active,
            ),
        )
        user.provider = "supabase"
        user.provider_subject = f"supabase-{uid}"
        self.db.flush()

        membership = Membership(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            user_id=user.id,
            role=role,
            is_active=membership_active,
        )
        self.db.add(membership)
        self.db.flush()
        return user

    def headers(self, user: User, org_id: Optional[str] = None) -> dict[str, str]:
        """Generate real Authorization headers resolved via DB membership."""
        token = create_access_token(user_id=user.id)
        hdrs = {"Authorization": f"Bearer {token}"}
        if org_id is not None:
            hdrs["X-Organization-Id"] = org_id
        return hdrs

    def seed_document(
        self,
        *,
        org_id: Optional[str] = None,
        uploaded_by: Optional[User] = None,
        status: DocumentStatus = DocumentStatus.EXTRACTED,
        classification: str = "financial",
        filename: str = "invoice.pdf",
        assigned_reviewer_id: Optional[str] = None,
        assigned_approver_id: Optional[str] = None,
        revision_number: int = 0,
    ) -> Document:
        """Persist a Document row in the database for workflow testing."""
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        resolved_org = org_id or self.org_alpha.id
        owner = uploaded_by or self.submitter_1
        pdf_path = self.storage_dir / f"{doc_id}.pdf"
        pdf_bytes = make_pdf_bytes(f"Document {doc_id}")
        pdf_path.write_bytes(pdf_bytes)

        doc = Document(
            id=doc_id,
            organization_id=resolved_org,
            uploaded_by=owner.id,
            filename=filename,
            file_type="application/pdf",
            file_size=len(pdf_bytes),
            storage_path=str(pdf_path.resolve()),
            status=status,
            classification=classification,
            classification_confidence=0.95,
            assigned_reviewer_id=assigned_reviewer_id,
            assigned_approver_id=assigned_approver_id,
            revision_number=revision_number,
        )
        self.db.add(doc)
        self.db.commit()
        self.db.refresh(doc)
        return doc

    @contextmanager
    def fresh_session(self) -> Iterator[Session]:
        """Open a brand-new SQLAlchemy session against the same DB to verify committed state."""
        session = self.session_factory()
        try:
            yield session
        finally:
            session.close()


@pytest.fixture()
def qa12_world(qa12_db: Session, qa12_env: Path, qa12_session_factory: sessionmaker) -> WorkflowWorld:
    """Fixture providing a seeded multi-organization WorkflowWorld."""
    return WorkflowWorld(qa12_db, qa12_env, qa12_session_factory)
