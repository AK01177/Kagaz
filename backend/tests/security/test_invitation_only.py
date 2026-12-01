"""Organizations are invitation only: nobody can browse them or add themselves."""


def test_organization_names_are_not_public(client, security_world):
    response = client.get("/api/auth/organizations")

    assert response.status_code in (404, 405)
    assert security_world.org_alpha.name not in response.text


def test_a_user_cannot_add_themselves_to_an_organization(client, security_world):
    world = security_world
    outsider = world.headers_for(world.submitter_b)  # a member of Beta only

    joined = client.post("/api/auth/memberships/join", headers=outsider,
                         json={"organization_id": world.org_alpha.id})
    policies = client.get("/api/policies", headers={**outsider, "X-Organization-Id": world.org_alpha.id})

    assert joined.status_code in (404, 405)
    assert policies.status_code == 403


def test_an_admin_can_still_add_a_member(client, security_world):
    world = security_world
    added = client.post("/api/admin/users", headers=world.headers_for(world.admin_a),
                        json={"email": world.submitter_b.email, "role": "SUBMITTER"})
    assert added.status_code == 201

    profile = client.get("/api/auth/me", headers=world.headers_for(world.submitter_b, world.org_alpha.id))

    assert profile.status_code == 200
    assert profile.json()["organization_id"] == world.org_alpha.id
