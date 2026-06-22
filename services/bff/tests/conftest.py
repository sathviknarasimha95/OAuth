import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# Tell SQLAlchemy to use an in-memory sqlite for unit tests; the real Postgres
# DSN is only used in compose.
os.environ.setdefault("BFF_POSTGRES_DSN", "sqlite+aiosqlite:///:memory:")
# Mark env=test so app.main lifespan skips the background user-token refresh loop
# (Redis URL in settings points at the compose hostname, unreachable from host pytest).
os.environ.setdefault("BFF_ENV", "test")


def _seed_keys() -> Path:
    d = Path(tempfile.mkdtemp(prefix="bff-test-keys-"))
    pk = rsa.generate_private_key(65537, 2048)
    (d / "private.pem").write_bytes(pk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    (d / "public.pem").write_bytes(pk.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ))
    (d / "kid").write_text("test-kid")
    return d


_keys = _seed_keys()
os.environ["BFF_INTERNAL_JWT_PRIVATE_KEY_PATH"] = str(_keys / "private.pem")
os.environ["BFF_INTERNAL_JWT_PUBLIC_KEY_PATH"]  = str(_keys / "public.pem")
os.environ["BFF_INTERNAL_JWT_KID_PATH"]         = str(_keys / "kid")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)
