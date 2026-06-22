"""Periodically scans active sessions and refreshes GitHub user tokens 10 min before expiry.

Strategy (POC scope):
  - SCAN session:* keys every 60s
  - For each session whose access token expires in < 10 min and has a refresh token, refresh it
  - On refresh failure → delete the session (forces re-login on next request)
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from ..auth.github_oauth import GitHubOAuthClient
from ..models import SessionData
from ..redis_client import SessionStore

logger = logging.getLogger(__name__)


async def refresh_loop(
    store: SessionStore,
    oauth: GitHubOAuthClient,
    *,
    interval: int = 60,
    refresh_window: int = 600,
) -> None:
    while True:
        try:
            await _scan_once(store, oauth, refresh_window)
        except Exception:
            logger.exception("user token refresh scan failed")
        await asyncio.sleep(interval)


async def _scan_once(store: SessionStore, oauth: GitHubOAuthClient, refresh_window: int) -> None:
    now = datetime.now(timezone.utc)
    threshold = now + timedelta(seconds=refresh_window)
    async for key in store._r.scan_iter("session:*"):  # noqa: SLF001
        raw = await store._r.get(key)                  # noqa: SLF001
        if not raw:
            continue
        sess = SessionData.model_validate_json(raw)
        if sess.tokens.expires_at > threshold or not sess.tokens.refresh_token:
            continue
        try:
            new_tokens = await oauth.refresh(refresh_token=sess.tokens.refresh_token)
            sess.tokens = new_tokens
            sess.expires_at = new_tokens.expires_at
            await store._r.set(key, sess.model_dump_json(), ex=int((new_tokens.expires_at - now).total_seconds()))  # noqa: SLF001
            logger.info("refreshed user token", extra={"user": sess.user_login})
        except Exception:
            logger.exception("refresh failed; deleting session", extra={"user": sess.user_login})
            await store._r.delete(key)                # noqa: SLF001
