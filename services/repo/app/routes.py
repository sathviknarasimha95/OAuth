from fastapi import APIRouter, Depends, Header, HTTPException, status

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import CreateRepoRequest, RepoDetail, RepoSummary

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


@router.get("/repos", response_model=list[RepoSummary],
            dependencies=[Depends(_scope_check(["repo:read"]))])
async def list_repos(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_repos()


@router.get("/repos/{repo_id}", response_model=RepoDetail,
            dependencies=[Depends(_scope_check(["repo:read"]))])
async def get_repo(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.get_repo(repo_id)


@router.post("/repos", response_model=RepoDetail, status_code=201,
             dependencies=[Depends(_scope_check(["repo:write"]))])
async def create_repo(req: CreateRepoRequest, gh: GitHubClient = Depends(get_github_client)):
    try:
        return await gh.create_repo(req)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.post("/repos/{repo_id}/archive", status_code=204,
             dependencies=[Depends(_scope_check(["repo:write"]))])
async def archive_repo(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.archive_repo(repo_id)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None
