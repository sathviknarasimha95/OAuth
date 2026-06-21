from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from ..models import GithubTokens

_TOKEN_URL = "https://github.com/login/oauth/access_token"


class GitHubOAuthClient:
    def __init__(self, *, client_id: str, client_secret: str, http: httpx.AsyncClient | None = None):
        self._cid = client_id
        self._csec = client_secret
        self._http = http or httpx.AsyncClient(timeout=10.0)

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> GithubTokens:
        return await self._post({
            "client_id": self._cid,
            "client_secret": self._csec,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })

    async def refresh(self, *, refresh_token: str) -> GithubTokens:
        return await self._post({
            "client_id": self._cid,
            "client_secret": self._csec,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        })

    async def _post(self, data: dict) -> GithubTokens:
        r = await self._http.post(_TOKEN_URL, data=data, headers={"Accept": "application/json"})
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"github oauth error: {body['error']}: {body.get('error_description')}")
        now = datetime.now(timezone.utc)
        return GithubTokens(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token"),
            expires_at=now + timedelta(seconds=int(body.get("expires_in", 28800))),
            refresh_token_expires_at=(
                now + timedelta(seconds=int(body["refresh_token_expires_in"]))
                if "refresh_token_expires_in" in body else None
            ),
        )
