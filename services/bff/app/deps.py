from __future__ import annotations

import redis.asyncio as aioredis
from fastapi import Request

from .auth.app_jwt import AppJwtSigner
from .auth.installation_token import InstallationTokenStore
from .auth.internal_jwt import InternalJwtMinter
from .config import settings
from .redis_client import SessionStore


_redis: aioredis.Redis | None = None
_store: SessionStore | None = None
_minter: InternalJwtMinter | None = None
_inst_store: InstallationTokenStore | None = None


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


def get_jwt_minter() -> InternalJwtMinter:
    global _minter
    if _minter is None:
        _minter = InternalJwtMinter(
            private_pem_path=settings.internal_jwt_private_key_path,
            public_pem_path=settings.internal_jwt_public_key_path,
            kid_path=settings.internal_jwt_kid_path,
        )
    return _minter


def get_installation_token_store() -> InstallationTokenStore:
    global _inst_store, _redis
    if _inst_store is None:
        if _redis is None:
            _redis = aioredis.from_url(settings.redis_url, decode_responses=False)
        signer = AppJwtSigner(
            app_id=settings.github_app_id,
            private_key_path=settings.github_app_private_key_path,
        )
        _inst_store = InstallationTokenStore(
            redis=_redis,
            signer=signer,
            installation_id=settings.github_installation_id,
        )
    return _inst_store
