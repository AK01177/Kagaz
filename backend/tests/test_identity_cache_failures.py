"""Identity caching must degrade safely when Redis fails or has invalid data."""
from unittest.mock import Mock

from services import identity_cache


def test_invalid_cached_identity_is_treated_as_a_cache_miss(monkeypatch):
    redis = Mock()
    redis.get.return_value = b"not valid json"
    monkeypatch.setattr(identity_cache, "get_redis", lambda: redis)

    assert identity_cache.get_cached_identity("identity-key") is None


def test_redis_write_failure_does_not_interrupt_identity_resolution(monkeypatch):
    redis = Mock()
    redis.setex.side_effect = ConnectionError("Redis unavailable")
    monkeypatch.setattr(identity_cache, "get_redis", lambda: redis)

    identity_cache.cache_identity("identity-key", {"role": "REVIEWER"})

    redis.setex.assert_called_once()


def test_missing_cache_key_never_accesses_redis(monkeypatch):
    redis = Mock()
    monkeypatch.setattr(identity_cache, "get_redis", redis)

    assert identity_cache.get_cached_identity(None) is None
    identity_cache.cache_identity(None, {"role": "REVIEWER"})

    redis.assert_not_called()


def test_cache_invalidation_failure_does_not_interrupt_database_commit(monkeypatch):
    redis = Mock()
    redis.set.side_effect = ConnectionError("Redis unavailable")
    monkeypatch.setattr(identity_cache, "get_redis", lambda: redis)

    identity_cache.forget_all_identities()

    redis.set.assert_called_once()
