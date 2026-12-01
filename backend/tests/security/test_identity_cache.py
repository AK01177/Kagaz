"""The cached role lookup must be used, and must never outlive a change made through the app."""
import fakeredis
import pytest

from app.models.membership import Membership, MembershipRole
from services import identity_cache

ME = "/api/auth/me"


@pytest.fixture
def redis_client(monkeypatch):
    client = fakeredis.FakeRedis()
    monkeypatch.setattr(identity_cache, "get_redis", lambda: client)
    return client


def _role(client, headers):
    response = client.get(ME, headers=headers)
    return response.status_code, response.json().get("role")


def _change_behind_the_apps_back(db_session, membership_id, role):
    """A bulk update does not pass through the session, like an edit made directly in the database."""
    db_session.query(Membership).filter(Membership.id == membership_id).update(
        {"role": role}, synchronize_session=False)
    db_session.commit()


def test_second_request_is_answered_from_the_cache(client, security_world, db_session, redis_client):
    headers = security_world.headers_for(security_world.submitter_a1)
    assert _role(client, headers) == (200, "SUBMITTER")

    _change_behind_the_apps_back(db_session, "mem_sub_a1", MembershipRole.REVIEWER)

    assert _role(client, headers) == (200, "SUBMITTER")
    ttls = [redis_client.ttl(key) for key in redis_client.keys("kagaz:identity:*:*")]
    assert ttls
    assert all(0 < ttl <= identity_cache.IDENTITY_TTL_SECONDS for ttl in ttls)


@pytest.mark.parametrize("change, expected", [
    ({"role": "REVIEWER"}, (200, "REVIEWER")),
    ({"is_active": False}, (403, None)),
])
def test_admin_change_applies_on_the_next_request(client, security_world, redis_client, change, expected):
    world = security_world
    member = world.headers_for(world.submitter_a1)
    assert _role(client, member) == (200, "SUBMITTER")

    updated = client.put(f"/api/admin/users/{world.submitter_a1.id}",
                         headers=world.headers_for(world.admin_a), json=change)

    assert updated.status_code == 200
    assert _role(client, member) == expected


def test_refusals_are_not_cached(client, security_world, db_session, redis_client):
    headers = security_world.headers_for(security_world.inactive_member_a)
    assert client.get(ME, headers=headers).status_code == 403

    db_session.get(Membership, "mem_inact_m").is_active = True
    db_session.commit()

    assert _role(client, headers) == (200, "SUBMITTER")


def test_each_person_and_organization_is_cached_separately(client, security_world, redis_client):
    world = security_world
    first = world.headers_for(world.multi_user, world.org_alpha.id)
    second = world.headers_for(world.multi_user, world.org_beta.id)
    for _ in range(2):
        assert _role(client, first) == (200, "SUBMITTER")
        assert _role(client, second) == (200, "REVIEWER")
        assert _role(client, world.headers_for(world.reviewer_a)) == (200, "REVIEWER")
    outsider = world.headers_for(world.submitter_a1, world.org_beta.id)
    assert client.get(ME, headers=outsider).status_code == 403


def test_a_rolled_back_change_keeps_the_cache(security_world, db_session, redis_client):
    identity_cache.identity_key("someone", None)
    before = redis_client.get("kagaz:identity:version")

    db_session.get(Membership, "mem_sub_a1").is_active = False
    db_session.flush()
    db_session.rollback()

    assert redis_client.get("kagaz:identity:version") == before


def test_requests_work_when_redis_is_down(client, security_world, monkeypatch):
    def broken():
        raise ConnectionError("down")

    monkeypatch.setattr(identity_cache, "get_redis", broken)
    world = security_world
    assert _role(client, world.headers_for(world.submitter_a1)) == (200, "SUBMITTER")
    changed = client.put(f"/api/admin/users/{world.submitter_a1.id}",
                         headers=world.headers_for(world.admin_a), json={"role": "REVIEWER"})
    assert changed.status_code == 200
