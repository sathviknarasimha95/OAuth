"""Tests for the `jwks_url` path of `JwtVerifier` using `respx` to mock the JWKS endpoint.

The existing `test_jwt_verify.py` covers `static_public_pem` mode. These tests cover the
runtime `jwks_url` mode end-to-end: fetch, cache hit within TTL, and cache refresh on expiry.
"""
from __future__ import annotations

import time

import httpx
import pytest
import respx
from authlib.jose import JsonWebKey, jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from internal_auth.jwt_verify import JwtVerifier


JWKS_URL = "https://bff.test/.well-known/jwks.json"
KID = "test-kid"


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


def _sign(private_pem: bytes, claims: dict, kid: str = KID) -> str:
    header = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    return jwt.encode(header, claims, private_pem).decode()


def _jwks_for(public_pem: bytes, kid: str = KID) -> dict:
    jwk = JsonWebKey.import_key(
        public_pem,
        {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": kid},
    ).as_dict()
    return {"keys": [jwk]}


def _claims(sub: str = "alice") -> dict:
    now = int(time.time())
    return {
        "iss": "bff",
        "aud": "repo-service",
        "sub": sub,
        "iat": now,
        "exp": now + 60,
        "roles": ["developer"],
        "scopes": ["repo:read"],
        "session_id": "s1",
        "request_id": "r1",
    }


@pytest.mark.asyncio
async def test_jwks_path_verifies_valid_token():
    private_pem, public_pem = _make_keypair()
    jwks = _jwks_for(public_pem)

    with respx.mock(assert_all_called=True) as mock:
        mock.get(JWKS_URL).mock(return_value=httpx.Response(200, json=jwks))

        verifier = JwtVerifier(jwks_url=JWKS_URL, expected_aud="repo-service")
        token = _sign(private_pem, _claims())

        principal = await verifier.verify(token)

    assert principal.sub == "alice"
    assert principal.roles == ["developer"]
    assert principal.scopes == ["repo:read"]
    assert principal.session_id == "s1"
    assert principal.request_id == "r1"


@pytest.mark.asyncio
async def test_jwks_cache_hit_within_ttl():
    private_pem, public_pem = _make_keypair()
    jwks = _jwks_for(public_pem)

    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(JWKS_URL).mock(return_value=httpx.Response(200, json=jwks))

        verifier = JwtVerifier(
            jwks_url=JWKS_URL,
            expected_aud="repo-service",
            jwks_ttl_seconds=60,
        )

        token1 = _sign(private_pem, _claims(sub="alice"))
        token2 = _sign(private_pem, _claims(sub="bob"))

        p1 = await verifier.verify(token1)
        p2 = await verifier.verify(token2)

        assert p1.sub == "alice"
        assert p2.sub == "bob"
        assert route.call_count == 1


@pytest.mark.asyncio
async def test_jwks_cache_refresh_after_expiry():
    private_pem, public_pem = _make_keypair()
    jwks = _jwks_for(public_pem)

    with respx.mock(assert_all_called=True) as mock:
        route = mock.get(JWKS_URL).mock(return_value=httpx.Response(200, json=jwks))

        verifier = JwtVerifier(
            jwks_url=JWKS_URL,
            expected_aud="repo-service",
            jwks_ttl_seconds=60,
        )

        token1 = _sign(private_pem, _claims(sub="alice"))
        await verifier.verify(token1)
        assert route.call_count == 1

        # Force the cache to be considered expired.
        verifier._cache.expires_at = 0

        token2 = _sign(private_pem, _claims(sub="bob"))
        p2 = await verifier.verify(token2)

        assert p2.sub == "bob"
        assert route.call_count == 2
