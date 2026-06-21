import time

import pytest
from authlib.jose import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from internal_auth.jwt_verify import JwtVerifier, JwtVerifyError


def _make_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def _sign(private_pem: bytes, claims: dict, kid: str = "test-kid") -> str:
    header = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    return jwt.encode(header, claims, private_pem).decode()


@pytest.mark.asyncio
async def test_verifier_accepts_valid_token():
    private_pem, public_pem = _make_keypair()
    verifier = JwtVerifier(static_public_pem=public_pem, expected_aud="repo-service")
    token = _sign(private_pem, {
        "iss": "bff", "aud": "repo-service", "sub": "alice",
        "iat": int(time.time()), "exp": int(time.time()) + 60,
        "roles": ["developer"], "scopes": ["repo:read"],
        "session_id": "s1", "request_id": "r1",
    })

    principal = await verifier.verify(token)

    assert principal.sub == "alice"
    assert principal.scopes == ["repo:read"]


@pytest.mark.asyncio
async def test_verifier_rejects_expired_token():
    private_pem, public_pem = _make_keypair()
    verifier = JwtVerifier(static_public_pem=public_pem, expected_aud="repo-service")
    token = _sign(private_pem, {
        "iss": "bff", "aud": "repo-service", "sub": "alice",
        "iat": int(time.time()) - 120, "exp": int(time.time()) - 60,
        "roles": [], "scopes": [],
        "session_id": "s1", "request_id": "r1",
    })

    with pytest.raises(JwtVerifyError, match="expired"):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_verifier_rejects_wrong_audience():
    private_pem, public_pem = _make_keypair()
    verifier = JwtVerifier(static_public_pem=public_pem, expected_aud="repo-service")
    token = _sign(private_pem, {
        "iss": "bff", "aud": "build-service", "sub": "alice",
        "iat": int(time.time()), "exp": int(time.time()) + 60,
        "roles": [], "scopes": [],
        "session_id": "s1", "request_id": "r1",
    })

    with pytest.raises(JwtVerifyError, match="audience"):
        await verifier.verify(token)
