"""Rate-limit behavior for shared Redis and the local fallback."""
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from services import rate_limit


@pytest.fixture(autouse=True)
def clear_buckets():
    rate_limit._counts.clear()
    yield
    rate_limit._counts.clear()


def test_shared_limit_allows_requests_and_does_not_expose_identifiers(monkeypatch):
    redis = Mock()
    redis.eval.return_value = 1
    monkeypatch.setattr(rate_limit, "get_redis", lambda: redis)

    rate_limit.check_limit("processing", [("user:private-id", 2), ("org:private-org", 5)], window=30)

    arguments = redis.eval.call_args.args
    assert arguments[1] == 2
    assert all(secret not in str(arguments) for secret in ("private-id", "private-org"))
    assert arguments[-3:] == (2, 5, 30)
    assert rate_limit._counts == {}


def test_shared_limit_rejection_does_not_fall_back(monkeypatch):
    redis = Mock()
    redis.eval.return_value = 0
    monkeypatch.setattr(rate_limit, "get_redis", lambda: redis)

    with pytest.raises(HTTPException) as error:
        rate_limit.check_limit("processing", [("user", 1)], window=15)

    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "15"
    assert rate_limit._counts == {}


def test_shared_limit_failure_uses_local_limit_and_resets_after_window(monkeypatch):
    redis = Mock()
    redis.eval.side_effect = OSError("Redis unavailable")
    monkeypatch.setattr(rate_limit, "get_redis", lambda: redis)
    clock = [100.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock[0])

    rate_limit.check_limit("processing", [("user", 1)], window=10)
    with pytest.raises(HTTPException) as error:
        rate_limit.check_limit("processing", [("user", 1)], window=10)
    assert error.value.status_code == 429

    clock[0] += 10
    rate_limit.check_limit("processing", [("user", 1)], window=10)
    assert len(rate_limit._counts) == 1


@pytest.mark.parametrize("identity", [{}, {"sub": "user"}, {"organization_id": "org"}])
def test_processing_requires_both_user_and_organization(identity, monkeypatch):
    check = Mock()
    monkeypatch.setattr(rate_limit, "check_limit", check)
    with pytest.raises(HTTPException) as error:
        rate_limit.limit_processing(identity)
    assert error.value.status_code == 403
    check.assert_not_called()


def test_processing_uses_user_and_organization_quotas(monkeypatch):
    check = Mock()
    monkeypatch.setattr(rate_limit, "check_limit", check)
    rate_limit.limit_processing({"sub": "user-a", "organization_id": "org-a"})
    check.assert_called_once_with("processing", [("user:user-a", 120), ("org:org-a", 600)])
