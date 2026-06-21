"""JWKS-backed RS256 JWT verifier used by domain services.

Two modes:
  - `static_public_pem=...` — verify against a hard-coded PEM (used in unit tests).
  - `jwks_url=...`          — fetch + cache JWKS from the BFF (used at runtime).
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import httpx
from authlib.jose import JsonWebKey, jwt
from authlib.jose.errors import JoseError

from .models import Principal


class JwtVerifyError(Exception):
    """Raised for any verification failure — invalid signature, expired, wrong audience, etc."""


@dataclass
class _JwksCache:
    jwks: dict | None = None
    expires_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class JwtVerifier:
    def __init__(
        self,
        *,
        expected_aud: str,
        expected_iss: str = "bff",
        jwks_url: str | None = None,
        static_public_pem: bytes | None = None,
        jwks_ttl_seconds: int = 300,
        http_client: httpx.AsyncClient | None = None,
    ):
        if (jwks_url is None) == (static_public_pem is None):
            raise ValueError("Provide exactly one of jwks_url or static_public_pem")
        self.expected_aud = expected_aud
        self.expected_iss = expected_iss
        self.jwks_url = jwks_url
        self.static_public_pem = static_public_pem
        self.jwks_ttl = jwks_ttl_seconds
        self._http = http_client or httpx.AsyncClient(timeout=5.0)
        self._cache = _JwksCache()

    async def verify(self, token: str) -> Principal:
        key = await self._key_for(token)
        try:
            claims = jwt.decode(token, key)
            claims.validate(now=int(time.time()), leeway=5)
        except JoseError as e:
            msg = str(e).lower()
            if "expired" in msg:
                raise JwtVerifyError("token expired") from e
            raise JwtVerifyError(f"invalid token: {e}") from e

        if claims.get("iss") != self.expected_iss:
            raise JwtVerifyError(f"unexpected issuer: {claims.get('iss')!r}")
        if claims.get("aud") != self.expected_aud:
            raise JwtVerifyError(f"unexpected audience: {claims.get('aud')!r}")

        return Principal(
            sub=claims["sub"],
            roles=list(claims.get("roles", [])),
            scopes=list(claims.get("scopes", [])),
            session_id=claims["session_id"],
            request_id=claims["request_id"],
        )

    async def _key_for(self, token: str):
        if self.static_public_pem is not None:
            return self.static_public_pem
        jwks = await self._get_jwks()
        return JsonWebKey.import_key_set(jwks)

    async def _get_jwks(self) -> dict:
        async with self._cache.lock:
            now = time.time()
            if self._cache.jwks and self._cache.expires_at > now:
                return self._cache.jwks
            resp = await self._http.get(self.jwks_url)
            resp.raise_for_status()
            self._cache.jwks = resp.json()
            self._cache.expires_at = now + self.jwks_ttl
            return self._cache.jwks
