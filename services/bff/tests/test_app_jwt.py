import time
from pathlib import Path

import pytest
from authlib.jose import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.app_jwt import AppJwtSigner


@pytest.fixture
def app_key(tmp_path: Path):
    pk = rsa.generate_private_key(65537, 2048)
    pem = pk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    p = tmp_path / "app.pem"
    p.write_bytes(pem)
    return p, pk.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def test_app_jwt_is_signed_correctly(app_key):
    priv_path, pub_pem = app_key
    signer = AppJwtSigner(app_id="123456", private_key_path=priv_path)

    token = signer.sign()
    claims = jwt.decode(token, pub_pem)
    claims.validate(now=int(time.time()), leeway=5)

    assert claims["iss"] == "123456"
    assert claims["exp"] - claims["iat"] <= 600
