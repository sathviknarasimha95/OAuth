"""Maps GitHub team membership → (internal role, scope list).

Precedence: first matching team wins, in this order:
  platform-admins > devops > developers > (anyone else → viewer)
"""
from __future__ import annotations

_ROLE_TABLE: list[tuple[str, str, list[str]]] = [
    ("platform-admins", "access-admin",
     ["repo:read", "repo:write", "build:read", "build:write", "access:read", "access:write"]),
    ("devops",          "build-operator",
     ["repo:read", "build:read", "build:write"]),
    ("developers",      "developer",
     ["repo:read", "build:read"]),
]

_DEFAULT_ROLE = ("viewer", ["repo:read"])


def map_teams_to_role(team_slugs: list[str]) -> tuple[str, list[str]]:
    for team, role, scopes in _ROLE_TABLE:
        if team in team_slugs:
            return role, scopes
    role, scopes = _DEFAULT_ROLE
    return role, scopes
