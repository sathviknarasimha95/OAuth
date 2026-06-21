import base64
import hashlib

from app.auth.pkce import generate_pkce_pair


def test_pkce_pair_satisfies_rfc7636():
    pair = generate_pkce_pair()

    # Verifier: 43–128 chars, URL-safe
    assert 43 <= len(pair.verifier) <= 128
    assert all(c.isalnum() or c in "-._~" for c in pair.verifier)

    # Challenge: SHA-256(verifier), base64url, no padding
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(pair.verifier.encode()).digest()
    ).rstrip(b"=").decode()
    assert pair.challenge == expected
    assert pair.method == "S256"
