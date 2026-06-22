from __future__ import annotations

import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from ..auth.installation_token import InstallationTokenStore
from ..auth.internal_jwt import InternalJwtMinter
from ..config import settings
from ..db import AuditEvent
from ..deps import get_installation_token_store, get_jwt_minter, get_session_store
from ..models import SessionData
from ..redis_client import SessionStore

router = APIRouter()

_TARGETS = {
    "repos":  ("repo:",   settings.repo_service_url,   "repo-service"),
    "builds": ("build:",  settings.build_service_url,  "build-service"),
    "access": ("access:", settings.access_service_url, "access-service"),
}

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


async def _require_session(request: Request, store: SessionStore) -> SessionData:
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "no session")
    sess = await store.get(sid)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired")
    return sess


@router.api_route("/api/{target}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(
    target: str,
    path: str,
    request: Request,
    store: SessionStore = Depends(get_session_store),
    minter: InternalJwtMinter = Depends(get_jwt_minter),
    inst_store: "InstallationTokenStore" = Depends(get_installation_token_store),
):
    if target not in _TARGETS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown target")
    scope_prefix, base_url, audience = _TARGETS[target]

    sess = await _require_session(request, store)

    if not any(s.startswith(scope_prefix) for s in sess.scopes):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"missing scopes for {target}")

    rid = uuid.uuid4()
    token = minter.mint(
        sub=sess.user_login, aud=audience,
        roles=sess.roles, scopes=sess.scopes,
        session_id=request.cookies.get(settings.session_cookie_name, ""),
        request_id=str(rid),
        ttl_seconds=300,
    )

    inst = await inst_store.get_token()

    url = f"{base_url}/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Request-Id": str(rid),
        "X-Installation-Token": inst.token,
        "Accept": "application/json",
    }
    body = await request.body()

    async with httpx.AsyncClient(timeout=15.0) as h:
        resp = await h.request(
            request.method, url, params=request.query_params, headers=headers, content=body,
        )

    if request.method in _WRITE_METHODS:
        from ..main import db  # local import to avoid circular
        await db.write_audit(AuditEvent(
            request_id=rid, user_login=sess.user_login,
            action=f"{target}.{request.method.lower()}",
            resource=path,
            result="success" if resp.status_code < 400 else "error",
            metadata={"status_code": resp.status_code},
        ))

    return Response(
        content=resp.content,
        status_code=resp.status_code,
        headers={k: v for k, v in resp.headers.items() if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}},
        media_type=resp.headers.get("content-type"),
    )
