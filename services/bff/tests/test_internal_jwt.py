import time
from pathlib import Path

import pytest
from authlib.jose import JsonWebKey, jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.internal_jwt import InternalJwtMinter


@pytest.fixture
def keypair(tmp_path: Path):
    pk = rsa.generate_private_key(65537, 2048)
    priv = pk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    pub = pk.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    (tmp_path / "private.pem").write_bytes(priv)
    (tmp_path / "public.pem").write_bytes(pub)
    (tmp_path / "kid").write_text("test-kid")
    return tmp_path


def test_minter_signs_and_jwks_verifies(keypair):
    minter = InternalJwtMinter(
        private_pem_path=keypair / "private.pem",
        public_pem_path=keypair / "public.pem",
        kid_path=keypair / "kid",
    )
    token = minter.mint(
        sub="alice", aud="repo-service",
        roles=["developer"], scopes=["repo:read"],
        session_id="s1", request_id="r1", ttl_seconds=60,
    )

    jwks = minter.jwks()
    key = JsonWebKey.import_key_set(jwks)
    claims = jwt.decode(token, key)
    claims.validate(now=int(time.time()), leeway=5)

    assert claims["sub"] == "alice"
    assert claims["aud"] == "repo-service"
    assert claims["scopes"] == ["repo:read"]


def test_jwks_contains_correct_kid_and_kty(keypair):
    minter = InternalJwtMinter(
        private_pem_path=keypair / "private.pem",
        public_pem_path=keypair / "public.pem",
        kid_path=keypair / "kid",
    )
    jwks = minter.jwks()
    assert jwks["keys"][0]["kid"] == "test-kid"
    assert jwks["keys"][0]["kty"] == "RSA"
    assert jwks["keys"][0]["alg"] == "RS256"
    assert jwks["keys"][0]["use"] == "sig"
