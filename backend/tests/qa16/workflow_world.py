"""Shared in-memory world for QA-16 service-level workflow tests (no HTTP, no mocks of workflow logic)."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.document import Document, DocumentStatus
from app.models.membership import Membership, MembershipRole
from app.models.organization import Organization
from app.models.user import User
from storage.document_storage import DocumentStorage


@pytest.fixture()
def wf_db() -> Iterator[Session]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


class World:
    BASE_TIME = datetime(2024, 1, 1, tzinfo=timezone.utc)

    def __init__(self, db: Session, tmp_path: Path) -> None:
        self.db = db
        self.storage = DocumentStorage(str(tmp_path / "storage"))
        (tmp_path / "storage").mkdir(parents=True, exist_ok=True)
        self._tick = 0
        self.org = self._org("Alpha")
        self.other_org = self._org("Beta")
        self.sub = self.user("sub", MembershipRole.SUBMITTER)
        self.sub2 = self.user("sub2", MembershipRole.SUBMITTER)
        self.rev = self.user("rev", MembershipRole.REVIEWER)
        self.rev2 = self.user("rev2", MembershipRole.REVIEWER)
        self.app = self.user("app", MembershipRole.APPROVER)
        self.app2 = self.user("app2", MembershipRole.APPROVER)
        self.admin = self.user("admin", MembershipRole.ORG_ADMIN)
        self.sysadmin = self.user("sysadmin", MembershipRole.SYSTEM_ADMIN)
        self.auditor = self.user("auditor", MembershipRole.AUDITOR)
        self.compliance = self.user("compliance", MembershipRole.COMPLIANCE)
        self.other_rev = self.user("other_rev", MembershipRole.REVIEWER, org=self.other_org)
        self.db.commit()

    def _org(self, name: str) -> Organization:
        org = Organization(id=str(uuid.uuid4()), name=name, slug=f"{name.lower()}-{uuid.uuid4().hex[:6]}", is_active=True)
        self.db.add(org)
        self.db.flush()
        return org

    def user(
        self,
        label: str,
        role: MembershipRole,
        *,
        org: Optional[Organization] = None,
        user_active: bool = True,
        membership_active: bool = True,
        created_at: Optional[datetime] = None,
    ) -> User:
        self._tick += 1
        uid = str(uuid.uuid4())
        user = User(
            id=uid,
            email=f"{label}-{uid[:6]}@test.example",
            full_name=f"{label.title()} Person",
            is_active=user_active,
            created_at=created_at or (self.BASE_TIME + timedelta(minutes=self._tick)),
        )
        self.db.add(user)
        self.db.flush()
        self.db.add(
            Membership(
                id=str(uuid.uuid4()),
                organization_id=(org or self.org).id,
                user_id=uid,
                role=role,
                is_active=membership_active,
            )
        )
        self.db.flush()
        return user

    def actor(self, user: User, role: str, *, org: Optional[Organization] = None, **extra) -> dict:
        data = {
            "sub": user.id,
            "role": role,
            "organization_id": (org or self.org).id,
            "active": True,
        }
        data.update(extra)
        return data

    def doc(
        self,
        status: DocumentStatus = DocumentStatus.EXTRACTED,
        *,
        uploaded_by: Optional[User] = None,
        reviewer: Optional[User] = None,
        approver: Optional[User] = None,
        revision: int = 0,
        org: Optional[Organization] = None,
        classification: Optional[str] = "invoice",
        filename: str = "doc.pdf",
        updated_offset: Optional[int] = None,
    ) -> Document:
        self._tick += 1
        doc_id = f"doc-{uuid.uuid4().hex[:10]}"
        document = Document(
            id=doc_id,
            organization_id=(org or self.org).id,
            uploaded_by=(uploaded_by or self.sub).id,
            filename=filename,
            file_type="application/pdf",
            file_size=1234,
            storage_path=str(Path("x") / f"{doc_id}.pdf"),
            status=status,
            classification=classification,
            classification_confidence=0.9,
            assigned_reviewer_id=reviewer.id if reviewer else None,
            assigned_approver_id=approver.id if approver else None,
            revision_number=revision,
            upload_timestamp=self.BASE_TIME + timedelta(hours=self._tick),
            workflow_updated_at=(self.BASE_TIME + timedelta(days=updated_offset)) if updated_offset is not None else None,
        )
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        return document


@pytest.fixture()
def world(wf_db: Session, tmp_path: Path) -> World:
    return World(wf_db, tmp_path)
