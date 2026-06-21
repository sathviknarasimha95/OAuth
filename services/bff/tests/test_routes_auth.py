from urllib.parse import parse_qs, urlparse

import fakeredis.aioredis
import pytest

from app.deps import get_session_store
from app.main import app
from app.redis_client import SessionStore


@pytest.fixture
def fake_store():
    r = fakeredis.aioredis.FakeRedis(decode_responses=False)
    return SessionStore(r, ttl_seconds=3600)


@pytest.fixture
def client(fake_store):
    from fastapi.testclient import TestClient
    app.dependency_overrides[get_session_store] = lambda: fake_store
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_login_redirects_to_github_with_pkce(client):
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 307
    loc = r.headers["location"]
    parsed = urlparse(loc)
    assert parsed.netloc == "github.com"
    assert parsed.path == "/login/oauth/authorize"
    q = parse_qs(parsed.query)
    assert q["response_type"] == ["code"]
    assert q["code_challenge_method"] == ["S256"]
    assert "state" in q
    assert "code_challenge" in q


import respx
from httpx import Response


@respx.mock
def test_auth_callback_creates_session(client, fake_store):
    # Pre-seed PKCE so the callback can pop it.
    # Plan deviation: `asyncio.get_event_loop().run_until_complete(...)` is
    # deprecated and fails under pytest-asyncio auto-mode once another async
    # test has closed the loop. Use `asyncio.run(...)` (creates a fresh loop)
    # to seed the fake store synchronously from this sync test.
    import asyncio
    tmp = asyncio.run(fake_store.put_pkce(verifier="vvv", state="sss"))

    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_x", "refresh_token": "ghr_x",
            "expires_in": 28800, "refresh_token_expires_in": 15897600,
            "token_type": "bearer",
        })
    )
    respx.get("https://api.github.com/user").mock(
        return_value=Response(200, json={"login": "alice", "id": 42})
    )
    respx.get("https://api.github.com/user/teams").mock(
        return_value=Response(200, json=[
            {"slug": "developers", "organization": {"login": "acme"}}
        ])
    )

    r = client.get(
        "/auth/callback?code=abc&state=sss",
        cookies={"pkce_tmp": tmp},
        follow_redirects=False,
    )

    assert r.status_code == 307
    assert r.headers["location"] == "/"
    assert "sid" in r.cookies  # session cookie set


def test_me_returns_401_without_session(client):
    r = client.get("/me")
    assert r.status_code == 401


def test_me_returns_identity_with_session(client, fake_store):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.models import GithubTokens, SessionData
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    sid = asyncio.run(fake_store.create(sess))

    r = client.get("/me", cookies={"sid": sid})

    assert r.status_code == 200
    assert r.json() == {"login": "alice", "roles": ["developer"], "scopes": ["repo:read"]}


def test_logout_clears_session_and_cookie(client, fake_store):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.models import GithubTokens, SessionData
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    sid = asyncio.run(fake_store.create(sess))

    r = client.post("/logout", cookies={"sid": sid})

    assert r.status_code == 200
    assert asyncio.run(fake_store.get(sid)) is None
