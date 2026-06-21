import pytest

from app.auth.role_mapping import map_teams_to_role


@pytest.mark.parametrize("teams,expected_role,expected_scopes", [
    (["platform-admins", "developers"], "access-admin",
     ["repo:read", "repo:write", "build:read", "build:write", "access:read", "access:write"]),
    (["devops"], "build-operator", ["repo:read", "build:read", "build:write"]),
    (["developers"], "developer", ["repo:read", "build:read"]),
    ([], "viewer", ["repo:read"]),
    (["unknown-team"], "viewer", ["repo:read"]),
])
def test_map_teams_to_role(teams, expected_role, expected_scopes):
    role, scopes = map_teams_to_role(teams)
    assert role == expected_role
    assert scopes == expected_scopes
