from fastapi import APIRouter, Depends, Header, HTTPException, status

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import Collaborator, OrgMember, Team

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


@router.get("/org/members", response_model=list[OrgMember],
            dependencies=[Depends(_scope_check(["access:read"]))])
async def list_members(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_members()


@router.get("/org/teams", response_model=list[Team],
            dependencies=[Depends(_scope_check(["access:read"]))])
async def list_teams(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_teams()


@router.put("/teams/{team_id}/members/{username}", status_code=204,
            dependencies=[Depends(_scope_check(["access:write"]))])
async def add_member(team_id: int, username: str, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.add_member_to_team(team_id, username)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None


@router.delete("/teams/{team_id}/members/{username}", status_code=204,
               dependencies=[Depends(_scope_check(["access:write"]))])
async def remove_member(team_id: int, username: str, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.remove_member_from_team(team_id, username)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None


@router.get("/repos/{repo_id}/collaborators", response_model=list[Collaborator],
            dependencies=[Depends(_scope_check(["access:read"]))])
async def list_collaborators(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_collaborators(repo_id)
