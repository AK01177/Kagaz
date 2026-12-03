"""QA-16: exact-behaviour tests for app/core/permissions.py (mutation-testing hardening)."""
from __future__ import annotations

import pytest

from app.core.permissions import (
    PERMISSION_ERROR_DETAILS,
    ROLE_PERMISSIONS,
    Permission,
    get_permissions_for_role,
    identity_has_permission,
    roles_with_permission,
)

ALL_ROLES = {"SUBMITTER", "REVIEWER", "APPROVER", "COMPLIANCE", "AUDITOR", "ORG_ADMIN", "SYSTEM_ADMIN"}


# --- get_permissions_for_role --------------------------------------------------------


@pytest.mark.parametrize("role", sorted(ALL_ROLES))
def test_get_permissions_returns_exact_matrix_entry(role: str) -> None:
    result = get_permissions_for_role(role)
    assert result == ROLE_PERMISSIONS[role]
    assert isinstance(result, frozenset)
    assert result  # every canonical role has at least one grant


@pytest.mark.parametrize("raw", ["reviewer", "  reviewer  ", "Reviewer", "\tREVIEWER\n"])
def test_get_permissions_normalises_case_and_whitespace(raw: str) -> None:
    assert get_permissions_for_role(raw) == ROLE_PERMISSIONS["REVIEWER"]


@pytest.mark.parametrize("raw", [None, "", "   ", "GUEST", "ROOT", "review er"])
def test_get_permissions_unknown_or_blank_role_is_empty_frozenset(raw) -> None:
    result = get_permissions_for_role(raw)
    assert result == frozenset()
    assert isinstance(result, frozenset)


def test_role_separation_of_duties() -> None:
    assert Permission.WORKFLOW_DECIDE in get_permissions_for_role("APPROVER")
    assert Permission.WORKFLOW_DECIDE not in get_permissions_for_role("REVIEWER")
    assert Permission.WORKFLOW_DECIDE not in get_permissions_for_role("SUBMITTER")
    assert Permission.WORKFLOW_SUBMIT in get_permissions_for_role("SUBMITTER")
    assert Permission.WORKFLOW_SUBMIT not in get_permissions_for_role("REVIEWER")
    assert Permission.ADMIN_ORGS_MANAGE in get_permissions_for_role("SYSTEM_ADMIN")
    assert Permission.ADMIN_ORGS_MANAGE not in get_permissions_for_role("ORG_ADMIN")
    assert get_permissions_for_role("AUDITOR") >= {Permission.AUDIT_READ}
    assert Permission.DOCUMENTS_UPLOAD not in get_permissions_for_role("AUDITOR")


# --- roles_with_permission -----------------------------------------------------------


def test_roles_with_permission_returns_exact_role_set() -> None:
    assert roles_with_permission(Permission.WORKFLOW_DECIDE) == frozenset({"APPROVER"})
    assert roles_with_permission(Permission.ADMIN_ORGS_MANAGE) == frozenset({"SYSTEM_ADMIN"})
    assert roles_with_permission(Permission.WORKFLOW_SUBMIT) == frozenset({"SUBMITTER"})
    assert roles_with_permission(Permission.DOCUMENTS_UPLOAD) == frozenset({"SUBMITTER"})
    assert roles_with_permission(Permission.POLICIES_ADMIN) == frozenset({"ORG_ADMIN", "SYSTEM_ADMIN"})
    assert roles_with_permission(Permission.AUDIT_READ) == frozenset(
        {"SUBMITTER", "REVIEWER", "APPROVER", "COMPLIANCE", "AUDITOR"}
    )


@pytest.mark.parametrize("permission", list(Permission))
def test_roles_with_permission_is_consistent_with_role_matrix(permission: Permission) -> None:
    roles = roles_with_permission(permission)
    assert isinstance(roles, frozenset)
    assert roles == frozenset(r for r, perms in ROLE_PERMISSIONS.items() if permission in perms)
    assert roles, f"{permission} is granted to no role"


# --- identity_has_permission ---------------------------------------------------------


@pytest.mark.parametrize("role", sorted(ALL_ROLES))
@pytest.mark.parametrize("permission", list(Permission))
def test_identity_matches_role_matrix_for_every_pair(role: str, permission: Permission) -> None:
    expected = permission in ROLE_PERMISSIONS[role]
    assert identity_has_permission({"role": role}, permission) is expected


def test_identity_accepts_permission_as_string_value() -> None:
    assert identity_has_permission({"role": "APPROVER"}, "workflow:decide") is True
    assert identity_has_permission({"role": "REVIEWER"}, "workflow:decide") is False


def test_identity_rejects_unknown_permission_string() -> None:
    with pytest.raises(ValueError):
        identity_has_permission({"role": "APPROVER"}, "workflow:nonexistent")


@pytest.mark.parametrize("role", ["approver", "  APPROVER ", " Approver\n"])
def test_identity_normalises_role(role: str) -> None:
    assert identity_has_permission({"role": role}, Permission.WORKFLOW_DECIDE) is True


@pytest.mark.parametrize("identity", [{}, {"role": None}, {"role": ""}, {"role": "   "}, {"role": "GUEST"}])
def test_identity_without_valid_role_has_no_matrix_grants(identity) -> None:
    assert identity_has_permission(identity, Permission.DOCUMENTS_READ) is False


@pytest.mark.parametrize("container", [list, tuple, set, frozenset])
def test_identity_honours_explicit_grants_in_every_collection_type(container) -> None:
    identity = {"role": "AUDITOR", "permissions": container(["workflow:decide"])}
    assert identity_has_permission(identity, Permission.WORKFLOW_DECIDE) is True


def test_explicit_grants_are_trimmed_and_stringified() -> None:
    identity = {"role": "AUDITOR", "permissions": ["  workflow:decide  "]}
    assert identity_has_permission(identity, Permission.WORKFLOW_DECIDE) is True


def test_explicit_grant_does_not_leak_to_other_permissions() -> None:
    identity = {"role": "AUDITOR", "permissions": ["workflow:decide"]}
    assert identity_has_permission(identity, Permission.WORKFLOW_SUBMIT) is False
    assert identity_has_permission(identity, Permission.POLICIES_ADMIN) is False


def test_explicit_grant_is_case_sensitive_and_exact() -> None:
    assert identity_has_permission({"role": "AUDITOR", "permissions": ["WORKFLOW:DECIDE"]}, Permission.WORKFLOW_DECIDE) is False
    assert identity_has_permission({"role": "AUDITOR", "permissions": ["workflow:dec"]}, Permission.WORKFLOW_DECIDE) is False


@pytest.mark.parametrize("bad", ["workflow:decide", b"workflow:decide", {"workflow:decide": True}, 42, True])
def test_explicit_grants_must_be_a_list_like_collection(bad) -> None:
    identity = {"role": "AUDITOR", "permissions": bad}
    assert identity_has_permission(identity, Permission.WORKFLOW_DECIDE) is False


@pytest.mark.parametrize("empty", [None, [], (), set(), frozenset(), "", 0])
def test_empty_explicit_grants_add_nothing(empty) -> None:
    identity = {"role": "AUDITOR", "permissions": empty}
    assert identity_has_permission(identity, Permission.WORKFLOW_DECIDE) is False
    assert identity_has_permission(identity, Permission.AUDIT_READ) is True


def test_explicit_grants_work_without_any_role() -> None:
    identity = {"permissions": ["documents:read"]}
    assert identity_has_permission(identity, Permission.DOCUMENTS_READ) is True
    assert identity_has_permission(identity, Permission.DOCUMENTS_UPLOAD) is False


def test_role_grant_wins_even_when_explicit_list_is_malformed() -> None:
    identity = {"role": "APPROVER", "permissions": "garbage"}
    assert identity_has_permission(identity, Permission.WORKFLOW_DECIDE) is True


def test_identity_result_is_a_real_bool() -> None:
    assert identity_has_permission({"role": "APPROVER"}, Permission.WORKFLOW_DECIDE) is True
    assert identity_has_permission({"role": "AUDITOR"}, Permission.WORKFLOW_DECIDE) is False
    assert identity_has_permission({"role": "AUDITOR", "permissions": ["workflow:decide"]}, Permission.WORKFLOW_DECIDE) is True
    assert identity_has_permission({"role": "AUDITOR", "permissions": ["x"]}, Permission.WORKFLOW_DECIDE) is False


# --- static tables -------------------------------------------------------------------


def test_every_permission_has_error_details() -> None:
    assert set(PERMISSION_ERROR_DETAILS) == set(Permission)
    for code, message in PERMISSION_ERROR_DETAILS.values():
        assert code and code == code.upper()
        assert message.endswith(".")


def test_permission_values_are_namespaced_and_unique() -> None:
    values = [p.value for p in Permission]
    assert len(values) == len(set(values))
    assert all(":" in v for v in values)
