from fastapi import Header, HTTPException, status

from internal_auth import JwtVerifier

from .config import settings
from .github_client import GitHubClient


_verifier: JwtVerifier | None = None


def get_verifier() -> JwtVerifier:
    global _verifier
    if _verifier is None:
        _verifier = JwtVerifier(jwks_url=settings.jwks_url, expected_aud=settings.audience)
    return _verifier


def get_github_client(x_installation_token: str = Header(default="")) -> GitHubClient:
    if not x_installation_token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing X-Installation-Token header")
    return GitHubClient(installation_token=x_installation_token)
