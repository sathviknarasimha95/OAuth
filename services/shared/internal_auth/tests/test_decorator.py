import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from authlib.jose import jwt

from internal_auth.decorator import auth_required
from internal_auth.jwt_verify import JwtVerifier


def _keypair():
    pk = rsa.generate_private_key(65537, 2048)
    priv = pk.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub = pk.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv, pub


def _token(priv, scopes):
    header = {"alg": "RS256", "kid": "k", "typ": "JWT"}
    claims = {
        "iss": "bff", "aud": "repo-service", "sub": "alice",
        "iat": int(time.time()), "exp": int(time.time()) + 60,
        "roles": [], "scopes": scopes,
        "session_id": "s", "request_id": "r",
    }
    return jwt.encode(header, claims, priv).decode()


@pytest.fixture
def client():
    priv, pub = _keypair()
    app = FastAPI()
    verifier = JwtVerifier(static_public_pem=pub, expected_aud="repo-service")

    @app.get("/protected", dependencies=[Depends(auth_required(verifier, scopes=["repo:read"]))])
    def protected():
        return {"ok": True}

    c = TestClient(app)
    c.priv = priv  # type: ignore[attr-defined]
    return c


def test_missing_header_returns_401(client):
    r = client.get("/protected")
    assert r.status_code == 401


def test_wrong_scope_returns_403(client):
    t = _token(client.priv, ["repo:write"])
    r = client.get("/protected", headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 403


def test_valid_token_passes(client):
    t = _token(client.priv, ["repo:read"])
    r = client.get("/protected", headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 200
    assert r.json() == {"ok": True}
