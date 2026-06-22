from __future__ import annotations

import time
from pathlib import Path

from authlib.jose import JsonWebKey, jwt


class InternalJwtMinter:
    def __init__(self, *, private_pem_path: Path, public_pem_path: Path, kid_path: Path):
        self._private_pem = Path(private_pem_path).read_bytes()
        self._public_pem = Path(public_pem_path).read_bytes()
        self._kid = Path(kid_path).read_text().strip()

    def mint(
        self,
        *,
        sub: str,
        aud: str,
        roles: list[str],
        scopes: list[str],
        session_id: str,
        request_id: str,
        ttl_seconds: int = 300,
    ) -> str:
        now = int(time.time())
        header = {"alg": "RS256", "kid": self._kid, "typ": "JWT"}
        claims = {
            "iss": "bff", "aud": aud, "sub": sub,
            "iat": now, "exp": now + ttl_seconds,
            "roles": roles, "scopes": scopes,
            "session_id": session_id, "request_id": request_id,
        }
        return jwt.encode(header, claims, self._private_pem).decode()

    def jwks(self) -> dict:
        jwk = JsonWebKey.import_key(self._public_pem, {"kid": self._kid, "use": "sig", "alg": "RS256"})
        return {"keys": [jwk.as_dict()]}
