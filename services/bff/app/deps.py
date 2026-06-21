from __future__ import annotations

import redis.asyncio as aioredis
from fastapi import Request

from .config import settings
from .redis_client import SessionStore


_redis: aioredis.Redis | None = None
_store: SessionStore | None = None


def get_session_store() -> SessionStore:
    global _redis, _store
    if _store is None:
        _redis = aioredis.from_url(settings.redis_url, decode_responses=False)
        _store = SessionStore(_redis, ttl_seconds=settings.session_ttl_seconds)
    return _store


async def get_current_session(request: Request, store: SessionStore = None):
    """FastAPI dep: returns the SessionData if a valid session cookie is present, else None."""
    store = store or get_session_store()
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        return None
    return await store.get(sid)
