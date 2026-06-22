from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

import httpx
import redis.asyncio as aioredis
from pydantic import BaseModel

_CACHE_KEY = "installation_token"


class _Signer(Protocol):
    def sign(self) -> str: ...


class InstallationToken(BaseModel):
    token: str
    expires_at: datetime


class InstallationTokenStore:
    def __init__(
        self,
        *,
        redis: aioredis.Redis,
        signer: _Signer,
        installation_id: str,
        http: httpx.AsyncClient | None = None,
    ):
        self._r = redis
        self._signer = signer
        self._installation_id = installation_id
        self._http = http or httpx.AsyncClient(timeout=10.0)

    async def get_token(self) -> InstallationToken:
        raw = await self._r.get(_CACHE_KEY)
        if raw:
            tok = InstallationToken.model_validate_json(raw)
            if tok.expires_at > datetime.now(timezone.utc):
                return tok

        tok = await self._mint()
        ttl = int((tok.expires_at - datetime.now(timezone.utc)).total_seconds()) - 60
        await self._r.set(_CACHE_KEY, tok.model_dump_json(), ex=max(ttl, 60))
        return tok

    async def _mint(self) -> InstallationToken:
        url = f"https://api.github.com/app/installations/{self._installation_id}/access_tokens"
        r = await self._http.post(url, headers={
            "Authorization": f"Bearer {self._signer.sign()}",
            "Accept": "application/vnd.github+json",
        })
        r.raise_for_status()
        body = r.json()
        return InstallationToken(
            token=body["token"],
            expires_at=datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00")),
        )
