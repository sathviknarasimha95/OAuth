import time

import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from authlib.jose import jwt
from fastapi.testclient import TestClient
from httpx import Response

from app.deps import get_verifier
from app.main import app
from internal_auth import JwtVerifier


@pytest.fixture
def keypair():
    pk = rsa.generate_private_key(65537, 2048)
    priv = pk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    pub = pk.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return priv, pub


@pytest.fixture
def client(keypair):
    priv, pub = keypair
    app.dependency_overrides[get_verifier] = lambda: JwtVerifier(
        static_public_pem=pub, expected_aud="build-service"
    )
    try:
        yield TestClient(app), priv
    finally:
        app.dependency_overrides.clear()


def _token(priv, scopes):
    h = {"alg": "RS256", "kid": "k", "typ": "JWT"}
    c = {"iss": "bff", "aud": "build-service", "sub": "alice",
         "iat": int(time.time()), "exp": int(time.time()) + 60,
         "roles": [], "scopes": scopes, "session_id": "s", "request_id": "r"}
    return jwt.encode(h, c, priv).decode()


@respx.mock
def test_list_workflows_succeeds_with_scope(client):
    c, priv = client
    respx.get("https://api.github.com/repositories/1").mock(
        return_value=Response(200, json={"full_name": "acme/demo"}))
    respx.get("https://api.github.com/repos/acme/demo/actions/workflows").mock(
        return_value=Response(200, json={"workflows": []}))

    r = c.get("/repos/1/workflows", headers={
        "Authorization": f"Bearer {_token(priv, ['build:read'])}",
        "X-Installation-Token": "ghs_test",
    })
    assert r.status_code == 200


def test_rerun_403_without_write_scope(client):
    c, priv = client
    r = c.post("/repos/1/runs/77/rerun", headers={
        "Authorization": f"Bearer {_token(priv, ['build:read'])}",
        "X-Installation-Token": "ghs_test",
    })
    assert r.status_code == 403


def test_list_workflows_400_without_installation_token(client):
    c, priv = client
    r = c.get("/repos/1/workflows", headers={"Authorization": f"Bearer {_token(priv, ['build:read'])}"})
    assert r.status_code == 400
