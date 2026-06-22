from __future__ import annotations

import httpx

from .config import settings
from .models import RepoSummary, RepoDetail, CreateRepoRequest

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

    async def list_repos(self) -> list[RepoSummary]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/repos", headers=self._headers())
        r.raise_for_status()
        return [RepoSummary(**self._trim(item)) for item in r.json()]

    async def get_repo(self, repo_id: int) -> RepoDetail:
        r = await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())
        r.raise_for_status()
        return RepoDetail(**self._trim(r.json()))

    async def create_repo(self, req: CreateRepoRequest) -> RepoDetail:
        r = await self._http.post(
            f"{_API}/orgs/{settings.target_org}/repos",
            json={"name": req.name, "description": req.description, "private": req.private},
            headers=self._headers(),
        )
        if r.status_code >= 400:
            raise GitHubError(f"create failed: {r.status_code} {r.text}")
        return RepoDetail(**self._trim(r.json()))

    async def archive_repo(self, repo_id: int) -> None:
        detail = await self.get_repo(repo_id)
        owner, name = detail.full_name.split("/", 1)
        r = await self._http.patch(
            f"{_API}/repos/{owner}/{name}",
            json={"archived": True},
            headers=self._headers(),
        )
        if r.status_code >= 400:
            raise GitHubError(f"archive failed: {r.status_code} {r.text}")

    @staticmethod
    def _trim(item: dict) -> dict:
        return {
            "id": item["id"], "name": item["name"], "full_name": item["full_name"],
            "private": item["private"], "default_branch": item.get("default_branch", "main"),
            "archived": item.get("archived", False),
            "description": item.get("description"),
            "html_url": item.get("html_url", ""),
        }
