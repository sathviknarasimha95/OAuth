import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient
from app.models import CreateRepoRequest


@pytest.mark.asyncio
@respx.mock
async def test_list_repos_trims_response():
    respx.get("https://api.github.com/orgs/acme/repos").mock(
        return_value=Response(200, json=[
            {"id": 1, "name": "demo", "full_name": "acme/demo", "private": False,
             "default_branch": "main", "archived": False, "description": None, "html_url": "x",
             "extra_field": "ignored"},
        ])
    )

    gh = GitHubClient("token")
    result = await gh.list_repos()

    assert len(result) == 1
    assert result[0].name == "demo"


@pytest.mark.asyncio
@respx.mock
async def test_create_repo_posts_payload():
    route = respx.post("https://api.github.com/orgs/acme/repos").mock(
        return_value=Response(201, json={
            "id": 2, "name": "new", "full_name": "acme/new", "private": True,
            "default_branch": "main", "archived": False, "description": "x", "html_url": "u",
        })
    )

    gh = GitHubClient("token")
    await gh.create_repo(CreateRepoRequest(name="new", private=True))

    assert route.calls.last.request.read() == b'{"name":"new","description":null,"private":true}'
