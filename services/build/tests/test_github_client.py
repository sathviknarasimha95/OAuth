import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient


@pytest.mark.asyncio
@respx.mock
async def test_list_workflows_trims_response():
    respx.get("https://api.github.com/repositories/1").mock(
        return_value=Response(200, json={"full_name": "acme/demo"}))
    respx.get("https://api.github.com/repos/acme/demo/actions/workflows").mock(
        return_value=Response(200, json={"workflows": [
            {"id": 99, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active", "ignored": True},
        ]})
    )
    gh = GitHubClient("t")
    result = await gh.list_workflows(1)
    assert len(result) == 1 and result[0].id == 99 and result[0].state == "active"


@pytest.mark.asyncio
@respx.mock
async def test_rerun_calls_correct_endpoint():
    respx.get("https://api.github.com/repositories/1").mock(
        return_value=Response(200, json={"full_name": "acme/demo"}))
    route = respx.post("https://api.github.com/repos/acme/demo/actions/runs/77/rerun").mock(
        return_value=Response(201))
    gh = GitHubClient("t")
    await gh.rerun(1, 77)
    assert route.calls.call_count == 1
