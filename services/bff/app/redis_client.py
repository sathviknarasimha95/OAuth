from __future__ import annotations

import json
import secrets

import redis.asyncio as aioredis

from .models import SessionData

_SESSION_PREFIX = "session:"
_PKCE_PREFIX = "pkce:"


class SessionStore:
    def __init__(self, redis: aioredis.Redis, ttl_seconds: int):
        self._r = redis
        self._ttl = ttl_seconds

    async def create(self, data: SessionData) -> str:
        sid = secrets.token_urlsafe(32)
        await self._r.set(_SESSION_PREFIX + sid, data.model_dump_json(), ex=self._ttl)
        return sid

    async def get(self, sid: str) -> SessionData | None:
        raw = await self._r.get(_SESSION_PREFIX + sid)
        if raw is None:
            return None
        return SessionData.model_validate_json(raw)

    async def update(self, sid: str, data: SessionData) -> None:
        await self._r.set(_SESSION_PREFIX + sid, data.model_dump_json(), ex=self._ttl)

    async def delete(self, sid: str) -> None:
        await self._r.delete(_SESSION_PREFIX + sid)

    async def put_pkce(self, *, verifier: str, state: str, ttl: int = 600) -> str:
        tmp = secrets.token_urlsafe(24)
        await self._r.set(_PKCE_PREFIX + tmp, json.dumps({"verifier": verifier, "state": state}), ex=ttl)
        return tmp

    async def pop_pkce(self, tmp: str) -> dict | None:
        raw = await self._r.get(_PKCE_PREFIX + tmp)
        if raw is None:
            return None
        await self._r.delete(_PKCE_PREFIX + tmp)
        return json.loads(raw)
