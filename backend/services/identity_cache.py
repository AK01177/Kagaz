"""Redis cache for the signed-in person's user, organization and role.

These are read from the database on every request. A cached copy lives for a short time, and
any saved change to a user, membership or organization makes all cached copies unusable at once.
Changes made outside this app (for example in the Supabase SQL editor) show up after the expiry.
Without REDIS_URL, or when Redis is down, requests read the database as before.
"""
from __future__ import annotations

import json
import logging
from typing import Optional
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.models.membership import Membership
from app.models.organization import Organization
from app.models.user import User
from services.token_cache import get_redis

logger = logging.getLogger(__name__)

IDENTITY_TTL_SECONDS = 60
_VERSION_KEY = "kagaz:identity:version"
_CHANGED = "kagaz_identity_changed"
_CACHED_MODELS = (User, Membership, Organization)


def identity_key(supabase_user_id: str, organization_id: Optional[str]) -> Optional[str]:
    """Where this identity is cached, or None when there is no cache.

    Ask for the key before reading the database: it contains the current version, so an answer
    read just before a change is stored under the old version and never used again.
    """
    try:
        client = get_redis()
        if client is None:
            return None
        version = client.get(_VERSION_KEY)
        if version is None:
            client.set(_VERSION_KEY, uuid4().hex, nx=True)
            version = client.get(_VERSION_KEY)
        return f"kagaz:identity:{version.decode()}:{supabase_user_id}:{organization_id or ''}"
    except Exception:
        logger.warning("Identity cache unavailable; reading the database", exc_info=True)
        return None


def get_cached_identity(key: Optional[str]) -> Optional[dict]:
    if key is None:
        return None
    try:
        raw = get_redis().get(key)
        return json.loads(raw) if raw else None
    except Exception:
        logger.warning("Identity cache read failed", exc_info=True)
        return None


def cache_identity(key: Optional[str], identity: dict) -> None:
    if key is None:
        return
    try:
        get_redis().setex(key, IDENTITY_TTL_SECONDS, json.dumps(identity))
    except Exception:
        logger.warning("Identity cache write failed", exc_info=True)


def forget_all_identities() -> None:
    try:
        client = get_redis()
        if client is not None:
            client.set(_VERSION_KEY, uuid4().hex)
    except Exception:
        logger.warning("Could not clear the identity cache; it expires on its own", exc_info=True)


# Watching the database session covers every place that changes these records, including new ones.
@event.listens_for(Session, "after_flush")
def _note_identity_change(session, _flush_context):
    if any(isinstance(row, _CACHED_MODELS) for row in (*session.new, *session.dirty, *session.deleted)):
        session.info[_CHANGED] = True


@event.listens_for(Session, "after_commit")
def _clear_after_commit(session):
    if session.info.pop(_CHANGED, False):
        forget_all_identities()


@event.listens_for(Session, "after_rollback")
def _discard_on_rollback(session):
    session.info.pop(_CHANGED, None)
