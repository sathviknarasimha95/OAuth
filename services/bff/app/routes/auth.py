from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from ..auth.pkce import generate_pkce_pair
from ..config import settings
from ..deps import get_session_store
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
