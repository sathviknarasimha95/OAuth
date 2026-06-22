import asyncio
from datetime import datetime, timedelta, timezone

import fakeredis.aioredis
import pytest
import respx
from httpx import Response

from app.deps import get_session_store
from app.main import app
from app.models import GithubTokens, SessionData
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


def _seed_session(fake_store, *, scopes):
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=scopes,
        tokens=GithubTokens(access_token="ghu", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    return asyncio.run(fake_store.create(sess))


class _StubInstStore:
    async def get_token(self):
        from datetime import datetime, timedelta, timezone

        from app.auth.installation_token import InstallationToken
        return InstallationToken(token="ghs_stub", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))


@pytest.fixture(autouse=True)
def _stub_inst_store(client):
    from app.deps import get_installation_token_store
    client.app.dependency_overrides[get_installation_token_store] = lambda: _StubInstStore()
    yield


@respx.mock
def test_proxy_repos_get_forwards_with_internal_jwt(client, fake_store):
    sid = _seed_session(fake_store, scopes=["repo:read"])

    route = respx.get("http://repo-service:8081/repos").mock(
        return_value=Response(200, json=[{"id": 1, "name": "demo"}])
    )

    r = client.get("/api/repos/repos", cookies={"sid": sid})

    assert r.status_code == 200
    assert r.json() == [{"id": 1, "name": "demo"}]
    fwd = route.calls.last.request.headers
    assert fwd.get("authorization", "").startswith("Bearer ")
    assert fwd.get("x-installation-token") == "ghs_stub"


def test_proxy_without_session_returns_401(client):
    r = client.get("/api/repos/repos")
    assert r.status_code == 401


def test_proxy_without_scope_returns_403_locally(client, fake_store):
    sid = _seed_session(fake_store, scopes=["access:read"])
    r = client.get("/api/repos/repos", cookies={"sid": sid})
    assert r.status_code == 403
