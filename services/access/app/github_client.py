from __future__ import annotations

import httpx

from .config import settings
from .models import Collaborator, OrgMember, Team

_API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, installation_token: str, http: httpx.AsyncClient | None = None):
        self._token = installation_token
        self._http = http or httpx.AsyncClient(timeout=15.0)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def list_members(self) -> list[OrgMember]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/members", headers=self._headers())
        r.raise_for_status()
        return [OrgMember(id=m["id"], login=m["login"], type=m["type"]) for m in r.json()]

    async def list_teams(self) -> list[Team]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/teams", headers=self._headers())
        r.raise_for_status()
        return [Team(id=t["id"], slug=t["slug"], name=t["name"]) for t in r.json()]

    async def add_member_to_team(self, team_id: int, username: str) -> None:
        url = f"{_API}/organizations/{settings.target_org}/team/{team_id}/memberships/{username}"
        r = await self._http.put(url, headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"add failed: {r.status_code} {r.text}")

    async def remove_member_from_team(self, team_id: int, username: str) -> None:
        url = f"{_API}/organizations/{settings.target_org}/team/{team_id}/memberships/{username}"
        r = await self._http.delete(url, headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"remove failed: {r.status_code} {r.text}")

    async def list_collaborators(self, repo_id: int) -> list[Collaborator]:
        full = (await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())).json()["full_name"]
        r = await self._http.get(f"{_API}/repos/{full}/collaborators", headers=self._headers())
        r.raise_for_status()
        out = []
        for c in r.json():
            perms = c.get("permissions", {})
            if perms.get("admin"):
                role = "admin"
            elif perms.get("maintain"):
                role = "maintain"
            elif perms.get("push"):
                role = "push"
            elif perms.get("triage"):
                role = "triage"
            else:
                role = "pull"
            out.append(Collaborator(id=c["id"], login=c["login"], permission=role))
        return out
