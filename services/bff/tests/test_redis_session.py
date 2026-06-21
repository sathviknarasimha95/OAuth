from datetime import datetime, timedelta

import fakeredis.aioredis
import pytest

from app.redis_client import SessionStore
from app.models import SessionData, GithubTokens


@pytest.fixture
async def store():
    r = fakeredis.aioredis.FakeRedis(decode_responses=False)
    return SessionStore(r, ttl_seconds=3600)


def _session(login="alice") -> SessionData:
    now = datetime.utcnow()
    return SessionData(
        user_login=login, user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )


@pytest.mark.asyncio
async def test_create_and_get_session(store):
    sid = await store.create(_session())
    fetched = await store.get(sid)
    assert fetched is not None
    assert fetched.user_login == "alice"


@pytest.mark.asyncio
async def test_get_returns_none_for_missing(store):
    assert await store.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_delete_session(store):
    sid = await store.create(_session())
    await store.delete(sid)
    assert await store.get(sid) is None


@pytest.mark.asyncio
async def test_pkce_round_trip(store):
    tmp = await store.put_pkce(verifier="vvv", state="sss")
    assert await store.pop_pkce(tmp) == {"verifier": "vvv", "state": "sss"}
    # second pop returns None — single-use
    assert await store.pop_pkce(tmp) is None
