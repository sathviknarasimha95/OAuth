from __future__ import annotations

import httpx

from .config import settings
from .models import Workflow, WorkflowRun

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

    async def _repo_full_name(self, repo_id: int) -> str:
        r = await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())
        r.raise_for_status()
        return r.json()["full_name"]

    async def list_workflows(self, repo_id: int) -> list[Workflow]:
        full = await self._repo_full_name(repo_id)
        r = await self._http.get(f"{_API}/repos/{full}/actions/workflows", headers=self._headers())
        r.raise_for_status()
        return [Workflow(**{k: w[k] for k in ("id", "name", "path", "state")})
                for w in r.json().get("workflows", [])]

    async def list_runs(self, repo_id: int) -> list[WorkflowRun]:
        full = await self._repo_full_name(repo_id)
        r = await self._http.get(f"{_API}/repos/{full}/actions/runs?per_page=20", headers=self._headers())
        r.raise_for_status()
        return [WorkflowRun(
            id=run["id"], name=run.get("name") or run["display_title"],
            status=run["status"], conclusion=run.get("conclusion"),
            created_at=run["created_at"],
            actor_login=(run.get("triggering_actor") or {}).get("login", "unknown"),
        ) for run in r.json().get("workflow_runs", [])]

    async def rerun(self, repo_id: int, run_id: int) -> None:
        full = await self._repo_full_name(repo_id)
        r = await self._http.post(f"{_API}/repos/{full}/actions/runs/{run_id}/rerun", headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"rerun failed: {r.status_code} {r.text}")

    async def cancel(self, repo_id: int, run_id: int) -> None:
        full = await self._repo_full_name(repo_id)
        r = await self._http.post(f"{_API}/repos/{full}/actions/runs/{run_id}/cancel", headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"cancel failed: {r.status_code} {r.text}")
