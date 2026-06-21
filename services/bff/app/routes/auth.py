from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse

from ..auth.github_oauth import GitHubOAuthClient
from ..auth.pkce import generate_pkce_pair
from ..auth.role_mapping import map_teams_to_role
from ..config import settings
from ..deps import get_session_store
from ..models import Me, SessionData
from ..redis_client import SessionStore

router = APIRouter()


@router.get("/login")
async def login(store: SessionStore = Depends(get_session_store)):
    pair = generate_pkce_pair()
    state = pair.verifier[:32]  # opaque CSRF token — different from verifier in real life; ok for POC
    tmp = await store.put_pkce(verifier=pair.verifier, state=state)

    params = {
        "client_id": settings.github_client_id or "DEV-CLIENT-ID",
        "redirect_uri": f"{settings.public_origin}/auth/callback",
        "response_type": "code",
        "state": state,
        "code_challenge": pair.challenge,
        "code_challenge_method": pair.method,
    }
    redirect = RedirectResponse(
        url=f"https://github.com/login/oauth/authorize?{urlencode(params)}",
        status_code=307,
    )
    # Hand the tmp PKCE handle back via short-lived cookie so we can pop it on the callback.
    redirect.set_cookie("pkce_tmp", tmp, max_age=600, httponly=True, samesite="lax")
    return redirect


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str,
    state: str,
    store: SessionStore = Depends(get_session_store),
):
    tmp = request.cookies.get("pkce_tmp")
    if not tmp:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing pkce cookie")
    pkce = await store.pop_pkce(tmp)
    if pkce is None or pkce["state"] != state:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid state")

    oauth = GitHubOAuthClient(client_id=settings.github_client_id, client_secret=settings.github_client_secret)
    tokens = await oauth.exchange_code(
        code=code, verifier=pkce["verifier"],
        redirect_uri=f"{settings.public_origin}/auth/callback",
    )

    # Fetch identity + teams using the freshly obtained user token.
    async with httpx.AsyncClient(timeout=10.0, headers={
        "Authorization": f"Bearer {tokens.access_token}",
        "Accept": "application/vnd.github+json",
    }) as gh:
        u = (await gh.get("https://api.github.com/user")).json()
        teams_resp = (await gh.get("https://api.github.com/user/teams")).json()
    team_slugs = [t["slug"] for t in teams_resp]

    role, scopes = map_teams_to_role(team_slugs)

    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login=u["login"], user_id=u["id"],
        roles=[role], scopes=scopes,
        tokens=tokens, created_at=now, expires_at=tokens.expires_at,
    )
    sid = await store.create(sess)

    resp = RedirectResponse(url="/", status_code=307)
    cookie_kwargs: dict = {"httponly": True, "samesite": "lax", "max_age": settings.session_ttl_seconds}
    if settings.env == "prod":
        cookie_kwargs["secure"] = True
    resp.set_cookie(settings.session_cookie_name, sid, **cookie_kwargs)
    resp.delete_cookie("pkce_tmp")
    return resp


@router.get("/me", response_model=Me)
async def me(request: Request, store: SessionStore = Depends(get_session_store)):
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "no session")
    sess = await store.get(sid)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired")
    return Me(login=sess.user_login, roles=sess.roles, scopes=sess.scopes)


@router.post("/logout")
async def logout(request: Request, store: SessionStore = Depends(get_session_store)):
    sid = request.cookies.get(settings.session_cookie_name)
    if sid:
        await store.delete(sid)
    resp = {"ok": True}
    return resp
