import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient


@pytest.mark.asyncio
@respx.mock
async def test_list_members_trims_response():
    respx.get("https://api.github.com/orgs/acme/members").mock(
        return_value=Response(200, json=[
            {"id": 1, "login": "alice", "type": "User", "ignored": "x"},
        ]))
    gh = GitHubClient("t")
    result = await gh.list_members()
    assert len(result) == 1 and result[0].login == "alice"


@pytest.mark.asyncio
@respx.mock
async def test_add_member_calls_put():
    route = respx.put("https://api.github.com/organizations/acme/team/5/memberships/alice").mock(
        return_value=Response(200, json={}))
    gh = GitHubClient("t")
    await gh.add_member_to_team(5, "alice")
    assert route.calls.call_count == 1
