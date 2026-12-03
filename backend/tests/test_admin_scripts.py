"""Exercise administrative scripts with isolated data and mocked services."""
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.membership import Membership
from app.models.organization import Organization
from app.models.user import User
from app.db import seed_demo, session
from scripts import reindex_policies


def test_demo_signups_send_expected_users_to_configured_provider(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.invalid/")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "test-key")
    post = Mock(return_value=Mock(status_code=200))
    monkeypatch.setattr(seed_demo.httpx, "post", post)

    seed_demo.create_supabase_logins()

    assert post.call_count == len(seed_demo.DEMO_USERS)
    assert all(call.args[0] == "https://example.invalid/auth/v1/signup" for call in post.call_args_list)
    assert [call.kwargs["json"]["email"] for call in post.call_args_list] == [
        email for email, _, _, _ in seed_demo.DEMO_USERS
    ]


def test_demo_seed_is_idempotent_and_keeps_memberships_separate(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(session, "SessionLocal", factory)
    try:
        seed_demo.seed_database()
        seed_demo.seed_database()
        with factory() as db:
            assert db.query(Organization).count() == len(seed_demo.ORG_NAMES)
            assert db.query(User).count() == len({entry[0] for entry in seed_demo.DEMO_USERS})
            assert db.query(Membership).count() == len(seed_demo.DEMO_USERS)
            multi = db.query(User).filter(User.email == "demo.multi@kagaz-demo.test").one()
            assert db.query(Membership).filter(Membership.user_id == multi.id).count() == 2
    finally:
        engine.dispose()


def test_reindex_requires_database(monkeypatch):
    monkeypatch.setattr(reindex_policies, "SessionLocal", None)
    with pytest.raises(SystemExit, match="DATABASE_URL is not configured"):
        reindex_policies.main()


@pytest.mark.parametrize("results, expected", [
    ({}, "Nothing to re-index"),
    ({"version-1": 3, "version-2": 0}, "version-1: re-indexed 3 chunks"),
])
def test_reindex_reports_results(monkeypatch, capsys, results, expected):
    db = Mock()
    context = Mock()
    context.__enter__ = Mock(return_value=db)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(reindex_policies, "SessionLocal", lambda: context)
    storage = object()
    monkeypatch.setattr(reindex_policies, "get_policy_storage", lambda: storage)
    reindex = Mock(return_value=results)
    monkeypatch.setattr(reindex_policies, "reindex_stale_versions", reindex)

    reindex_policies.main()

    reindex.assert_called_once_with(db, storage)
    output = capsys.readouterr().out
    assert expected in output
    if results:
        assert "version-2: FAILED" in output
