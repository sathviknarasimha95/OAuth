from fastapi import APIRouter, Depends, HTTPException, Header, status

from internal_auth import JwtVerifier, JwtVerifyError

from ..auth.installation_token import InstallationTokenStore
from ..auth.internal_jwt import InternalJwtMinter
from ..deps import get_installation_token_store, get_jwt_minter

router = APIRouter()


def _bff_self_verifier(minter: InternalJwtMinter = Depends(get_jwt_minter)) -> JwtVerifier:
    """The internal endpoint is called BY domain services and authenticated against the BFF's OWN
    public key (audience='bff'). We construct a verifier from the in-process public PEM."""
    return JwtVerifier(static_public_pem=minter._public_pem, expected_aud="bff")  # noqa: SLF001


@router.post("/internal/installation-token")
async def installation_token(
    authorization: str = Header(default=""),
    verifier: JwtVerifier = Depends(_bff_self_verifier),
    store: InstallationTokenStore = Depends(get_installation_token_store),
):
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    try:
        principal = await verifier.verify(authorization.split(" ", 1)[1])
    except JwtVerifyError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from e
    if "internal:installation-token:read" not in principal.scopes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing scope")

    tok = await store.get_token()
    return {"token": tok.token, "expires_at": tok.expires_at.isoformat()}
