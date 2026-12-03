"""Shared test setup."""
from typing import Optional

import jwt
import pytest
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from api.auth import bearer, get_current_user
from main import app


@pytest.fixture
def authorize_test_document():
    """Add a database record for a file created by a storage-only upload test."""
    import json
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db.base import Base
    from app.db.session import get_db
    from app.models.document import Document, DocumentStatus

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    previous = app.dependency_overrides.get(get_db)

    def authorize(document_id, storage_dir, reviewer_id=None):
        metadata = json.loads((storage_dir / "metadata" / f"{document_id}.json").read_text(encoding="utf-8"))
        session.add(Document(
            id=document_id,
            organization_id=metadata["organization_id"],
            uploaded_by=metadata["submitter_id"],
            filename=metadata["filename"],
            file_type=metadata["file_type"],
            file_size=metadata["file_size"],
            storage_path=metadata["storage_path"],
            status=DocumentStatus(metadata["status"]),
            assigned_reviewer_id=reviewer_id,
            metadata_json=metadata,
        ))
        session.commit()
        app.dependency_overrides[get_db] = lambda: session

    yield authorize
    if previous is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = previous
    session.close()
    engine.dispose()


@pytest.fixture(autouse=True)
def no_real_embedding_calls(monkeypatch):
    """Tests must never reach the embedding provider or the language model (cost, quota, flakiness).

    Without a key those modules fail fast with their service errors. Tests that need vectors
    or answers patch `create_embeddings`, `create_query_embedding(s)` or `chat_json` themselves.
    """
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def no_real_services(monkeypatch):
    """Tests must never use the Redis server or the S3 buckets named in the local .env.

    Cache tests supply a fake Redis, and S3 tests use moto with their own settings.
    """
    for name in ("REDIS_URL", "S3_DOCUMENT_BUCKET", "S3_POLICY_BUCKET", "AWS_ACCESS_KEY_ID",
                 "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_REGION", "AWS_DEFAULT_REGION"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def stateless_identity():
    """Resolve the caller from the claims of a self-signed test token, with no database.

    The upload, classification and extraction tests exercise those endpoints, not login. They
    run without a database and mint tokens carrying subject, role, organization, active flag
    and expiry, which is how identity worked before Supabase. Use it with
    `pytestmark = pytest.mark.usefixtures("stateless_identity")`. Permission checks stay real;
    only "who is calling" is taken from the claims. Tests of real authentication must not use it.
    """

    def identity_from_claims(
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    ) -> dict:
        def reject(status: int, code: str, message: str) -> HTTPException:
            return HTTPException(status, detail={"code": code, "message": message})

        token = (credentials.credentials or "").strip() if credentials else ""
        if not token:
            raise reject(401, "UNAUTHENTICATED", "A valid bearer token is required.")
        try:
            claims = jwt.decode(
                token,
                options={"verify_signature": False, "verify_exp": True, "verify_iss": True, "verify_aud": True},
                algorithms=["HS256"],
                issuer="kagaz", audience="kagaz-api",  # the claims the test tokens are minted with
            )
        except jwt.PyJWTError as exc:
            raise reject(401, "UNAUTHENTICATED", "A valid bearer token is required.") from exc
        if not all(str(claims.get(name) or "").strip() for name in ("sub", "role", "organization_id")):
            raise reject(401, "UNAUTHENTICATED", "A valid bearer token is required.")
        if claims.get("active") is False:
            raise reject(403, "ACCOUNT_INACTIVE", "An active user account is required.")
        role = str(claims.get("role") or "")
        return {
            "sub": claims.get("sub"),
            "role": role,
            "organization_id": claims.get("organization_id"),
            "permissions": claims.get("permissions") or [],
            "active": True,
            "memberships": [{"organization_id": claims.get("organization_id"), "role": role}],
        }

    app.dependency_overrides[get_current_user] = identity_from_claims
    yield
    app.dependency_overrides.pop(get_current_user, None)
