from datetime import datetime, timedelta, timezone

import fakeredis.aioredis
import pytest
import respx
from httpx import Response

from app.auth.installation_token import InstallationTokenStore


class _StubSigner:
    def sign(self) -> str:
        return "stub.jwt.value"


@pytest.mark.asyncio
@respx.mock
async def test_mint_calls_github_and_caches():
    r = fakeredis.aioredis.FakeRedis(decode_responses=False)
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    respx.post("https://api.github.com/app/installations/9999/access_tokens").mock(
        return_value=Response(201, json={"token": "ghs_abc", "expires_at": expires})
    )

    store = InstallationTokenStore(redis=r, signer=_StubSigner(), installation_id="9999")
    t1 = await store.get_token()
    t2 = await store.get_token()

    assert t1.token == "ghs_abc"
    assert t2.token == "ghs_abc"
    assert respx.calls.call_count == 1
