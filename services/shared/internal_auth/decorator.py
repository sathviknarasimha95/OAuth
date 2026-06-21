"""FastAPI dependency for verifying the internal JWT and enforcing required scopes."""
from __future__ import annotations

from fastapi import Header, HTTPException, status

from .jwt_verify import JwtVerifier, JwtVerifyError
from .models import Principal


def auth_required(verifier: JwtVerifier, *, scopes: list[str]):
    """Returns a FastAPI dependency. The dependency verifies the bearer token,
    enforces required scopes, and returns the Principal."""

    async def _dep(authorization: str = Header(default="")) -> Principal:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
        token = authorization.split(" ", 1)[1]
        try:
            principal = await verifier.verify(token)
        except JwtVerifyError as e:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)) from e

        missing = [s for s in scopes if s not in principal.scopes]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"missing scopes: {missing}",
            )
        return principal

    return _dep
