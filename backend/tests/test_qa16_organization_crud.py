"""QA-16: exact-behaviour tests for app/crud/organization.py (mutation-testing hardening)."""
from __future__ import annotations

from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.crud.organization import (
    create_organization,
    get_organization,
    get_organization_by_slug,
    unique_slug,
)
from app.db.base import Base
from app.models.organization import Organization
from app.schemas.organization import OrganizationCreate


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()


def _make(db: Session, name: str, slug: str, **extra) -> Organization:
    return create_organization(db, OrganizationCreate(name=name, slug=slug, **extra))


# --- create_organization -------------------------------------------------------------


def test_create_organization_persists_and_returns_committed_row(db: Session) -> None:
    org = _make(db, "Acme Corp", "acme")
    assert org.id and len(org.id) == 36
    assert org.name == "Acme Corp"
    assert org.slug == "acme"
    assert org.is_active is True
    assert org.created_at is not None
    assert org.updated_at is not None
    db.expire_all()
    assert db.query(Organization).count() == 1
    assert db.query(Organization).one().slug == "acme"


def test_create_organization_honours_explicit_id_and_inactive_flag(db: Session) -> None:
    org = _make(db, "Dormant", "dormant", id="org-explicit-id", is_active=False)
    assert org.id == "org-explicit-id"
    assert org.is_active is False


def test_create_organization_commits_so_data_survives_rollback(db: Session) -> None:
    _make(db, "Durable", "durable")
    db.rollback()
    assert db.query(Organization).filter_by(slug="durable").count() == 1


# --- get_organization ----------------------------------------------------------------


def test_get_organization_returns_matching_row_only(db: Session) -> None:
    first = _make(db, "First", "first")
    second = _make(db, "Second", "second")
    assert get_organization(db, first.id).id == first.id
    assert get_organization(db, second.id).slug == "second"


def test_get_organization_returns_none_for_unknown_id(db: Session) -> None:
    _make(db, "First", "first")
    assert get_organization(db, "does-not-exist") is None


# --- get_organization_by_slug --------------------------------------------------------


def test_get_by_slug_finds_exact_slug(db: Session) -> None:
    org = _make(db, "Acme", "acme")
    _make(db, "Other", "other")
    assert get_organization_by_slug(db, "acme").id == org.id


def test_get_by_slug_normalises_case_and_whitespace(db: Session) -> None:
    org = _make(db, "Acme", "acme")
    assert get_organization_by_slug(db, "  ACME  ").id == org.id
    assert get_organization_by_slug(db, "\tAcMe\n").id == org.id


def test_get_by_slug_returns_none_when_missing(db: Session) -> None:
    _make(db, "Acme", "acme")
    assert get_organization_by_slug(db, "nope") is None
    assert get_organization_by_slug(db, "") is None


# --- unique_slug ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Acme", "acme"),
        ("Acme Corp", "acme-corp"),
        ("  Acme   Corp  ", "acme-corp"),
        ("ACME_Corp!!", "acme-corp"),
        ("--Acme--", "acme"),
        ("Acme & Sons, Ltd.", "acme-sons-ltd"),
        ("Zoo 2024", "zoo-2024"),
        ("a/b\\c", "a-b-c"),
    ],
)
def test_unique_slug_builds_url_safe_slug(db: Session, name: str, expected: str) -> None:
    assert unique_slug(db, name) == expected


@pytest.mark.parametrize("name", ["", "   ", "!!!", "---", "日本語"])
def test_unique_slug_falls_back_to_org_when_nothing_usable(db: Session, name: str) -> None:
    assert unique_slug(db, name) == "org"


def test_unique_slug_appends_counter_starting_at_two_on_collision(db: Session) -> None:
    _make(db, "Acme", "acme")
    assert unique_slug(db, "Acme") == "acme-2"


def test_unique_slug_keeps_incrementing_past_existing_suffixes(db: Session) -> None:
    _make(db, "Acme", "acme")
    _make(db, "Acme 2", "acme-2")
    _make(db, "Acme 3", "acme-3")
    assert unique_slug(db, "Acme") == "acme-4"


def test_unique_slug_suffix_is_based_on_original_base_not_previous_attempt(db: Session) -> None:
    _make(db, "Acme", "acme")
    _make(db, "Acme 2", "acme-2")
    # Must be "acme-3", never "acme-2-3".
    assert unique_slug(db, "Acme") == "acme-3"


def test_unique_slug_fallback_also_deduplicates(db: Session) -> None:
    _make(db, "Fallback", "org")
    assert unique_slug(db, "!!!") == "org-2"


def test_unique_slug_lowercases_input(db: Session) -> None:
    assert unique_slug(db, "MiXeD CaSe") == "mixed-case"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Xavier", "xavier"), ("xx", "xx"), ("Max Xu", "max-xu"), ("X-ray", "x-ray")],
)
def test_unique_slug_only_strips_hyphens_never_letters(db: Session, name: str, expected: str) -> None:
    assert unique_slug(db, name) == expected
