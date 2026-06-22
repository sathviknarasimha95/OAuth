def test_jwks_endpoint_returns_public_keys(client):
    r = client.get("/.well-known/jwks.json")
    assert r.status_code == 200
    body = r.json()
    assert "keys" in body
    assert body["keys"][0]["kty"] == "RSA"
