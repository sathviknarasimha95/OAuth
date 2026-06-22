from fastapi import APIRouter, Depends, Header, HTTPException, status

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import Workflow, WorkflowRun

router = APIRouter()


def _scope_check(scopes: list[str]):
    """FastAPI dependency factory: resolves the JWKS-backed verifier via DI
    (so test overrides apply), then enforces the required scopes via
    internal_auth.auth_required."""

    async def _dep(
        authorization: str = Header(default=""),
        verifier=Depends(get_verifier),
    ):
        inner = auth_required(verifier, scopes=scopes)
        return await inner(authorization=authorization)

    return _dep


@router.get("/repos/{repo_id}/workflows", response_model=list[Workflow],
            dependencies=[Depends(_scope_check(["build:read"]))])
async def list_workflows(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_workflows(repo_id)


@router.get("/repos/{repo_id}/runs", response_model=list[WorkflowRun],
            dependencies=[Depends(_scope_check(["build:read"]))])
async def list_runs(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_runs(repo_id)


@router.post("/repos/{repo_id}/runs/{run_id}/rerun", status_code=204,
             dependencies=[Depends(_scope_check(["build:write"]))])
async def rerun_run(repo_id: int, run_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.rerun(repo_id, run_id)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None


@router.post("/repos/{repo_id}/runs/{run_id}/cancel", status_code=204,
             dependencies=[Depends(_scope_check(["build:write"]))])
async def cancel_run(repo_id: int, run_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.cancel(repo_id, run_id)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None
