import pytest
import respx
from httpx import Response

from app.auth.github_oauth import GitHubOAuthClient


@pytest.mark.asyncio
@respx.mock
async def test_exchange_code_for_tokens_parses_response():
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_1234",
            "refresh_token": "ghr_5678",
            "expires_in": 28800,
            "refresh_token_expires_in": 15897600,
            "token_type": "bearer",
        })
    )

    client = GitHubOAuthClient(client_id="cid", client_secret="csec")
    tokens = await client.exchange_code(code="abc", verifier="v", redirect_uri="http://localhost/cb")

    assert tokens.access_token == "ghu_1234"
    assert tokens.refresh_token == "ghr_5678"
    assert tokens.expires_at is not None


@pytest.mark.asyncio
@respx.mock
async def test_refresh_token_request():
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_new", "refresh_token": "ghr_new",
            "expires_in": 28800, "refresh_token_expires_in": 15897600, "token_type": "bearer",
        })
    )

    client = GitHubOAuthClient(client_id="cid", client_secret="csec")
    tokens = await client.refresh(refresh_token="ghr_old")

    assert tokens.access_token == "ghu_new"
