def test_internal_endpoint_requires_internal_scope(client):
    r = client.post("/internal/installation-token", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code in (401, 403)


def test_internal_endpoint_with_valid_internal_jwt(client, monkeypatch):
    from app.deps import get_jwt_minter, get_installation_token_store
    minter = get_jwt_minter()
    token = minter.mint(
        sub="repo-service", aud="bff",
        roles=["service"], scopes=["internal:installation-token:read"],
        session_id="-", request_id="-", ttl_seconds=60,
    )

    class _Stub:
        async def get_token(self):
            from datetime import datetime, timedelta, timezone

            from app.auth.installation_token import InstallationToken
            return InstallationToken(token="ghs_stub", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))

    client.app.dependency_overrides[get_installation_token_store] = lambda: _Stub()

    r = client.post("/internal/installation-token", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"] == "ghs_stub"
    assert "expires_at" in body
