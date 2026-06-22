from fastapi import APIRouter, Depends

from ..auth.internal_jwt import InternalJwtMinter
from ..deps import get_jwt_minter

router = APIRouter()


@router.get("/.well-known/jwks.json")
def jwks(minter: InternalJwtMinter = Depends(get_jwt_minter)):
    return minter.jwks()
