from __future__ import annotations

import time
from pathlib import Path

from authlib.jose import jwt


class AppJwtSigner:
    """Signs short-lived JWTs identifying our GitHub App. Used only to mint installation tokens."""

    def __init__(self, *, app_id: str, private_key_path: Path):
        self._app_id = app_id
        self._key_path = Path(private_key_path)
        self._pem: bytes | None = None

    def _load_pem(self) -> bytes:
        if self._pem is None:
            self._pem = self._key_path.read_bytes()
        return self._pem

    def sign(self, ttl_seconds: int = 540) -> str:
        # GitHub allows up to 600s; we choose 540s to leave clock-skew headroom.
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {"iat": now - 30, "exp": now + ttl_seconds, "iss": self._app_id}
        return jwt.encode(header, claims, self._load_pem()).decode()
