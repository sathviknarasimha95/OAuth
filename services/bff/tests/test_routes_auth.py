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
