# GitHub Management Console — Implementation Plan (Phase 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a working enterprise-grade learning POC: a FastAPI BFF + 3 domain microservices + vanilla-JS UI that signs users in via a GitHub App, mints internal RS256 JWTs with scope claims, and proxies GitHub API calls for repository / build / access management.

**Architecture:** BFF holds the GitHub App private key and Redis session; it converts user identity + GitHub team membership into an internal RS256 JWT (with roles + scopes) and forwards `/api/*` calls to one of three FastAPI domain services. Each domain service verifies the internal JWT via the BFF's JWKS endpoint, fetches an installation access token from the BFF, and calls the corresponding GitHub REST endpoint. Postgres stores audit rows for every login and write action.

**Tech Stack:** Python 3.12 · FastAPI · Authlib (OAuth + JWT) · httpx (async HTTP) · redis-py (async) · SQLAlchemy 2.0 + asyncpg + Alembic · pydantic-settings · pytest + pytest-asyncio + respx + fakeredis · ruff · Docker Compose · vanilla HTML/JS/CSS.

**Spec:** [`docs/superpowers/specs/2026-06-10-github-management-console-design.md`](../specs/2026-06-10-github-management-console-design.md)

**Environment notes:** Plan is written for **Windows (Git Bash) + Docker Desktop**, but works identically on macOS/Linux. All `make` targets are POSIX-make compatible; Windows users run them from Git Bash. Python 3.12 must be installed locally so tests can run on the host outside containers (faster feedback than `docker compose exec`).

---

## File Structure (Locked Decomposition)

```
.
├── .editorconfig                                ← consistent whitespace
├── .gitignore                                   ← already exists
├── Makefile                                     ← keys/up/down/test/seed targets
├── README.md                                    ← top-level quickstart
├── pyproject.toml                               ← root project: ruff config only
├── docs/superpowers/{specs,plans}/              ← already exists
├── infra/
│   ├── docker-compose.yml                       ← bff, repo, build, access, redis, postgres
│   ├── postgres/init.sql                        ← creates audit_events table
│   ├── secrets/.gitkeep                         ← directory only; real secrets gitignored
│   └── scripts/gen-jwt-keys.sh                  ← used by `make keys`
├── services/
│   ├── shared/
│   │   └── internal_auth/                       ← installed into every service image
│   │       ├── __init__.py
│   │       ├── jwt_verify.py                    ← JWKS fetch+cache + verify
│   │       ├── decorator.py                     ← auth_required(scopes=[...])
│   │       ├── models.py                        ← Principal pydantic model
│   │       └── tests/
│   │           ├── test_jwt_verify.py
│   │           └── test_decorator.py
│   ├── bff/
│   │   ├── Dockerfile
│   │   ├── pyproject.toml
│   │   ├── app/
│   │   │   ├── __init__.py
│   │   │   ├── main.py                          ← FastAPI app + route registration
│   │   │   ├── config.py                        ← pydantic-settings
│   │   │   ├── deps.py                          ← FastAPI dependencies (session, redis, db)
│   │   │   ├── redis_client.py                  ← async redis singleton
│   │   │   ├── db.py                            ← SQLAlchemy async engine + audit helper
│   │   │   ├── routes/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── auth.py                      ← /login, /auth/callback, /logout, /me
│   │   │   │   ├── jwks.py                      ← /.well-known/jwks.json
│   │   │   │   ├── internal.py                  ← /internal/installation-token
│   │   │   │   └── proxy.py                     ← /api/repos|builds|access/*
│   │   │   ├── auth/
│   │   │   │   ├── __init__.py
│   │   │   │   ├── pkce.py                      ← code_verifier/code_challenge helpers
│   │   │   │   ├── github_oauth.py              ← user-token exchange + refresh
│   │   │   │   ├── role_mapping.py              ← team → role/scope mapping
│   │   │   │   ├── internal_jwt.py              ← mint RS256 JWT, expose JWK
│   │   │   │   ├── app_jwt.py                   ← App JWT for installation tokens
│   │   │   │   └── installation_token.py        ← cached mint
│   │   │   ├── tasks/
│   │   │   │   ├── __init__.py
│   │   │   │   └── refresh_user_tokens.py       ← background refresh loop
│   │   │   └── models.py                        ← pydantic models (Session, Principal, etc.)
│   │   └── tests/
│   │       ├── conftest.py                      ← fixtures: app, fakeredis, db, respx
│   │       ├── test_pkce.py
│   │       ├── test_github_oauth.py
│   │       ├── test_role_mapping.py
│   │       ├── test_internal_jwt.py
│   │       ├── test_app_jwt.py
│   │       ├── test_installation_token.py
│   │       ├── test_routes_auth.py
│   │       ├── test_routes_jwks.py
│   │       ├── test_routes_internal.py
│   │       ├── test_routes_proxy.py
│   │       └── test_audit.py
│   ├── repo/
│   │   ├── Dockerfile
│   │   ├── pyproject.toml
│   │   ├── app/
│   │   │   ├── __init__.py
│   │   │   ├── main.py
│   │   │   ├── config.py
│   │   │   ├── deps.py
│   │   │   ├── github_client.py                 ← GitHub REST wrapper using installation token
│   │   │   ├── routes.py                        ← 4 endpoints
│   │   │   └── models.py
│   │   └── tests/
│   │       ├── conftest.py
│   │       ├── test_github_client.py
│   │       └── test_routes.py
│   ├── build/   ← identical layout to services/repo/
│   └── access/  ← identical layout to services/repo/
└── web/
    ├── index.html
    ├── app.js
    └── styles.css
```

**Boundary rules (kept consistent across all services):**

1. `routes.py` is thin — it only declares the endpoint, applies `auth_required(scopes=[...])`, and delegates to `github_client.py`.
2. `github_client.py` knows GitHub's URL surface; never imports FastAPI.
3. `installation_token_client.py` knows how to talk to the BFF; never imports FastAPI.
4. Only the BFF holds the App's RSA private key. Domain services never see it.

---

## Milestone A — Foundation

### Task 1: Project skeleton and root tooling

**Files:**
- Create: `Makefile`
- Create: `pyproject.toml`
- Create: `.editorconfig`
- Create: `README.md`

- [ ] **Step 1: Create `.editorconfig`**

```ini
root = true

[*]
end_of_line = lf
charset = utf-8
indent_style = space
indent_size = 4
trim_trailing_whitespace = true
insert_final_newline = true

[*.{yml,yaml,json,md}]
indent_size = 2
```

- [ ] **Step 2: Create root `pyproject.toml` (ruff config only — no Python package at root)**

```toml
[tool.ruff]
line-length = 100
target-version = "py312"
extend-exclude = [".venv", "infra"]

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "PL", "RUF"]
ignore = ["PLR0913"]  # too-many-arguments — FastAPI deps trigger this

[tool.ruff.lint.per-file-ignores]
"**/tests/**" = ["PLR2004", "S101"]
```

- [ ] **Step 3: Create `Makefile`**

```makefile
.PHONY: keys up down logs test seed clean fmt lint

keys:
	bash infra/scripts/gen-jwt-keys.sh

up:
	docker compose -f infra/docker-compose.yml up -d --build

down:
	docker compose -f infra/docker-compose.yml down -v

logs:
	docker compose -f infra/docker-compose.yml logs -f --tail=100

test:
	cd services/shared && python -m pytest -q
	cd services/bff    && python -m pytest -q
	cd services/repo   && python -m pytest -q
	cd services/build  && python -m pytest -q
	cd services/access && python -m pytest -q

seed:
	python infra/scripts/seed.py

fmt:
	ruff format .

lint:
	ruff check .

clean:
	docker compose -f infra/docker-compose.yml down -v --rmi local
```

- [ ] **Step 4: Create `README.md`**

```markdown
# GitHub Management Console (Learning POC)

Enterprise-grade OAuth learning project. See [`docs/superpowers/specs/2026-06-10-github-management-console-design.md`](docs/superpowers/specs/2026-06-10-github-management-console-design.md) for full design.

## Quickstart

1. Install Docker Desktop and Python 3.12.
2. Create a GitHub App following the spec §5; place secrets in `infra/secrets/`.
3. `make keys`   — generate BFF JWT signing keypair (run once).
4. `make up`     — start the full stack.
5. Open http://localhost:8080 and sign in with GitHub.

## Make targets

| Target | What it does |
|---|---|
| `make keys` | Generate `infra/secrets/bff-jwt/{private.pem,public.pem}` |
| `make up`   | `docker compose up -d --build` |
| `make down` | Tear stack down, drop volumes |
| `make logs` | Tail all container logs |
| `make test` | Run all service unit tests on the host |
| `make seed` | Populate test org with dummy repos via GitHub API |
| `make fmt`  | `ruff format` |
| `make lint` | `ruff check` |
```

- [ ] **Step 5: Commit**

```bash
git add Makefile pyproject.toml .editorconfig README.md
git commit -m "chore: add root tooling — Makefile, ruff config, README"
```

---

### Task 2: Docker Compose with Postgres + Redis (data plane up before any app code)

**Files:**
- Create: `infra/docker-compose.yml`
- Create: `infra/postgres/init.sql`
- Create: `infra/secrets/.gitkeep`

- [ ] **Step 1: Create `infra/postgres/init.sql`**

```sql
CREATE TABLE IF NOT EXISTS audit_events (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id  UUID         NOT NULL,
    user_login  TEXT         NOT NULL,
    action      TEXT         NOT NULL,
    resource    TEXT,
    result      TEXT         NOT NULL CHECK (result IN ('success', 'denied', 'error')),
    metadata    JSONB
);

CREATE INDEX IF NOT EXISTS idx_audit_ts        ON audit_events (ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_user_ts   ON audit_events (user_login, ts DESC);
```

- [ ] **Step 2: Create `infra/docker-compose.yml` (data plane services only for this task)**

```yaml
name: gh-mgmt-console

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: console
      POSTGRES_USER: console
      POSTGRES_PASSWORD: console
    volumes:
      - postgres-data:/var/lib/postgresql/data
      - ./postgres/init.sql:/docker-entrypoint-initdb.d/init.sql:ro
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U console -d console"]
      interval: 5s
      timeout: 3s
      retries: 10

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--appendonly", "yes"]
    volumes:
      - redis-data:/data
    ports:
      - "6379:6379"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 10

volumes:
  postgres-data:
  redis-data:
```

- [ ] **Step 3: Create `infra/secrets/.gitkeep` (placeholder so the directory commits)**

```
# This directory holds gitignored secrets; see spec §5.
```

- [ ] **Step 4: Bring up the data plane and verify**

Run:
```bash
docker compose -f infra/docker-compose.yml up -d
docker compose -f infra/docker-compose.yml ps
```
Expected: both `postgres` and `redis` show `(healthy)`.

Then verify the audit table exists:
```bash
docker compose -f infra/docker-compose.yml exec postgres psql -U console -d console -c "\d audit_events"
```
Expected: column listing includes `id`, `ts`, `request_id`, `user_login`, `action`, `resource`, `result`, `metadata`.

- [ ] **Step 5: Commit**

```bash
git add infra/docker-compose.yml infra/postgres/init.sql infra/secrets/.gitkeep
git commit -m "infra: add docker compose with postgres + redis and audit_events schema"
```

---

### Task 3: BFF JWT keypair generation (`make keys`)

**Files:**
- Create: `infra/scripts/gen-jwt-keys.sh`

- [ ] **Step 1: Create the keygen script**

```bash
#!/usr/bin/env bash
# Generate the RS256 keypair used by the BFF to sign internal JWTs.
# Idempotent: refuses to overwrite an existing keypair (delete manually to rotate).

set -euo pipefail

KEYDIR="infra/secrets/bff-jwt"
mkdir -p "$KEYDIR"

if [[ -f "$KEYDIR/private.pem" || -f "$KEYDIR/public.pem" ]]; then
  echo "Keypair already exists at $KEYDIR — refusing to overwrite. Delete files manually to rotate." >&2
  exit 1
fi

# 2048-bit RSA — sufficient for a learning POC; spec says RS256.
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$KEYDIR/private.pem"
openssl rsa -in "$KEYDIR/private.pem" -pubout -out "$KEYDIR/public.pem"
chmod 600 "$KEYDIR/private.pem"

# Derive the JWK `kid` deterministically from the public key SHA-256 fingerprint.
KID=$(openssl rsa -in "$KEYDIR/private.pem" -pubout -outform DER 2>/dev/null \
      | openssl dgst -sha256 -binary | base64 | tr -d '=' | tr '/+' '_-' | cut -c1-16)
echo -n "$KID" > "$KEYDIR/kid"

echo "Generated BFF JWT keypair in $KEYDIR (kid=$KID)"
```

- [ ] **Step 2: Make it executable and run it**

Run:
```bash
chmod +x infra/scripts/gen-jwt-keys.sh
make keys
```
Expected: prints `Generated BFF JWT keypair in infra/secrets/bff-jwt (kid=<16-char-string>)`. Files exist:
```
infra/secrets/bff-jwt/private.pem
infra/secrets/bff-jwt/public.pem
infra/secrets/bff-jwt/kid
```

- [ ] **Step 3: Verify gitignore catches the secrets**

Run:
```bash
git status
```
Expected: only `infra/scripts/gen-jwt-keys.sh` shows as new. The generated `infra/secrets/bff-jwt/*` files are NOT listed (because `infra/secrets/` is gitignored from the spec commit).

- [ ] **Step 4: Commit**

```bash
git add infra/scripts/gen-jwt-keys.sh
git commit -m "infra: add make keys for BFF internal-JWT RS256 keypair generation"
```

---

## Milestone B — Shared Internal-Auth Library

### Task 4: `services/shared/internal_auth/` package

Provides `auth_required(scopes=[...])` and a JWKS-backed JWT verifier used by **all three** domain services.

**Files:**
- Create: `services/shared/pyproject.toml`
- Create: `services/shared/internal_auth/__init__.py`
- Create: `services/shared/internal_auth/models.py`
- Create: `services/shared/internal_auth/jwt_verify.py`
- Create: `services/shared/internal_auth/decorator.py`
- Test: `services/shared/internal_auth/tests/test_jwt_verify.py`
- Test: `services/shared/internal_auth/tests/test_decorator.py`

- [ ] **Step 1: Create `services/shared/pyproject.toml`**

```toml
[project]
name = "internal-auth"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "authlib>=1.3",
  "httpx>=0.27",
  "fastapi>=0.115",
  "pydantic>=2.7",
]

[project.optional-dependencies]
test = ["pytest>=8", "pytest-asyncio>=0.23", "respx>=0.21"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["internal_auth*"]
```

- [ ] **Step 2: Write the failing test for `models.Principal`**

Create `services/shared/internal_auth/tests/__init__.py` (empty) and `services/shared/internal_auth/tests/test_jwt_verify.py`:

```python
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
```

- [ ] **Step 3: Run the test — expect failure**

Run:
```bash
cd services/shared && pip install -e .[test] && python -m pytest -q
```
Expected: ImportError for `internal_auth.jwt_verify` (we haven't written it yet).

- [ ] **Step 4: Implement `internal_auth/models.py`**

```python
from pydantic import BaseModel


class Principal(BaseModel):
    sub: str
    roles: list[str]
    scopes: list[str]
    session_id: str
    request_id: str
```

- [ ] **Step 5: Implement `internal_auth/jwt_verify.py`**

```python
"""JWKS-backed RS256 JWT verifier used by domain services.

Two modes:
  - `static_public_pem=...` — verify against a hard-coded PEM (used in unit tests).
  - `jwks_url=...`          — fetch + cache JWKS from the BFF (used at runtime).
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import httpx
from authlib.jose import JsonWebKey, jwt
from authlib.jose.errors import JoseError

from .models import Principal


class JwtVerifyError(Exception):
    """Raised for any verification failure — invalid signature, expired, wrong audience, etc."""


@dataclass
class _JwksCache:
    jwks: dict | None = None
    expires_at: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class JwtVerifier:
    def __init__(
        self,
        *,
        expected_aud: str,
        expected_iss: str = "bff",
        jwks_url: str | None = None,
        static_public_pem: bytes | None = None,
        jwks_ttl_seconds: int = 300,
        http_client: httpx.AsyncClient | None = None,
    ):
        if (jwks_url is None) == (static_public_pem is None):
            raise ValueError("Provide exactly one of jwks_url or static_public_pem")
        self.expected_aud = expected_aud
        self.expected_iss = expected_iss
        self.jwks_url = jwks_url
        self.static_public_pem = static_public_pem
        self.jwks_ttl = jwks_ttl_seconds
        self._http = http_client or httpx.AsyncClient(timeout=5.0)
        self._cache = _JwksCache()

    async def verify(self, token: str) -> Principal:
        key = await self._key_for(token)
        try:
            claims = jwt.decode(token, key)
            claims.validate(now=int(time.time()), leeway=5)
        except JoseError as e:
            msg = str(e).lower()
            if "expired" in msg:
                raise JwtVerifyError("token expired") from e
            raise JwtVerifyError(f"invalid token: {e}") from e

        if claims.get("iss") != self.expected_iss:
            raise JwtVerifyError(f"unexpected issuer: {claims.get('iss')!r}")
        if claims.get("aud") != self.expected_aud:
            raise JwtVerifyError(f"unexpected audience: {claims.get('aud')!r}")

        return Principal(
            sub=claims["sub"],
            roles=list(claims.get("roles", [])),
            scopes=list(claims.get("scopes", [])),
            session_id=claims["session_id"],
            request_id=claims["request_id"],
        )

    async def _key_for(self, token: str):
        if self.static_public_pem is not None:
            return self.static_public_pem
        jwks = await self._get_jwks()
        return JsonWebKey.import_key_set(jwks)

    async def _get_jwks(self) -> dict:
        async with self._cache.lock:
            now = time.time()
            if self._cache.jwks and self._cache.expires_at > now:
                return self._cache.jwks
            resp = await self._http.get(self.jwks_url)
            resp.raise_for_status()
            self._cache.jwks = resp.json()
            self._cache.expires_at = now + self.jwks_ttl
            return self._cache.jwks
```

- [ ] **Step 6: Run the test — expect pass**

Run: `cd services/shared && python -m pytest tests/test_jwt_verify.py -v`
Expected: 3 passing.

- [ ] **Step 7: Write failing test for the `auth_required` decorator**

Create `services/shared/internal_auth/tests/test_decorator.py`:

```python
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
    t = _token(client.priv, ["repo:write"])  # has write but not read
    r = client.get("/protected", headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 403


def test_valid_token_passes(client):
    t = _token(client.priv, ["repo:read"])
    r = client.get("/protected", headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 200
    assert r.json() == {"ok": True}
```

- [ ] **Step 8: Run the test — expect failure (ImportError for `decorator`)**

Run: `cd services/shared && python -m pytest tests/test_decorator.py -v`

- [ ] **Step 9: Implement `internal_auth/decorator.py`**

```python
"""FastAPI dependency for verifying the internal JWT and enforcing required scopes."""
from __future__ import annotations

from fastapi import Header, HTTPException, status

from .jwt_verify import JwtVerifier, JwtVerifyError
from .models import Principal


def auth_required(verifier: JwtVerifier, *, scopes: list[str]):
    """Returns a FastAPI dependency. The dependency verifies the bearer token,
    enforces required scopes, and returns the Principal."""

    async def _dep(authorization: str = Header(default="")) -> Principal:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
        token = authorization.split(" ", 1)[1]
        try:
            principal = await verifier.verify(token)
        except JwtVerifyError as e:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e)) from e

        missing = [s for s in scopes if s not in principal.scopes]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"missing scopes: {missing}",
            )
        return principal

    return _dep
```

- [ ] **Step 10: Implement `internal_auth/__init__.py`**

```python
from .decorator import auth_required
from .jwt_verify import JwtVerifier, JwtVerifyError
from .models import Principal

__all__ = ["JwtVerifier", "JwtVerifyError", "Principal", "auth_required"]
```

- [ ] **Step 11: Run all shared tests — expect pass**

Run: `cd services/shared && python -m pytest -v`
Expected: 6 passing.

- [ ] **Step 12: Commit**

```bash
git add services/shared
git commit -m "feat(shared): internal-auth library — JWKS-backed JWT verifier + auth_required decorator"
```

---

## Milestone C — BFF Foundation

### Task 5: BFF skeleton — FastAPI app, config, health check, structured logging

**Files:**
- Create: `services/bff/pyproject.toml`
- Create: `services/bff/Dockerfile`
- Create: `services/bff/app/__init__.py` (empty)
- Create: `services/bff/app/main.py`
- Create: `services/bff/app/config.py`
- Create: `services/bff/app/models.py`
- Create: `services/bff/tests/__init__.py` (empty)
- Create: `services/bff/tests/conftest.py`
- Create: `services/bff/tests/test_health.py`

- [ ] **Step 1: Create `services/bff/pyproject.toml`**

```toml
[project]
name = "bff"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "authlib>=1.3",
  "httpx>=0.27",
  "pydantic>=2.7",
  "pydantic-settings>=2.4",
  "redis>=5.0",
  "sqlalchemy>=2.0",
  "asyncpg>=0.29",
  "alembic>=1.13",
  "python-json-logger>=2.0",
  "internal-auth @ file:///app/shared",
]

[project.optional-dependencies]
test = ["pytest>=8", "pytest-asyncio>=0.23", "respx>=0.21", "fakeredis>=2.23"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["app*"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
```

- [ ] **Step 2: Create `services/bff/Dockerfile`**

```dockerfile
FROM python:3.12-slim
WORKDIR /app

# Copy the shared library first so pip can resolve the local dep.
COPY services/shared /app/shared
COPY services/bff/pyproject.toml /app/

RUN pip install --no-cache-dir -e /app/shared && \
    pip install --no-cache-dir -e .

COPY services/bff/app /app/app

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--reload"]
```

- [ ] **Step 3: Implement `services/bff/app/config.py`**

```python
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BFF_", extra="ignore")

    env: str = "dev"
    public_origin: str = "http://localhost:8080"

    # GitHub App
    github_app_id: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    github_installation_id: str = ""
    github_app_private_key_path: Path = Path("/run/secrets/github-app/private-key.pem")

    # Internal JWT keypair
    internal_jwt_private_key_path: Path = Path("/run/secrets/bff-jwt/private.pem")
    internal_jwt_public_key_path: Path = Path("/run/secrets/bff-jwt/public.pem")
    internal_jwt_kid_path: Path = Path("/run/secrets/bff-jwt/kid")

    # Stores
    redis_url: str = "redis://redis:6379/0"
    postgres_dsn: str = "postgresql+asyncpg://console:console@postgres:5432/console"

    # Roles
    role_mappings_json: str = Field(default='{"platform-admins":"access-admin","devops":"build-operator","developers":"developer"}')

    # Downstream services
    repo_service_url: str = "http://repo-service:8081"
    build_service_url: str = "http://build-service:8082"
    access_service_url: str = "http://access-service:8083"

    # Sessions
    session_cookie_name: str = "sid"
    session_ttl_seconds: int = 8 * 3600


settings = Settings()
```

- [ ] **Step 4: Implement `services/bff/app/models.py`**

```python
from datetime import datetime

from pydantic import BaseModel


class GithubTokens(BaseModel):
    access_token: str
    refresh_token: str | None = None
    expires_at: datetime
    refresh_token_expires_at: datetime | None = None


class SessionData(BaseModel):
    user_login: str
    user_id: int
    roles: list[str]
    scopes: list[str]
    tokens: GithubTokens
    created_at: datetime
    expires_at: datetime


class Me(BaseModel):
    login: str
    roles: list[str]
    scopes: list[str]
```

- [ ] **Step 5: Write failing test for `/healthz`**

Create `services/bff/tests/conftest.py`:

```python
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)
```

Create `services/bff/tests/test_health.py`:

```python
def test_healthz_returns_ok(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

- [ ] **Step 6: Run test — expect failure**

Run: `cd services/bff && pip install -e .[test] && python -m pytest tests/test_health.py -v`

Expected: ImportError or 404.

- [ ] **Step 7: Implement minimal `services/bff/app/main.py`**

```python
import logging

from fastapi import FastAPI
from pythonjsonlogger import jsonlogger

logger = logging.getLogger()
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(jsonlogger.JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)


app = FastAPI(title="GitHub Management Console — BFF")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
```

- [ ] **Step 8: Run test — expect pass**

Run: `cd services/bff && python -m pytest tests/test_health.py -v`
Expected: 1 passing.

- [ ] **Step 9: Add BFF to docker-compose**

Edit `infra/docker-compose.yml`, append after `redis:`:

```yaml
  bff:
    build:
      context: ..
      dockerfile: services/bff/Dockerfile
    environment:
      BFF_ENV: dev
      BFF_REDIS_URL: redis://redis:6379/0
      BFF_POSTGRES_DSN: postgresql+asyncpg://console:console@postgres:5432/console
    env_file:
      - secrets/github-app.env   # may not exist yet; create empty file if so
    volumes:
      - ../services/bff/app:/app/app:ro
      - ./secrets/bff-jwt:/run/secrets/bff-jwt:ro
      - ./secrets/github-app-private-key.pem:/run/secrets/github-app/private-key.pem:ro
    ports:
      - "8080:8080"
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
```

Create an empty `infra/secrets/github-app.env` and a placeholder `infra/secrets/github-app-private-key.pem` (any content — these will be replaced before login is tested):
```bash
touch infra/secrets/github-app.env
touch infra/secrets/github-app-private-key.pem
```

- [ ] **Step 10: Verify the BFF starts and responds**

Run:
```bash
make up
curl -s http://localhost:8080/healthz
```
Expected: `{"status":"ok"}`

- [ ] **Step 11: Commit**

```bash
git add services/bff infra/docker-compose.yml
git commit -m "feat(bff): skeleton — FastAPI app, settings, /healthz, JSON logs, Dockerfile"
```

---

### Task 6: BFF — Postgres connection and audit_events helper

**Files:**
- Create: `services/bff/app/db.py`
- Create: `services/bff/tests/test_audit.py`

- [ ] **Step 1: Write failing test for audit helper**

Add to `services/bff/tests/conftest.py`:

```python
import os

# Tell SQLAlchemy to use an in-memory sqlite for unit tests; the real Postgres
# DSN is only used in compose.
os.environ.setdefault("BFF_POSTGRES_DSN", "sqlite+aiosqlite:///:memory:")
```

Append to `pyproject.toml` test deps: `"aiosqlite>=0.20",`.

Create `services/bff/tests/test_audit.py`:

```python
import uuid

import pytest

from app.db import Database, AuditEvent


@pytest.mark.asyncio
async def test_write_and_read_audit_event():
    db = Database("sqlite+aiosqlite:///:memory:")
    await db.create_all()
    rid = uuid.uuid4()

    await db.write_audit(AuditEvent(
        request_id=rid, user_login="alice", action="auth.login.success",
        resource=None, result="success", metadata={"ip": "127.0.0.1"},
    ))

    rows = await db.recent_events(limit=10)
    assert len(rows) == 1
    assert rows[0].user_login == "alice"
    assert rows[0].action == "auth.login.success"
    assert rows[0].result == "success"
    assert rows[0].metadata == {"ip": "127.0.0.1"}
```

- [ ] **Step 2: Run — expect failure (no `app.db` module)**

Run: `cd services/bff && python -m pytest tests/test_audit.py -v`

- [ ] **Step 3: Implement `services/bff/app/db.py`**

```python
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import JSON, BigInteger, DateTime, String, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    request_id: Mapped[str] = mapped_column(String(36))
    user_login: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str | None] = mapped_column(String(512), nullable=True)
    result: Mapped[str] = mapped_column(String(16))
    # JSONB on Postgres, JSON on sqlite — SQLAlchemy chooses by dialect.
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON().with_variant(JSONB, "postgresql"), nullable=True)


class AuditEvent(BaseModel):
    request_id: uuid.UUID
    user_login: str
    action: str
    resource: str | None = None
    result: str
    metadata: dict[str, Any] | None = None


class Database:
    def __init__(self, dsn: str):
        self._engine = create_async_engine(dsn, future=True)
        self._Session = async_sessionmaker(self._engine, class_=AsyncSession, expire_on_commit=False)

    async def create_all(self) -> None:
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def write_audit(self, evt: AuditEvent) -> None:
        async with self._Session() as session:
            session.add(AuditEventRow(
                request_id=str(evt.request_id),
                user_login=evt.user_login,
                action=evt.action,
                resource=evt.resource,
                result=evt.result,
                metadata_json=evt.metadata,
            ))
            await session.commit()

    async def recent_events(self, limit: int = 50) -> list[AuditEventRow]:
        async with self._Session() as session:
            res = await session.execute(select(AuditEventRow).order_by(AuditEventRow.ts.desc()).limit(limit))
            return list(res.scalars())
```

Add `aiosqlite>=0.20` to test deps (already done in step 1). Add aiosqlite install with `pip install -e .[test]`.

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && pip install -e .[test] && python -m pytest tests/test_audit.py -v`
Expected: 1 passing.

- [ ] **Step 5: Wire DB into the app (lazy init via FastAPI lifespan)**

Edit `services/bff/app/main.py`:

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.db import Database

# (keep existing logger setup)

db = Database(settings.postgres_dsn)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tables already exist in compose Postgres via init.sql; no-op in dev/compose,
    # but ensures sqlite tests are able to create them on demand.
    yield


app = FastAPI(title="GitHub Management Console — BFF", lifespan=lifespan)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
```

- [ ] **Step 6: Verify against the real Postgres**

Run: `make up && docker compose -f infra/docker-compose.yml exec postgres psql -U console -d console -c "select count(*) from audit_events"`
Expected: `count` column returning `0`.

- [ ] **Step 7: Commit**

```bash
git add services/bff/app/db.py services/bff/tests/conftest.py services/bff/tests/test_audit.py services/bff/pyproject.toml services/bff/app/main.py
git commit -m "feat(bff): SQLAlchemy async DB layer with audit_events row + helper"
```

---

### Task 7: BFF — Redis session store

**Files:**
- Create: `services/bff/app/redis_client.py`
- Create: `services/bff/tests/test_redis_session.py`

- [ ] **Step 1: Write failing tests**

```python
# services/bff/tests/test_redis_session.py
from datetime import datetime, timedelta

import fakeredis.aioredis
import pytest

from app.redis_client import SessionStore
from app.models import SessionData, GithubTokens


@pytest.fixture
async def store():
    r = fakeredis.aioredis.FakeRedis(decode_responses=False)
    return SessionStore(r, ttl_seconds=3600)


def _session(login="alice") -> SessionData:
    now = datetime.utcnow()
    return SessionData(
        user_login=login, user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )


@pytest.mark.asyncio
async def test_create_and_get_session(store):
    sid = await store.create(_session())
    fetched = await store.get(sid)
    assert fetched is not None
    assert fetched.user_login == "alice"


@pytest.mark.asyncio
async def test_get_returns_none_for_missing(store):
    assert await store.get("does-not-exist") is None


@pytest.mark.asyncio
async def test_delete_session(store):
    sid = await store.create(_session())
    await store.delete(sid)
    assert await store.get(sid) is None


@pytest.mark.asyncio
async def test_pkce_round_trip(store):
    tmp = await store.put_pkce(verifier="vvv", state="sss")
    assert await store.pop_pkce(tmp) == {"verifier": "vvv", "state": "sss"}
    # second pop returns None — single-use
    assert await store.pop_pkce(tmp) is None
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_redis_session.py -v`

- [ ] **Step 3: Implement `services/bff/app/redis_client.py`**

```python
from __future__ import annotations

import json
import secrets

import redis.asyncio as aioredis

from .models import SessionData

_SESSION_PREFIX = "session:"
_PKCE_PREFIX = "pkce:"


class SessionStore:
    def __init__(self, redis: aioredis.Redis, ttl_seconds: int):
        self._r = redis
        self._ttl = ttl_seconds

    async def create(self, data: SessionData) -> str:
        sid = secrets.token_urlsafe(32)
        await self._r.set(_SESSION_PREFIX + sid, data.model_dump_json(), ex=self._ttl)
        return sid

    async def get(self, sid: str) -> SessionData | None:
        raw = await self._r.get(_SESSION_PREFIX + sid)
        if raw is None:
            return None
        return SessionData.model_validate_json(raw)

    async def update(self, sid: str, data: SessionData) -> None:
        await self._r.set(_SESSION_PREFIX + sid, data.model_dump_json(), ex=self._ttl)

    async def delete(self, sid: str) -> None:
        await self._r.delete(_SESSION_PREFIX + sid)

    async def put_pkce(self, *, verifier: str, state: str, ttl: int = 600) -> str:
        tmp = secrets.token_urlsafe(24)
        await self._r.set(_PKCE_PREFIX + tmp, json.dumps({"verifier": verifier, "state": state}), ex=ttl)
        return tmp

    async def pop_pkce(self, tmp: str) -> dict | None:
        raw = await self._r.get(_PKCE_PREFIX + tmp)
        if raw is None:
            return None
        await self._r.delete(_PKCE_PREFIX + tmp)
        return json.loads(raw)
```

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_redis_session.py -v`
Expected: 4 passing.

- [ ] **Step 5: Commit**

```bash
git add services/bff/app/redis_client.py services/bff/tests/test_redis_session.py
git commit -m "feat(bff): Redis-backed session store + PKCE state holder"
```

---

## Milestone D — BFF OAuth Flow

### Task 8: BFF — PKCE helpers and `/login` redirect

**Files:**
- Create: `services/bff/app/auth/__init__.py` (empty)
- Create: `services/bff/app/auth/pkce.py`
- Create: `services/bff/app/routes/__init__.py` (empty)
- Create: `services/bff/app/routes/auth.py`
- Create: `services/bff/tests/test_pkce.py`
- Create: `services/bff/tests/test_routes_auth.py`

- [ ] **Step 1: Write failing test for PKCE helpers**

```python
# services/bff/tests/test_pkce.py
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
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_pkce.py -v`

- [ ] **Step 3: Implement `services/bff/app/auth/pkce.py`**

```python
from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass


@dataclass(frozen=True)
class PkcePair:
    verifier: str
    challenge: str
    method: str = "S256"


def generate_pkce_pair() -> PkcePair:
    # 32 random bytes -> ~43 base64url chars
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return PkcePair(verifier=verifier, challenge=challenge)
```

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_pkce.py -v`

- [ ] **Step 5: Write failing test for `/login`**

```python
# services/bff/tests/test_routes_auth.py
from urllib.parse import parse_qs, urlparse

import fakeredis.aioredis
import pytest

from app.deps import get_session_store
from app.main import app
from app.redis_client import SessionStore


@pytest.fixture
def fake_store():
    r = fakeredis.aioredis.FakeRedis(decode_responses=False)
    return SessionStore(r, ttl_seconds=3600)


@pytest.fixture
def client(fake_store):
    from fastapi.testclient import TestClient
    app.dependency_overrides[get_session_store] = lambda: fake_store
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_login_redirects_to_github_with_pkce(client):
    r = client.get("/login", follow_redirects=False)
    assert r.status_code == 307
    loc = r.headers["location"]
    parsed = urlparse(loc)
    assert parsed.netloc == "github.com"
    assert parsed.path == "/login/oauth/authorize"
    q = parse_qs(parsed.query)
    assert q["response_type"] == ["code"]
    assert q["code_challenge_method"] == ["S256"]
    assert "state" in q
    assert "code_challenge" in q
```

- [ ] **Step 6: Run — expect failure (no `/login` route, no `get_session_store` dep)**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py -v`

- [ ] **Step 7: Create `services/bff/app/deps.py`**

```python
from __future__ import annotations

import redis.asyncio as aioredis
from fastapi import Request

from .config import settings
from .redis_client import SessionStore


_redis: aioredis.Redis | None = None
_store: SessionStore | None = None


def get_session_store() -> SessionStore:
    global _redis, _store
    if _store is None:
        _redis = aioredis.from_url(settings.redis_url, decode_responses=False)
        _store = SessionStore(_redis, ttl_seconds=settings.session_ttl_seconds)
    return _store


async def get_current_session(request: Request, store: SessionStore = None):
    """FastAPI dep: returns the SessionData if a valid session cookie is present, else None."""
    store = store or get_session_store()
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        return None
    return await store.get(sid)
```

- [ ] **Step 8: Implement `services/bff/app/routes/auth.py` (just `/login` for now)**

```python
from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from ..auth.pkce import generate_pkce_pair
from ..config import settings
from ..deps import get_session_store
from ..redis_client import SessionStore

router = APIRouter()


@router.get("/login")
async def login(store: SessionStore = Depends(get_session_store)):
    pair = generate_pkce_pair()
    state = pair.verifier[:32]  # opaque CSRF token — different from verifier in real life; ok for POC
    tmp = await store.put_pkce(verifier=pair.verifier, state=state)

    params = {
        "client_id": settings.github_client_id or "DEV-CLIENT-ID",
        "redirect_uri": f"{settings.public_origin}/auth/callback",
        "response_type": "code",
        "state": state,
        "code_challenge": pair.challenge,
        "code_challenge_method": pair.method,
    }
    redirect = RedirectResponse(
        url=f"https://github.com/login/oauth/authorize?{urlencode(params)}",
        status_code=307,
    )
    # Hand the tmp PKCE handle back via short-lived cookie so we can pop it on the callback.
    redirect.set_cookie("pkce_tmp", tmp, max_age=600, httponly=True, samesite="lax")
    return redirect
```

Edit `services/bff/app/main.py` to include the router:

```python
from app.routes.auth import router as auth_router
# (existing imports + setup)

app.include_router(auth_router)
```

- [ ] **Step 9: Run test — expect pass**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py::test_login_redirects_to_github_with_pkce -v`

- [ ] **Step 10: Commit**

```bash
git add services/bff/app/auth services/bff/app/routes services/bff/app/deps.py services/bff/tests/test_pkce.py services/bff/tests/test_routes_auth.py services/bff/app/main.py
git commit -m "feat(bff): PKCE helpers + GET /login redirect to GitHub authorize"
```

---

### Task 9: BFF — `/auth/callback`, GitHub OAuth exchange, role mapping, session creation

**Files:**
- Create: `services/bff/app/auth/github_oauth.py`
- Create: `services/bff/app/auth/role_mapping.py`
- Modify: `services/bff/app/routes/auth.py`
- Create: `services/bff/tests/test_github_oauth.py`
- Create: `services/bff/tests/test_role_mapping.py`
- Modify: `services/bff/tests/test_routes_auth.py`

- [ ] **Step 1: Write failing tests for `github_oauth.py`**

```python
# services/bff/tests/test_github_oauth.py
import pytest
import respx
from httpx import Response

from app.auth.github_oauth import GitHubOAuthClient


@pytest.mark.asyncio
@respx.mock
async def test_exchange_code_for_tokens_parses_response():
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_1234",
            "refresh_token": "ghr_5678",
            "expires_in": 28800,
            "refresh_token_expires_in": 15897600,
            "token_type": "bearer",
        })
    )

    client = GitHubOAuthClient(client_id="cid", client_secret="csec")
    tokens = await client.exchange_code(code="abc", verifier="v", redirect_uri="http://localhost/cb")

    assert tokens.access_token == "ghu_1234"
    assert tokens.refresh_token == "ghr_5678"
    assert tokens.expires_at is not None


@pytest.mark.asyncio
@respx.mock
async def test_refresh_token_request():
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_new", "refresh_token": "ghr_new",
            "expires_in": 28800, "refresh_token_expires_in": 15897600, "token_type": "bearer",
        })
    )

    client = GitHubOAuthClient(client_id="cid", client_secret="csec")
    tokens = await client.refresh(refresh_token="ghr_old")

    assert tokens.access_token == "ghu_new"
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_github_oauth.py -v`

- [ ] **Step 3: Implement `services/bff/app/auth/github_oauth.py`**

```python
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from ..models import GithubTokens

_TOKEN_URL = "https://github.com/login/oauth/access_token"


class GitHubOAuthClient:
    def __init__(self, *, client_id: str, client_secret: str, http: httpx.AsyncClient | None = None):
        self._cid = client_id
        self._csec = client_secret
        self._http = http or httpx.AsyncClient(timeout=10.0)

    async def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> GithubTokens:
        return await self._post({
            "client_id": self._cid,
            "client_secret": self._csec,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })

    async def refresh(self, *, refresh_token: str) -> GithubTokens:
        return await self._post({
            "client_id": self._cid,
            "client_secret": self._csec,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        })

    async def _post(self, data: dict) -> GithubTokens:
        r = await self._http.post(_TOKEN_URL, data=data, headers={"Accept": "application/json"})
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"github oauth error: {body['error']}: {body.get('error_description')}")
        now = datetime.now(timezone.utc)
        return GithubTokens(
            access_token=body["access_token"],
            refresh_token=body.get("refresh_token"),
            expires_at=now + timedelta(seconds=int(body.get("expires_in", 28800))),
            refresh_token_expires_at=(
                now + timedelta(seconds=int(body["refresh_token_expires_in"]))
                if "refresh_token_expires_in" in body else None
            ),
        )
```

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_github_oauth.py -v`

- [ ] **Step 5: Write failing test for role mapping**

```python
# services/bff/tests/test_role_mapping.py
import pytest

from app.auth.role_mapping import map_teams_to_role


@pytest.mark.parametrize("teams,expected_role,expected_scopes", [
    (["platform-admins", "developers"], "access-admin",
     ["repo:read", "repo:write", "build:read", "build:write", "access:read", "access:write"]),
    (["devops"], "build-operator", ["repo:read", "build:read", "build:write"]),
    (["developers"], "developer", ["repo:read", "build:read"]),
    ([], "viewer", ["repo:read"]),
    (["unknown-team"], "viewer", ["repo:read"]),
])
def test_map_teams_to_role(teams, expected_role, expected_scopes):
    role, scopes = map_teams_to_role(teams)
    assert role == expected_role
    assert scopes == expected_scopes
```

- [ ] **Step 6: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_role_mapping.py -v`

- [ ] **Step 7: Implement `services/bff/app/auth/role_mapping.py`**

```python
"""Maps GitHub team membership → (internal role, scope list).

Precedence: first matching team wins, in this order:
  platform-admins > devops > developers > (anyone else → viewer)
"""
from __future__ import annotations

_ROLE_TABLE: list[tuple[str, str, list[str]]] = [
    ("platform-admins", "access-admin",
     ["repo:read", "repo:write", "build:read", "build:write", "access:read", "access:write"]),
    ("devops",          "build-operator",
     ["repo:read", "build:read", "build:write"]),
    ("developers",      "developer",
     ["repo:read", "build:read"]),
]

_DEFAULT_ROLE = ("viewer", ["repo:read"])


def map_teams_to_role(team_slugs: list[str]) -> tuple[str, list[str]]:
    for team, role, scopes in _ROLE_TABLE:
        if team in team_slugs:
            return role, scopes
    role, scopes = _DEFAULT_ROLE
    return role, scopes
```

- [ ] **Step 8: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_role_mapping.py -v`

- [ ] **Step 9: Write failing test for the callback route**

Append to `services/bff/tests/test_routes_auth.py`:

```python
import respx
from httpx import Response


@respx.mock
def test_auth_callback_creates_session(client, fake_store):
    # Pre-seed PKCE so the callback can pop it.
    import asyncio
    tmp = asyncio.get_event_loop().run_until_complete(
        fake_store.put_pkce(verifier="vvv", state="sss")
    )

    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(200, json={
            "access_token": "ghu_x", "refresh_token": "ghr_x",
            "expires_in": 28800, "refresh_token_expires_in": 15897600,
            "token_type": "bearer",
        })
    )
    respx.get("https://api.github.com/user").mock(
        return_value=Response(200, json={"login": "alice", "id": 42})
    )
    respx.get("https://api.github.com/user/teams").mock(
        return_value=Response(200, json=[
            {"slug": "developers", "organization": {"login": "acme"}}
        ])
    )

    r = client.get(
        "/auth/callback?code=abc&state=sss",
        cookies={"pkce_tmp": tmp},
        follow_redirects=False,
    )

    assert r.status_code == 307
    assert r.headers["location"] == "/"
    assert "sid" in r.cookies  # session cookie set
```

- [ ] **Step 10: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py::test_auth_callback_creates_session -v`

- [ ] **Step 11: Extend `services/bff/app/routes/auth.py` with the callback handler**

```python
from datetime import datetime, timezone

import httpx
from fastapi import HTTPException, Request, status
from fastapi.responses import RedirectResponse

from ..auth.github_oauth import GitHubOAuthClient
from ..auth.role_mapping import map_teams_to_role
from ..models import SessionData
from ..config import settings


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    code: str,
    state: str,
    store: SessionStore = Depends(get_session_store),
):
    tmp = request.cookies.get("pkce_tmp")
    if not tmp:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing pkce cookie")
    pkce = await store.pop_pkce(tmp)
    if pkce is None or pkce["state"] != state:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid state")

    oauth = GitHubOAuthClient(client_id=settings.github_client_id, client_secret=settings.github_client_secret)
    tokens = await oauth.exchange_code(
        code=code, verifier=pkce["verifier"],
        redirect_uri=f"{settings.public_origin}/auth/callback",
    )

    # Fetch identity + teams using the freshly obtained user token.
    async with httpx.AsyncClient(timeout=10.0, headers={
        "Authorization": f"Bearer {tokens.access_token}",
        "Accept": "application/vnd.github+json",
    }) as gh:
        u = (await gh.get("https://api.github.com/user")).json()
        teams_resp = (await gh.get("https://api.github.com/user/teams")).json()
    team_slugs = [t["slug"] for t in teams_resp]

    role, scopes = map_teams_to_role(team_slugs)

    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login=u["login"], user_id=u["id"],
        roles=[role], scopes=scopes,
        tokens=tokens, created_at=now, expires_at=tokens.expires_at,
    )
    sid = await store.create(sess)

    resp = RedirectResponse(url="/", status_code=307)
    cookie_kwargs: dict = {"httponly": True, "samesite": "lax", "max_age": settings.session_ttl_seconds}
    if settings.env == "prod":
        cookie_kwargs["secure"] = True
    resp.set_cookie(settings.session_cookie_name, sid, **cookie_kwargs)
    resp.delete_cookie("pkce_tmp")
    return resp
```

- [ ] **Step 12: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py -v`
Expected: 2 passing.

- [ ] **Step 13: Commit**

```bash
git add services/bff/app/auth/github_oauth.py services/bff/app/auth/role_mapping.py services/bff/app/routes/auth.py services/bff/tests/test_github_oauth.py services/bff/tests/test_role_mapping.py services/bff/tests/test_routes_auth.py
git commit -m "feat(bff): /auth/callback — token exchange, team→role mapping, session creation"
```

---

### Task 10: BFF — `/me` and `/logout`

**Files:**
- Modify: `services/bff/app/routes/auth.py`
- Modify: `services/bff/tests/test_routes_auth.py`

- [ ] **Step 1: Write failing tests**

Append to `services/bff/tests/test_routes_auth.py`:

```python
def test_me_returns_401_without_session(client):
    r = client.get("/me")
    assert r.status_code == 401


def test_me_returns_identity_with_session(client, fake_store):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.models import GithubTokens, SessionData
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    sid = asyncio.get_event_loop().run_until_complete(fake_store.create(sess))

    r = client.get("/me", cookies={"sid": sid})

    assert r.status_code == 200
    assert r.json() == {"login": "alice", "roles": ["developer"], "scopes": ["repo:read"]}


def test_logout_clears_session_and_cookie(client, fake_store):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from app.models import GithubTokens, SessionData
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=["repo:read"],
        tokens=GithubTokens(access_token="t", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    sid = asyncio.get_event_loop().run_until_complete(fake_store.create(sess))

    r = client.post("/logout", cookies={"sid": sid})

    assert r.status_code == 200
    assert asyncio.get_event_loop().run_until_complete(fake_store.get(sid)) is None
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py -v`

- [ ] **Step 3: Extend `services/bff/app/routes/auth.py`**

Append:

```python
from ..models import Me


@router.get("/me", response_model=Me)
async def me(request: Request, store: SessionStore = Depends(get_session_store)):
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "no session")
    sess = await store.get(sid)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired")
    return Me(login=sess.user_login, roles=sess.roles, scopes=sess.scopes)


@router.post("/logout")
async def logout(request: Request, store: SessionStore = Depends(get_session_store)):
    sid = request.cookies.get(settings.session_cookie_name)
    if sid:
        await store.delete(sid)
    resp = {"ok": True}
    # Cookie is cleared via Set-Cookie max-age=0 — handled by client deleting on the response side
    return resp
```

(Set-Cookie deletion handled by FastAPI Response — for simplicity we rely on TTL/explicit `delete_cookie`. Adjust to a `Response` if you want to drop the cookie immediately; left as small follow-up.)

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_routes_auth.py -v`
Expected: 5 passing.

- [ ] **Step 5: Commit**

```bash
git add services/bff/app/routes/auth.py services/bff/tests/test_routes_auth.py
git commit -m "feat(bff): GET /me + POST /logout"
```

---

## Milestone E — BFF Internal JWT and Installation Token

### Task 11: BFF — Internal JWT minter and `/.well-known/jwks.json`

**Files:**
- Create: `services/bff/app/auth/internal_jwt.py`
- Create: `services/bff/app/routes/jwks.py`
- Create: `services/bff/tests/test_internal_jwt.py`
- Create: `services/bff/tests/test_routes_jwks.py`

- [ ] **Step 1: Write failing test for the minter**

```python
# services/bff/tests/test_internal_jwt.py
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
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_internal_jwt.py -v`

- [ ] **Step 3: Implement `services/bff/app/auth/internal_jwt.py`**

```python
from __future__ import annotations

import time
from pathlib import Path

from authlib.jose import JsonWebKey, jwt


class InternalJwtMinter:
    def __init__(self, *, private_pem_path: Path, public_pem_path: Path, kid_path: Path):
        self._private_pem = Path(private_pem_path).read_bytes()
        self._public_pem = Path(public_pem_path).read_bytes()
        self._kid = Path(kid_path).read_text().strip()

    def mint(
        self,
        *,
        sub: str,
        aud: str,
        roles: list[str],
        scopes: list[str],
        session_id: str,
        request_id: str,
        ttl_seconds: int = 300,
    ) -> str:
        now = int(time.time())
        header = {"alg": "RS256", "kid": self._kid, "typ": "JWT"}
        claims = {
            "iss": "bff", "aud": aud, "sub": sub,
            "iat": now, "exp": now + ttl_seconds,
            "roles": roles, "scopes": scopes,
            "session_id": session_id, "request_id": request_id,
        }
        return jwt.encode(header, claims, self._private_pem).decode()

    def jwks(self) -> dict:
        jwk = JsonWebKey.import_key(self._public_pem, {"kid": self._kid, "use": "sig", "alg": "RS256"})
        return {"keys": [jwk.as_dict()]}
```

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_internal_jwt.py -v`

- [ ] **Step 5: Write failing test for `/.well-known/jwks.json`**

```python
# services/bff/tests/test_routes_jwks.py
def test_jwks_endpoint_returns_public_keys(client):
    r = client.get("/.well-known/jwks.json")
    assert r.status_code == 200
    body = r.json()
    assert "keys" in body
    assert body["keys"][0]["kty"] == "RSA"
```

This test needs the test fixture to wire a real (test) keypair into the app. Add to `services/bff/tests/conftest.py`:

```python
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def _seed_keys() -> Path:
    d = Path(tempfile.mkdtemp(prefix="bff-test-keys-"))
    pk = rsa.generate_private_key(65537, 2048)
    (d / "private.pem").write_bytes(pk.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))
    (d / "public.pem").write_bytes(pk.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ))
    (d / "kid").write_text("test-kid")
    return d


_keys = _seed_keys()
os.environ["BFF_INTERNAL_JWT_PRIVATE_KEY_PATH"] = str(_keys / "private.pem")
os.environ["BFF_INTERNAL_JWT_PUBLIC_KEY_PATH"]  = str(_keys / "public.pem")
os.environ["BFF_INTERNAL_JWT_KID_PATH"]         = str(_keys / "kid")
```

- [ ] **Step 6: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_routes_jwks.py -v`

- [ ] **Step 7: Implement `services/bff/app/routes/jwks.py` and wire the minter into deps**

`services/bff/app/routes/jwks.py`:

```python
from fastapi import APIRouter, Depends

from ..auth.internal_jwt import InternalJwtMinter
from ..deps import get_jwt_minter

router = APIRouter()


@router.get("/.well-known/jwks.json")
def jwks(minter: InternalJwtMinter = Depends(get_jwt_minter)):
    return minter.jwks()
```

Add to `services/bff/app/deps.py`:

```python
from .auth.internal_jwt import InternalJwtMinter

_minter: InternalJwtMinter | None = None


def get_jwt_minter() -> InternalJwtMinter:
    global _minter
    if _minter is None:
        _minter = InternalJwtMinter(
            private_pem_path=settings.internal_jwt_private_key_path,
            public_pem_path=settings.internal_jwt_public_key_path,
            kid_path=settings.internal_jwt_kid_path,
        )
    return _minter
```

Wire the router in `services/bff/app/main.py`:

```python
from app.routes.jwks import router as jwks_router
app.include_router(jwks_router)
```

- [ ] **Step 8: Run — expect pass**

Run: `cd services/bff && python -m pytest -v`
Expected: all BFF tests pass.

- [ ] **Step 9: Commit**

```bash
git add services/bff
git commit -m "feat(bff): internal JWT minter + GET /.well-known/jwks.json"
```

---

### Task 12: BFF — App JWT, installation token mint with Redis cache, `/internal/installation-token`

**Files:**
- Create: `services/bff/app/auth/app_jwt.py`
- Create: `services/bff/app/auth/installation_token.py`
- Create: `services/bff/app/routes/internal.py`
- Create: `services/bff/tests/test_app_jwt.py`
- Create: `services/bff/tests/test_installation_token.py`
- Create: `services/bff/tests/test_routes_internal.py`

- [ ] **Step 1: Write failing test for App JWT**

```python
# services/bff/tests/test_app_jwt.py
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
    assert claims["exp"] - claims["iat"] <= 600  # ≤ 10 min, per GitHub spec
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_app_jwt.py -v`

- [ ] **Step 3: Implement `services/bff/app/auth/app_jwt.py`**

```python
from __future__ import annotations

import time
from pathlib import Path

from authlib.jose import jwt


class AppJwtSigner:
    """Signs short-lived JWTs identifying our GitHub App. Used only to mint installation tokens."""

    def __init__(self, *, app_id: str, private_key_path: Path):
        self._app_id = app_id
        self._pem = Path(private_key_path).read_bytes()

    def sign(self, ttl_seconds: int = 540) -> str:
        # GitHub allows up to 600s; we choose 540s to leave clock-skew headroom.
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {"iat": now - 30, "exp": now + ttl_seconds, "iss": self._app_id}
        return jwt.encode(header, claims, self._pem).decode()
```

- [ ] **Step 4: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_app_jwt.py -v`

- [ ] **Step 5: Write failing test for the installation-token mint with caching**

```python
# services/bff/tests/test_installation_token.py
from datetime import datetime, timedelta, timezone

import fakeredis.aioredis
import pytest
import respx
from httpx import Response

from app.auth.app_jwt import AppJwtSigner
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
    t2 = await store.get_token()  # cached

    assert t1.token == "ghs_abc"
    assert t2.token == "ghs_abc"
    # respx should record a single network call thanks to caching
    assert respx.calls.call_count == 1
```

- [ ] **Step 6: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_installation_token.py -v`

- [ ] **Step 7: Implement `services/bff/app/auth/installation_token.py`**

```python
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Protocol

import httpx
import redis.asyncio as aioredis
from pydantic import BaseModel

_CACHE_KEY = "installation_token"


class _Signer(Protocol):
    def sign(self) -> str: ...


class InstallationToken(BaseModel):
    token: str
    expires_at: datetime


class InstallationTokenStore:
    def __init__(
        self,
        *,
        redis: aioredis.Redis,
        signer: _Signer,
        installation_id: str,
        http: httpx.AsyncClient | None = None,
    ):
        self._r = redis
        self._signer = signer
        self._installation_id = installation_id
        self._http = http or httpx.AsyncClient(timeout=10.0)

    async def get_token(self) -> InstallationToken:
        raw = await self._r.get(_CACHE_KEY)
        if raw:
            tok = InstallationToken.model_validate_json(raw)
            if tok.expires_at > datetime.now(timezone.utc):
                return tok

        tok = await self._mint()
        ttl = int((tok.expires_at - datetime.now(timezone.utc)).total_seconds()) - 60
        await self._r.set(_CACHE_KEY, tok.model_dump_json(), ex=max(ttl, 60))
        return tok

    async def _mint(self) -> InstallationToken:
        url = f"https://api.github.com/app/installations/{self._installation_id}/access_tokens"
        r = await self._http.post(url, headers={
            "Authorization": f"Bearer {self._signer.sign()}",
            "Accept": "application/vnd.github+json",
        })
        r.raise_for_status()
        body = r.json()
        return InstallationToken(
            token=body["token"],
            expires_at=datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00")),
        )
```

- [ ] **Step 8: Run — expect pass**

Run: `cd services/bff && python -m pytest tests/test_installation_token.py -v`

- [ ] **Step 9: Write failing test for `/internal/installation-token` endpoint**

```python
# services/bff/tests/test_routes_internal.py
import time
from authlib.jose import jwt


def test_internal_endpoint_requires_internal_scope(client):
    r = client.post("/internal/installation-token", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code in (401, 403)


def test_internal_endpoint_with_valid_internal_jwt(client, monkeypatch):
    """The endpoint authenticates the caller via the BFF's OWN internal-JWT keys and
    requires scope 'internal:installation-token:read'."""
    # We sign a token with the in-test BFF keys (seeded in conftest), audience='bff'.
    from app.deps import get_jwt_minter, get_installation_token_store
    minter = get_jwt_minter()
    token = minter.mint(
        sub="repo-service", aud="bff",
        roles=["service"], scopes=["internal:installation-token:read"],
        session_id="-", request_id="-", ttl_seconds=60,
    )

    class _Stub:
        async def get_token(self):
            from app.auth.installation_token import InstallationToken
            from datetime import datetime, timezone, timedelta
            return InstallationToken(token="ghs_stub", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))

    client.app.dependency_overrides[get_installation_token_store] = lambda: _Stub()

    r = client.post("/internal/installation-token", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"] == "ghs_stub"
    assert "expires_at" in body
```

- [ ] **Step 10: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_routes_internal.py -v`

- [ ] **Step 11: Add dep + route**

Add to `services/bff/app/deps.py`:

```python
from .auth.app_jwt import AppJwtSigner
from .auth.installation_token import InstallationTokenStore

_inst_store: InstallationTokenStore | None = None


def get_installation_token_store() -> InstallationTokenStore:
    global _inst_store, _redis
    if _inst_store is None:
        if _redis is None:
            _redis = aioredis.from_url(settings.redis_url, decode_responses=False)
        signer = AppJwtSigner(
            app_id=settings.github_app_id,
            private_key_path=settings.github_app_private_key_path,
        )
        _inst_store = InstallationTokenStore(
            redis=_redis,
            signer=signer,
            installation_id=settings.github_installation_id,
        )
    return _inst_store
```

Create `services/bff/app/routes/internal.py`:

```python
from fastapi import APIRouter, Depends, HTTPException, Header, status

from internal_auth import JwtVerifier, JwtVerifyError, auth_required

from ..auth.installation_token import InstallationTokenStore
from ..deps import get_installation_token_store, get_jwt_minter
from ..auth.internal_jwt import InternalJwtMinter

router = APIRouter()


def _bff_self_verifier(minter: InternalJwtMinter = Depends(get_jwt_minter)) -> JwtVerifier:
    """The internal endpoint is called BY domain services and authenticated against the BFF's OWN
    public key (audience='bff'). We construct a verifier from the in-process public PEM."""
    return JwtVerifier(static_public_pem=minter._public_pem, expected_aud="bff")  # noqa: SLF001


@router.post("/internal/installation-token")
async def installation_token(
    authorization: str = Header(default=""),
    verifier: JwtVerifier = Depends(_bff_self_verifier),
    store: InstallationTokenStore = Depends(get_installation_token_store),
):
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    try:
        principal = await verifier.verify(authorization.split(" ", 1)[1])
    except JwtVerifyError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from e
    if "internal:installation-token:read" not in principal.scopes:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "missing scope")

    tok = await store.get_token()
    return {"token": tok.token, "expires_at": tok.expires_at.isoformat()}
```

Register in `services/bff/app/main.py`:

```python
from app.routes.internal import router as internal_router
app.include_router(internal_router)
```

- [ ] **Step 12: Run — expect pass**

Run: `cd services/bff && python -m pytest -v`

- [ ] **Step 13: Commit**

```bash
git add services/bff
git commit -m "feat(bff): App JWT signer + cached installation token + POST /internal/installation-token"
```

---

### Task 13: BFF — Background task: refresh user tokens before expiry

**Files:**
- Create: `services/bff/app/tasks/__init__.py` (empty)
- Create: `services/bff/app/tasks/refresh_user_tokens.py`
- Modify: `services/bff/app/main.py`

- [ ] **Step 1: Implement the background loop**

`services/bff/app/tasks/refresh_user_tokens.py`:

```python
"""Periodically scans active sessions and refreshes GitHub user tokens 10 min before expiry.

Strategy (POC scope):
  - SCAN session:* keys every 60s
  - For each session whose access token expires in < 10 min and has a refresh token, refresh it
  - On refresh failure → delete the session (forces re-login on next request)
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from ..auth.github_oauth import GitHubOAuthClient
from ..models import SessionData
from ..redis_client import SessionStore

logger = logging.getLogger(__name__)


async def refresh_loop(
    store: SessionStore,
    oauth: GitHubOAuthClient,
    *,
    interval: int = 60,
    refresh_window: int = 600,
) -> None:
    while True:
        try:
            await _scan_once(store, oauth, refresh_window)
        except Exception:
            logger.exception("user token refresh scan failed")
        await asyncio.sleep(interval)


async def _scan_once(store: SessionStore, oauth: GitHubOAuthClient, refresh_window: int) -> None:
    now = datetime.now(timezone.utc)
    threshold = now + timedelta(seconds=refresh_window)
    async for key in store._r.scan_iter("session:*"):  # noqa: SLF001
        raw = await store._r.get(key)                  # noqa: SLF001
        if not raw:
            continue
        sess = SessionData.model_validate_json(raw)
        if sess.tokens.expires_at > threshold or not sess.tokens.refresh_token:
            continue
        try:
            new_tokens = await oauth.refresh(refresh_token=sess.tokens.refresh_token)
            sess.tokens = new_tokens
            sess.expires_at = new_tokens.expires_at
            await store._r.set(key, sess.model_dump_json(), ex=int((new_tokens.expires_at - now).total_seconds()))  # noqa: SLF001
            logger.info("refreshed user token", extra={"user": sess.user_login})
        except Exception:
            logger.exception("refresh failed; deleting session", extra={"user": sess.user_login})
            await store._r.delete(key)                # noqa: SLF001
```

- [ ] **Step 2: Wire into `services/bff/app/main.py` lifespan**

```python
import asyncio
from contextlib import asynccontextmanager

from app.auth.github_oauth import GitHubOAuthClient
from app.config import settings
from app.deps import get_session_store
from app.tasks.refresh_user_tokens import refresh_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(refresh_loop(
        get_session_store(),
        GitHubOAuthClient(client_id=settings.github_client_id, client_secret=settings.github_client_secret),
    ))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="GitHub Management Console — BFF", lifespan=lifespan)
```

- [ ] **Step 3: Smoke-test in compose**

Run:
```bash
make down && make up && docker compose -f infra/docker-compose.yml logs bff --tail=30
```
Expected: no errors at startup; the refresh task starts silently.

- [ ] **Step 4: Commit**

```bash
git add services/bff/app/tasks services/bff/app/main.py
git commit -m "feat(bff): background loop to refresh user tokens 10 min before expiry"
```

---

## Milestone F — BFF Proxy to Domain Services

### Task 14: BFF — `/api/repos|builds|access/*` proxy with internal JWT and audit log

**Files:**
- Create: `services/bff/app/routes/proxy.py`
- Create: `services/bff/tests/test_routes_proxy.py`
- Modify: `services/bff/app/main.py`

- [ ] **Step 1: Write failing test for the proxy**

```python
# services/bff/tests/test_routes_proxy.py
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
import respx
from httpx import Response

from app.models import GithubTokens, SessionData


def _seed_session(fake_store, *, scopes):
    now = datetime.now(timezone.utc)
    sess = SessionData(
        user_login="alice", user_id=1, roles=["developer"], scopes=scopes,
        tokens=GithubTokens(access_token="ghu", expires_at=now + timedelta(hours=8)),
        created_at=now, expires_at=now + timedelta(hours=8),
    )
    return asyncio.get_event_loop().run_until_complete(fake_store.create(sess))


class _StubInstStore:
    async def get_token(self):
        from datetime import datetime, timedelta, timezone

        from app.auth.installation_token import InstallationToken
        return InstallationToken(token="ghs_stub", expires_at=datetime.now(timezone.utc) + timedelta(hours=1))


@pytest.fixture(autouse=True)
def _stub_inst_store(client):
    from app.deps import get_installation_token_store
    client.app.dependency_overrides[get_installation_token_store] = lambda: _StubInstStore()
    yield


@respx.mock
def test_proxy_repos_get_forwards_with_internal_jwt(client, fake_store):
    sid = _seed_session(fake_store, scopes=["repo:read"])

    route = respx.get("http://repo-service:8081/repos").mock(
        return_value=Response(200, json=[{"id": 1, "name": "demo"}])
    )

    r = client.get("/api/repos/repos", cookies={"sid": sid})

    assert r.status_code == 200
    assert r.json() == [{"id": 1, "name": "demo"}]
    # The forwarded request must include an Authorization header AND the installation token.
    fwd = route.calls.last.request.headers
    assert fwd.get("authorization", "").startswith("Bearer ")
    assert fwd.get("x-installation-token") == "ghs_stub"


def test_proxy_without_session_returns_401(client):
    r = client.get("/api/repos/repos")
    assert r.status_code == 401


def test_proxy_without_scope_returns_403_locally(client, fake_store):
    """The BFF doesn't pre-check scopes (services do), but if the session has no relevant
    scopes the proxy still forwards and the service would 403. For UI feedback we DO
    pre-check at the BFF: missing the broad scope (`repo:*`) → 403."""
    sid = _seed_session(fake_store, scopes=["access:read"])
    r = client.get("/api/repos/repos", cookies={"sid": sid})
    assert r.status_code == 403
```

- [ ] **Step 2: Run — expect failure**

Run: `cd services/bff && python -m pytest tests/test_routes_proxy.py -v`

- [ ] **Step 3: Implement `services/bff/app/routes/proxy.py`**

```python
from __future__ import annotations

import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from ..auth.installation_token import InstallationTokenStore
from ..auth.internal_jwt import InternalJwtMinter
from ..config import settings
from ..db import AuditEvent
from ..deps import get_installation_token_store, get_jwt_minter, get_session_store
from ..models import SessionData
from ..redis_client import SessionStore

router = APIRouter()

_TARGETS = {
    "repos":  ("repo:",   settings.repo_service_url,   "repo-service"),
    "builds": ("build:",  settings.build_service_url,  "build-service"),
    "access": ("access:", settings.access_service_url, "access-service"),
}

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


async def _require_session(request: Request, store: SessionStore) -> SessionData:
    sid = request.cookies.get(settings.session_cookie_name)
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "no session")
    sess = await store.get(sid)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired")
    return sess


@router.api_route("/api/{target}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(
    target: str,
    path: str,
    request: Request,
    store: SessionStore = Depends(get_session_store),
    minter: InternalJwtMinter = Depends(get_jwt_minter),
    inst_store: "InstallationTokenStore" = Depends(get_installation_token_store),
):
    if target not in _TARGETS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown target")
    scope_prefix, base_url, audience = _TARGETS[target]

    sess = await _require_session(request, store)

    # Pre-check: caller must have at least one scope in the target's namespace.
    if not any(s.startswith(scope_prefix) for s in sess.scopes):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"missing scopes for {target}")

    rid = uuid.uuid4()
    token = minter.mint(
        sub=sess.user_login, aud=audience,
        roles=sess.roles, scopes=sess.scopes,
        session_id=request.cookies.get(settings.session_cookie_name, ""),
        request_id=str(rid),
        ttl_seconds=300,
    )

    # Inject installation token so domain services can call GitHub without doing
    # the App-JWT dance themselves. (Spec §6.2 says they could call back into
    # /internal/installation-token; we simplify to a header hand-off here.)
    inst = await inst_store.get_token()

    url = f"{base_url}/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Request-Id": str(rid),
        "X-Installation-Token": inst.token,
        "Accept": "application/json",
    }
    body = await request.body()

    async with httpx.AsyncClient(timeout=15.0) as h:
        resp = await h.request(
            request.method, url, params=request.query_params, headers=headers, content=body,
        )

    # Audit writes.
    if request.method in _WRITE_METHODS:
        from ..main import db  # local import to avoid circular
        await db.write_audit(AuditEvent(
            request_id=rid, user_login=sess.user_login,
            action=f"{target}.{request.method.lower()}",
            resource=path,
            result="success" if resp.status_code < 400 else "error",
            metadata={"status_code": resp.status_code},
        ))

    return Response(
        content=resp.content,
        status_code=resp.status_code,
        headers={k: v for k, v in resp.headers.items() if k.lower() not in {"content-length", "content-encoding", "transfer-encoding"}},
        media_type=resp.headers.get("content-type"),
    )
```

Register in `services/bff/app/main.py`:

```python
from app.routes.proxy import router as proxy_router
app.include_router(proxy_router)
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd services/bff && python -m pytest tests/test_routes_proxy.py -v`

- [ ] **Step 5: Commit**

```bash
git add services/bff
git commit -m "feat(bff): /api/{repos,builds,access}/* proxy with internal JWT + audit on writes"
```

---

## Milestone G — Domain Services

### Task 15: Repo Service (full slice, end-to-end)

This task establishes the **pattern** the next two tasks (Build, Access) repeat verbatim. Read it fully before starting Tasks 16–17.

**Files:**
- Create: `services/repo/Dockerfile`
- Create: `services/repo/pyproject.toml`
- Create: `services/repo/app/__init__.py` (empty)
- Create: `services/repo/app/main.py`
- Create: `services/repo/app/config.py`
- Create: `services/repo/app/deps.py`
- Create: `services/repo/app/github_client.py`
- Create: `services/repo/app/routes.py`
- Create: `services/repo/app/models.py`
- Create: `services/repo/tests/__init__.py` (empty)
- Create: `services/repo/tests/conftest.py`
- Create: `services/repo/tests/test_github_client.py`
- Create: `services/repo/tests/test_routes.py`

- [ ] **Step 1: Create `services/repo/pyproject.toml`**

```toml
[project]
name = "repo-service"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "httpx>=0.27",
  "pydantic>=2.7",
  "pydantic-settings>=2.4",
  "internal-auth @ file:///app/shared",
]

[project.optional-dependencies]
test = ["pytest>=8", "pytest-asyncio>=0.23", "respx>=0.21"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["app*"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
```

- [ ] **Step 2: Create `services/repo/Dockerfile`**

```dockerfile
FROM python:3.12-slim
WORKDIR /app

COPY services/shared /app/shared
COPY services/repo/pyproject.toml /app/

RUN pip install --no-cache-dir -e /app/shared && \
    pip install --no-cache-dir -e .

COPY services/repo/app /app/app

EXPOSE 8081
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8081", "--reload"]
```

- [ ] **Step 3: Implement `services/repo/app/config.py`**

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="REPO_", extra="ignore")

    bff_url: str = "http://bff:8080"
    jwks_url: str = "http://bff:8080/.well-known/jwks.json"
    audience: str = "repo-service"
    target_org: str = "acme"  # the org our App is installed on; override via env


settings = Settings()
```

- [ ] **Step 4: Implement `services/repo/app/models.py`**

```python
from pydantic import BaseModel


class RepoSummary(BaseModel):
    id: int
    name: str
    full_name: str
    private: bool
    default_branch: str
    archived: bool


class CreateRepoRequest(BaseModel):
    name: str
    description: str | None = None
    private: bool = True


class RepoDetail(RepoSummary):
    description: str | None = None
    html_url: str
```

- [ ] **Step 5: Skip `installation_token_client.py` for Phase 1**

The original spec §6.2 had domain services calling back into the BFF's `/internal/installation-token` endpoint to obtain a token. The plan instead has the **BFF inject the installation token into proxied requests via the `X-Installation-Token` header** (already implemented in Task 14). Services read the token from that header — no extra round-trip, App private key still stays in BFF.

So this file is not needed in Phase 1. Leave it out. The `/internal/installation-token` endpoint built in Task 12 still exists and will be useful in Phase 2 for webhook handlers and background jobs that have no proxied request to read the header from.

- [ ] **Step 6: Implement `services/repo/app/github_client.py`**

```python
from __future__ import annotations

import httpx

from .config import settings
from .models import RepoSummary, RepoDetail, CreateRepoRequest

_API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, installation_token: str, http: httpx.AsyncClient | None = None):
        self._token = installation_token
        self._http = http or httpx.AsyncClient(timeout=15.0)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def list_repos(self) -> list[RepoSummary]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/repos", headers=self._headers())
        r.raise_for_status()
        return [RepoSummary(**self._trim(item)) for item in r.json()]

    async def get_repo(self, repo_id: int) -> RepoDetail:
        r = await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())
        r.raise_for_status()
        return RepoDetail(**self._trim(r.json()))

    async def create_repo(self, req: CreateRepoRequest) -> RepoDetail:
        r = await self._http.post(
            f"{_API}/orgs/{settings.target_org}/repos",
            json={"name": req.name, "description": req.description, "private": req.private},
            headers=self._headers(),
        )
        if r.status_code >= 400:
            raise GitHubError(f"create failed: {r.status_code} {r.text}")
        return RepoDetail(**self._trim(r.json()))

    async def archive_repo(self, repo_id: int) -> None:
        # First we need to resolve owner/name to call PATCH /repos/{owner}/{repo}
        detail = await self.get_repo(repo_id)
        owner, name = detail.full_name.split("/", 1)
        r = await self._http.patch(
            f"{_API}/repos/{owner}/{name}",
            json={"archived": True},
            headers=self._headers(),
        )
        if r.status_code >= 400:
            raise GitHubError(f"archive failed: {r.status_code} {r.text}")

    @staticmethod
    def _trim(item: dict) -> dict:
        return {
            "id": item["id"], "name": item["name"], "full_name": item["full_name"],
            "private": item["private"], "default_branch": item.get("default_branch", "main"),
            "archived": item.get("archived", False),
            "description": item.get("description"),
            "html_url": item.get("html_url", ""),
        }
```

- [ ] **Step 7: Implement `services/repo/app/deps.py`**

```python
from fastapi import Header, HTTPException, status

from internal_auth import JwtVerifier

from .config import settings
from .github_client import GitHubClient


_verifier: JwtVerifier | None = None


def get_verifier() -> JwtVerifier:
    global _verifier
    if _verifier is None:
        _verifier = JwtVerifier(jwks_url=settings.jwks_url, expected_aud=settings.audience)
    return _verifier


def get_github_client(x_installation_token: str = Header(default="")) -> GitHubClient:
    if not x_installation_token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "missing X-Installation-Token header")
    return GitHubClient(installation_token=x_installation_token)
```

- [ ] **Step 8: Implement `services/repo/app/routes.py`**

```python
from fastapi import APIRouter, Depends

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import CreateRepoRequest, RepoDetail, RepoSummary

router = APIRouter()


@router.get("/repos", response_model=list[RepoSummary],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["repo:read"]))])
async def list_repos(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_repos()


@router.get("/repos/{repo_id}", response_model=RepoDetail,
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["repo:read"]))])
async def get_repo(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.get_repo(repo_id)


@router.post("/repos", response_model=RepoDetail, status_code=201,
             dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["repo:write"]))])
async def create_repo(req: CreateRepoRequest, gh: GitHubClient = Depends(get_github_client)):
    try:
        return await gh.create_repo(req)
    except GitHubError as e:
        from fastapi import HTTPException, status
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.post("/repos/{repo_id}/archive", status_code=204,
             dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["repo:write"]))])
async def archive_repo(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.archive_repo(repo_id)
    except GitHubError as e:
        from fastapi import HTTPException, status
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return None
```

> **Note on the decorator pattern above:** FastAPI's `Depends(lambda v=Depends(...): ...)` looks awkward but is correct: it wires the JWKS-backed verifier (a singleton) into the per-request `auth_required` factory. If you find a cleaner pattern (e.g., binding the verifier once at module import and passing the bound dep), feel free to refactor — the test suite is the contract.

- [ ] **Step 9: Implement `services/repo/app/main.py`**

```python
import logging

from fastapi import FastAPI
from pythonjsonlogger import jsonlogger

from app.routes import router

logger = logging.getLogger()
if not logger.handlers:
    h = logging.StreamHandler()
    h.setFormatter(jsonlogger.JsonFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(h)
logger.setLevel(logging.INFO)

app = FastAPI(title="Repo Service")
app.include_router(router)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}
```

- [ ] **Step 10: Write failing tests for the GitHub client**

```python
# services/repo/tests/test_github_client.py
import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient
from app.models import CreateRepoRequest


@pytest.mark.asyncio
@respx.mock
async def test_list_repos_trims_response():
    respx.get("https://api.github.com/orgs/acme/repos").mock(
        return_value=Response(200, json=[
            {"id": 1, "name": "demo", "full_name": "acme/demo", "private": False,
             "default_branch": "main", "archived": False, "description": None, "html_url": "x",
             "extra_field": "ignored"},
        ])
    )

    gh = GitHubClient("token")
    result = await gh.list_repos()

    assert len(result) == 1
    assert result[0].name == "demo"


@pytest.mark.asyncio
@respx.mock
async def test_create_repo_posts_payload():
    route = respx.post("https://api.github.com/orgs/acme/repos").mock(
        return_value=Response(201, json={
            "id": 2, "name": "new", "full_name": "acme/new", "private": True,
            "default_branch": "main", "archived": False, "description": "x", "html_url": "u",
        })
    )

    gh = GitHubClient("token")
    await gh.create_repo(CreateRepoRequest(name="new", private=True))

    assert route.calls.last.request.read() == b'{"name":"new","description":null,"private":true}'
```

- [ ] **Step 11: Write failing tests for the routes (with shared-auth verifier mocked)**

```python
# services/repo/tests/test_routes.py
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
        static_public_pem=pub, expected_aud="repo-service"
    )
    try:
        yield TestClient(app), priv
    finally:
        app.dependency_overrides.clear()


def _token(priv, scopes):
    h = {"alg": "RS256", "kid": "k", "typ": "JWT"}
    c = {"iss": "bff", "aud": "repo-service", "sub": "alice",
         "iat": int(time.time()), "exp": int(time.time()) + 60,
         "roles": [], "scopes": scopes, "session_id": "s", "request_id": "r"}
    return jwt.encode(h, c, priv).decode()


@respx.mock
def test_list_repos_succeeds_with_scope(client):
    c, priv = client
    respx.get("https://api.github.com/orgs/acme/repos").mock(
        return_value=Response(200, json=[])
    )
    r = c.get("/repos", headers={
        "Authorization": f"Bearer {_token(priv, ['repo:read'])}",
        "X-Installation-Token": "ghs_test",
    })
    assert r.status_code == 200


def test_list_repos_403_without_scope(client):
    c, priv = client
    r = c.get("/repos", headers={
        "Authorization": f"Bearer {_token(priv, ['repo:write'])}",  # write but not read
        "X-Installation-Token": "ghs_test",
    })
    assert r.status_code == 403


def test_list_repos_400_without_installation_token(client):
    c, priv = client
    r = c.get("/repos", headers={"Authorization": f"Bearer {_token(priv, ['repo:read'])}"})
    assert r.status_code == 400
```

- [ ] **Step 12: Run tests — expect pass**

Run:
```bash
cd services/repo && pip install -e ../shared && pip install -e .[test] && python -m pytest -v
```
Expected: 5 passing.

- [ ] **Step 13: Add repo-service to docker-compose**

Edit `infra/docker-compose.yml`, append:

```yaml
  repo-service:
    build:
      context: ..
      dockerfile: services/repo/Dockerfile
    environment:
      REPO_BFF_URL: http://bff:8080
      REPO_JWKS_URL: http://bff:8080/.well-known/jwks.json
      REPO_TARGET_ORG: ${TARGET_ORG:-acme}
    volumes:
      - ../services/repo/app:/app/app:ro
    ports:
      - "8081:8081"
    depends_on:
      - bff
```

- [ ] **Step 14: End-to-end smoke from the host**

Run:
```bash
make down && make up
sleep 5
curl -s http://localhost:8081/healthz
```
Expected: `{"status":"ok"}`

- [ ] **Step 15: Commit**

```bash
git add services/repo services/bff/app/routes/proxy.py infra/docker-compose.yml
git commit -m "feat(repo): full repo service — list/get/create/archive with internal JWT + installation token header"
```

---

### Task 16: Build Service

Same pattern as Repo Service. Layout-by-layout copy with different endpoints.

**Files:** mirror of `services/repo/` under `services/build/` (substitute names).

- [ ] **Step 1: Copy the repo-service tree as a starting point**

```bash
cp -r services/repo services/build
```

- [ ] **Step 2: Rename project + port**

- Edit `services/build/pyproject.toml`: change `name = "repo-service"` → `name = "build-service"`.
- Edit `services/build/Dockerfile`: replace `services/repo` → `services/build`; `EXPOSE 8081` → `EXPOSE 8082`; `--port 8081` → `--port 8082`.
- Edit `services/build/app/config.py`: change `env_prefix="REPO_"` → `env_prefix="BUILD_"`, `audience: str = "repo-service"` → `audience: str = "build-service"`.

- [ ] **Step 3: Replace `app/models.py` with build models**

```python
from pydantic import BaseModel


class Workflow(BaseModel):
    id: int
    name: str
    path: str
    state: str


class WorkflowRun(BaseModel):
    id: int
    name: str
    status: str           # 'queued' | 'in_progress' | 'completed'
    conclusion: str | None
    created_at: str
    actor_login: str
```

- [ ] **Step 4: Replace `app/github_client.py`**

```python
from __future__ import annotations

import httpx

from .config import settings
from .models import Workflow, WorkflowRun

_API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, installation_token: str, http: httpx.AsyncClient | None = None):
        self._token = installation_token
        self._http = http or httpx.AsyncClient(timeout=15.0)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _repo_full_name(self, repo_id: int) -> str:
        r = await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())
        r.raise_for_status()
        return r.json()["full_name"]

    async def list_workflows(self, repo_id: int) -> list[Workflow]:
        full = await self._repo_full_name(repo_id)
        r = await self._http.get(f"{_API}/repos/{full}/actions/workflows", headers=self._headers())
        r.raise_for_status()
        return [Workflow(**{k: w[k] for k in ("id", "name", "path", "state")})
                for w in r.json().get("workflows", [])]

    async def list_runs(self, repo_id: int) -> list[WorkflowRun]:
        full = await self._repo_full_name(repo_id)
        r = await self._http.get(f"{_API}/repos/{full}/actions/runs?per_page=20", headers=self._headers())
        r.raise_for_status()
        return [WorkflowRun(
            id=run["id"], name=run.get("name") or run["display_title"],
            status=run["status"], conclusion=run.get("conclusion"),
            created_at=run["created_at"],
            actor_login=(run.get("triggering_actor") or {}).get("login", "unknown"),
        ) for run in r.json().get("workflow_runs", [])]

    async def rerun(self, repo_id: int, run_id: int) -> None:
        full = await self._repo_full_name(repo_id)
        r = await self._http.post(f"{_API}/repos/{full}/actions/runs/{run_id}/rerun", headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"rerun failed: {r.status_code} {r.text}")

    async def cancel(self, repo_id: int, run_id: int) -> None:
        full = await self._repo_full_name(repo_id)
        r = await self._http.post(f"{_API}/repos/{full}/actions/runs/{run_id}/cancel", headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"cancel failed: {r.status_code} {r.text}")
```

- [ ] **Step 5: Replace `app/routes.py`**

```python
from fastapi import APIRouter, Depends, HTTPException, status

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import Workflow, WorkflowRun

router = APIRouter()


@router.get("/repos/{repo_id}/workflows", response_model=list[Workflow],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["build:read"]))])
async def list_workflows(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_workflows(repo_id)


@router.get("/repos/{repo_id}/runs", response_model=list[WorkflowRun],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["build:read"]))])
async def list_runs(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_runs(repo_id)


@router.post("/repos/{repo_id}/runs/{run_id}/rerun", status_code=204,
             dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["build:write"]))])
async def rerun(repo_id: int, run_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.rerun(repo_id, run_id)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.post("/repos/{repo_id}/runs/{run_id}/cancel", status_code=204,
             dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["build:write"]))])
async def cancel(repo_id: int, run_id: int, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.cancel(repo_id, run_id)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
```

- [ ] **Step 6: Update `app/main.py` title**

Change `app = FastAPI(title="Repo Service")` → `app = FastAPI(title="Build Service")`.

- [ ] **Step 7: Replace tests**

`services/build/tests/test_github_client.py`:

```python
import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient


@pytest.mark.asyncio
@respx.mock
async def test_list_workflows_trims_response():
    respx.get("https://api.github.com/repositories/1").mock(
        return_value=Response(200, json={"full_name": "acme/demo"}))
    respx.get("https://api.github.com/repos/acme/demo/actions/workflows").mock(
        return_value=Response(200, json={"workflows": [
            {"id": 99, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active", "ignored": True},
        ]})
    )
    gh = GitHubClient("t")
    result = await gh.list_workflows(1)
    assert len(result) == 1 and result[0].id == 99 and result[0].state == "active"


@pytest.mark.asyncio
@respx.mock
async def test_rerun_calls_correct_endpoint():
    respx.get("https://api.github.com/repositories/1").mock(
        return_value=Response(200, json={"full_name": "acme/demo"}))
    route = respx.post("https://api.github.com/repos/acme/demo/actions/runs/77/rerun").mock(
        return_value=Response(201))
    gh = GitHubClient("t")
    await gh.rerun(1, 77)
    assert route.calls.call_count == 1
```

`services/build/tests/test_routes.py` — copy from `services/repo/tests/test_routes.py` and substitute:
- `expected_aud="repo-service"` → `expected_aud="build-service"`
- `aud: "repo-service"` → `aud: "build-service"`
- replace the three `respx.get` setups + the endpoint paths to match build endpoints (`/repos/1/workflows`, scope `build:read`, etc.).

Sample test cases:

```python
# in services/build/tests/test_routes.py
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
```

- [ ] **Step 8: Run tests — expect pass**

Run: `cd services/build && pip install -e ../shared && pip install -e .[test] && python -m pytest -v`

- [ ] **Step 9: Add build-service to docker-compose**

```yaml
  build-service:
    build:
      context: ..
      dockerfile: services/build/Dockerfile
    environment:
      BUILD_BFF_URL: http://bff:8080
      BUILD_JWKS_URL: http://bff:8080/.well-known/jwks.json
      BUILD_TARGET_ORG: ${TARGET_ORG:-acme}
    volumes:
      - ../services/build/app:/app/app:ro
    ports:
      - "8082:8082"
    depends_on:
      - bff
```

- [ ] **Step 10: Smoke-test**

Run: `make down && make up && curl -s http://localhost:8082/healthz`
Expected: `{"status":"ok"}`

- [ ] **Step 11: Commit**

```bash
git add services/build infra/docker-compose.yml
git commit -m "feat(build): build service — list workflows/runs + rerun/cancel"
```

---

### Task 17: Access Service

**Files:** mirror of `services/repo/` under `services/access/` (substitute names).

- [ ] **Step 1: Copy and rename**

```bash
cp -r services/repo services/access
```

Edit `services/access/pyproject.toml`: name → `"access-service"`.
Edit `services/access/Dockerfile`: paths `repo` → `access`, port 8081 → 8083.
Edit `services/access/app/config.py`: `env_prefix="ACCESS_"`, `audience="access-service"`.
Edit `services/access/app/main.py`: title → `"Access Service"`.

- [ ] **Step 2: Replace `app/models.py`**

```python
from pydantic import BaseModel


class OrgMember(BaseModel):
    id: int
    login: str
    type: str


class Team(BaseModel):
    id: int
    slug: str
    name: str


class Collaborator(BaseModel):
    id: int
    login: str
    permission: str       # 'admin' | 'maintain' | 'push' | 'triage' | 'pull'
```

- [ ] **Step 3: Replace `app/github_client.py`**

```python
from __future__ import annotations

import httpx

from .config import settings
from .models import Collaborator, OrgMember, Team

_API = "https://api.github.com"


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, installation_token: str, http: httpx.AsyncClient | None = None):
        self._token = installation_token
        self._http = http or httpx.AsyncClient(timeout=15.0)

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def list_members(self) -> list[OrgMember]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/members", headers=self._headers())
        r.raise_for_status()
        return [OrgMember(id=m["id"], login=m["login"], type=m["type"]) for m in r.json()]

    async def list_teams(self) -> list[Team]:
        r = await self._http.get(f"{_API}/orgs/{settings.target_org}/teams", headers=self._headers())
        r.raise_for_status()
        return [Team(id=t["id"], slug=t["slug"], name=t["name"]) for t in r.json()]

    async def add_member_to_team(self, team_id: int, username: str) -> None:
        url = f"{_API}/organizations/{settings.target_org}/team/{team_id}/memberships/{username}"
        r = await self._http.put(url, headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"add failed: {r.status_code} {r.text}")

    async def remove_member_from_team(self, team_id: int, username: str) -> None:
        url = f"{_API}/organizations/{settings.target_org}/team/{team_id}/memberships/{username}"
        r = await self._http.delete(url, headers=self._headers())
        if r.status_code >= 400:
            raise GitHubError(f"remove failed: {r.status_code} {r.text}")

    async def list_collaborators(self, repo_id: int) -> list[Collaborator]:
        # Resolve full_name
        full = (await self._http.get(f"{_API}/repositories/{repo_id}", headers=self._headers())).json()["full_name"]
        r = await self._http.get(f"{_API}/repos/{full}/collaborators", headers=self._headers())
        r.raise_for_status()
        # Permission is returned in `permissions` object; map to a single role label.
        out = []
        for c in r.json():
            perms = c.get("permissions", {})
            if perms.get("admin"): role = "admin"
            elif perms.get("maintain"): role = "maintain"
            elif perms.get("push"): role = "push"
            elif perms.get("triage"): role = "triage"
            else: role = "pull"
            out.append(Collaborator(id=c["id"], login=c["login"], permission=role))
        return out
```

Note: target_org is needed for the team URL — GitHub's `PUT /organizations/{org}/team/{team_id}/memberships/{username}` uses the org slug; we use that pattern.

- [ ] **Step 4: Replace `app/routes.py`**

```python
from fastapi import APIRouter, Depends, HTTPException, status

from internal_auth import auth_required

from .deps import get_github_client, get_verifier
from .github_client import GitHubClient, GitHubError
from .models import Collaborator, OrgMember, Team

router = APIRouter()


@router.get("/org/members", response_model=list[OrgMember],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["access:read"]))])
async def list_members(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_members()


@router.get("/org/teams", response_model=list[Team],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["access:read"]))])
async def list_teams(gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_teams()


@router.put("/teams/{team_id}/members/{username}", status_code=204,
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["access:write"]))])
async def add_member(team_id: int, username: str, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.add_member_to_team(team_id, username)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.delete("/teams/{team_id}/members/{username}", status_code=204,
               dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["access:write"]))])
async def remove_member(team_id: int, username: str, gh: GitHubClient = Depends(get_github_client)):
    try:
        await gh.remove_member_from_team(team_id, username)
    except GitHubError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.get("/repos/{repo_id}/collaborators", response_model=list[Collaborator],
            dependencies=[Depends(lambda v=Depends(get_verifier): auth_required(v, scopes=["access:read"]))])
async def list_collaborators(repo_id: int, gh: GitHubClient = Depends(get_github_client)):
    return await gh.list_collaborators(repo_id)
```

- [ ] **Step 5: Replace tests** (follow the same shape as build-service tests; substitute audience `access-service` and scopes `access:read`/`access:write`)

`services/access/tests/test_github_client.py`:

```python
import pytest
import respx
from httpx import Response

from app.github_client import GitHubClient


@pytest.mark.asyncio
@respx.mock
async def test_list_members_trims_response():
    respx.get("https://api.github.com/orgs/acme/members").mock(
        return_value=Response(200, json=[
            {"id": 1, "login": "alice", "type": "User", "ignored": "x"},
        ]))
    gh = GitHubClient("t")
    result = await gh.list_members()
    assert len(result) == 1 and result[0].login == "alice"


@pytest.mark.asyncio
@respx.mock
async def test_add_member_calls_put():
    route = respx.put("https://api.github.com/organizations/acme/team/5/memberships/alice").mock(
        return_value=Response(200, json={}))
    gh = GitHubClient("t")
    await gh.add_member_to_team(5, "alice")
    assert route.calls.call_count == 1
```

`services/access/tests/test_routes.py` — copy build-service `test_routes.py` shape; substitute audience `access-service` and use scopes `access:read` / `access:write`. Minimal tests:

```python
@respx.mock
def test_list_members_succeeds(client):
    c, priv = client
    respx.get("https://api.github.com/orgs/acme/members").mock(return_value=Response(200, json=[]))
    r = c.get("/org/members", headers={
        "Authorization": f"Bearer {_token(priv, ['access:read'])}",
        "X-Installation-Token": "t",
    })
    assert r.status_code == 200


def test_add_member_403_without_write(client):
    c, priv = client
    r = c.put("/teams/1/members/bob", headers={
        "Authorization": f"Bearer {_token(priv, ['access:read'])}",
        "X-Installation-Token": "t",
    })
    assert r.status_code == 403
```

- [ ] **Step 6: Run tests — expect pass**

Run: `cd services/access && pip install -e ../shared && pip install -e .[test] && python -m pytest -v`

- [ ] **Step 7: Add access-service to docker-compose**

```yaml
  access-service:
    build:
      context: ..
      dockerfile: services/access/Dockerfile
    environment:
      ACCESS_BFF_URL: http://bff:8080
      ACCESS_JWKS_URL: http://bff:8080/.well-known/jwks.json
      ACCESS_TARGET_ORG: ${TARGET_ORG:-acme}
    volumes:
      - ../services/access/app:/app/app:ro
    ports:
      - "8083:8083"
    depends_on:
      - bff
```

- [ ] **Step 8: Smoke-test**

Run: `make down && make up && curl -s http://localhost:8083/healthz`
Expected: `{"status":"ok"}`

- [ ] **Step 9: Commit**

```bash
git add services/access infra/docker-compose.yml
git commit -m "feat(access): access service — members/teams/add/remove/collaborators"
```

---

## Milestone H — UI

### Task 18: Vanilla-JS UI — login, tab routing, and three feature tabs

**Files:**
- Create: `web/index.html`
- Create: `web/styles.css`
- Create: `web/app.js`
- Modify: `services/bff/app/main.py` (serve `web/` as static)

- [ ] **Step 1: Implement `web/index.html`**

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>GitHub Management Console</title>
  <link rel="stylesheet" href="/static/styles.css">
</head>
<body>
  <header>
    <h1>GitHub Management Console</h1>
    <div id="userbox"></div>
  </header>

  <nav id="tabs" hidden>
    <a href="#repos" data-tab="repos">Repos</a>
    <a href="#builds" data-tab="builds">Builds</a>
    <a href="#access" data-tab="access">Access</a>
  </nav>

  <main id="content"></main>

  <template id="login-template">
    <section class="card">
      <h2>Sign in</h2>
      <p>You need to sign in with GitHub to use this console.</p>
      <a class="btn primary" href="/login">Sign in with GitHub</a>
    </section>
  </template>

  <template id="repos-template">
    <section class="card">
      <h2>Repositories</h2>
      <form id="new-repo" data-requires-scope="repo:write">
        <input name="name" placeholder="new-repo-name" required>
        <label><input type="checkbox" name="private" checked> Private</label>
        <button type="submit">Create</button>
      </form>
      <table id="repos-table">
        <thead><tr><th>Name</th><th>Visibility</th><th>Branch</th><th>Archived</th><th></th></tr></thead>
        <tbody></tbody>
      </table>
    </section>
  </template>

  <template id="builds-template">
    <section class="card">
      <h2>Builds</h2>
      <label>Repo ID: <input id="build-repo-id" type="number"></label>
      <button id="load-builds">Load</button>
      <h3>Workflows</h3>
      <ul id="workflows"></ul>
      <h3>Recent runs</h3>
      <table id="runs-table">
        <thead><tr><th>ID</th><th>Name</th><th>Status</th><th>Conclusion</th><th>Actor</th><th></th></tr></thead>
        <tbody></tbody>
      </table>
    </section>
  </template>

  <template id="access-template">
    <section class="card">
      <h2>Access</h2>
      <h3>Members</h3>
      <ul id="members"></ul>
      <h3>Teams</h3>
      <ul id="teams"></ul>
      <h3>Add user to team</h3>
      <form id="add-member" data-requires-scope="access:write">
        <input name="team_id" type="number" placeholder="Team ID" required>
        <input name="username" placeholder="username" required>
        <button type="submit">Add</button>
      </form>
    </section>
  </template>

  <script src="/static/app.js"></script>
</body>
</html>
```

- [ ] **Step 2: Implement `web/styles.css`**

```css
* { box-sizing: border-box; }
body { font-family: ui-sans-serif, system-ui, sans-serif; margin: 0; background: #f5f5f7; color: #222; }
header { display: flex; justify-content: space-between; align-items: center; padding: 1rem 2rem; background: #111; color: #fff; }
header h1 { margin: 0; font-size: 1.2rem; }
#userbox { font-size: 0.9rem; }
#userbox a { color: #fff; margin-left: 1rem; }
nav { display: flex; gap: 1rem; padding: 0.5rem 2rem; background: #fff; border-bottom: 1px solid #ddd; }
nav a { padding: 0.5rem 1rem; text-decoration: none; color: #333; border-radius: 4px; }
nav a.active { background: #111; color: #fff; }
main { padding: 1.5rem 2rem; }
.card { background: #fff; padding: 1.25rem; border-radius: 6px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); margin-bottom: 1rem; }
table { width: 100%; border-collapse: collapse; margin-top: 0.75rem; }
th, td { padding: 0.5rem; text-align: left; border-bottom: 1px solid #eee; font-size: 0.9rem; }
.btn { display: inline-block; padding: 0.5rem 0.9rem; border-radius: 4px; text-decoration: none; cursor: pointer; border: 1px solid #ccc; background: #fff; }
.btn.primary { background: #111; color: #fff; border-color: #111; }
button { padding: 0.4rem 0.8rem; border-radius: 4px; border: 1px solid #aaa; background: #fff; cursor: pointer; }
form { margin: 0.5rem 0; display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
input { padding: 0.4rem 0.6rem; border: 1px solid #ccc; border-radius: 4px; }
[hidden] { display: none !important; }
```

- [ ] **Step 3: Implement `web/app.js`**

```javascript
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

let ME = null;

async function api(path, init = {}) {
  const r = await fetch(path, { credentials: "include", ...init });
  if (r.status === 401) {
    location.href = "/login";
    throw new Error("unauthorized");
  }
  if (!r.ok) {
    const text = await r.text();
    throw new Error(`${r.status}: ${text}`);
  }
  if (r.status === 204) return null;
  return r.json();
}

async function bootstrap() {
  try {
    ME = await api("/me");
  } catch {
    return showLogin();
  }
  renderUserbox();
  $("#tabs").hidden = false;
  applyScopeGates();
  $$("#tabs a").forEach(a => a.addEventListener("click", () => setTimeout(route, 0)));
  window.addEventListener("hashchange", route);
  route();
}

function showLogin() {
  $("#content").replaceChildren($("#login-template").content.cloneNode(true));
}

function renderUserbox() {
  $("#userbox").innerHTML = `Signed in as <b>${ME.login}</b> · ${ME.roles.join(", ")}
                              <a href="#" id="logout">Log out</a>`;
  $("#logout").onclick = async (e) => {
    e.preventDefault();
    await fetch("/logout", { method: "POST", credentials: "include" });
    location.reload();
  };
}

function applyScopeGates() {
  $$("[data-requires-scope]").forEach(el => {
    const needed = el.dataset.requiresScope;
    if (!ME.scopes.includes(needed)) el.hidden = true;
  });
}

function route() {
  const tab = (location.hash || "#repos").slice(1);
  $$("#tabs a").forEach(a => a.classList.toggle("active", a.dataset.tab === tab));
  if (tab === "repos") return renderRepos();
  if (tab === "builds") return renderBuilds();
  if (tab === "access") return renderAccess();
  renderRepos();
}

async function renderRepos() {
  const tpl = $("#repos-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  applyScopeGates();
  const repos = await api("/api/repos/repos");
  const tbody = $("#repos-table tbody");
  tbody.innerHTML = "";
  for (const r of repos) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${r.full_name}</td><td>${r.private ? "private" : "public"}</td>
                    <td>${r.default_branch}</td><td>${r.archived}</td>
                    <td>${!r.archived && ME.scopes.includes("repo:write")
                        ? `<button data-archive="${r.id}">Archive</button>` : ""}</td>`;
    tbody.appendChild(tr);
  }
  $$("[data-archive]").forEach(b => b.onclick = async () => {
    await api(`/api/repos/repos/${b.dataset.archive}/archive`, { method: "POST" });
    renderRepos();
  });
  $("#new-repo")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api("/api/repos/repos", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: fd.get("name"), private: fd.get("private") === "on" }),
    });
    renderRepos();
  });
}

async function renderBuilds() {
  const tpl = $("#builds-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  $("#load-builds").onclick = async () => {
    const id = $("#build-repo-id").value;
    if (!id) return;
    const [workflows, runs] = await Promise.all([
      api(`/api/builds/repos/${id}/workflows`),
      api(`/api/builds/repos/${id}/runs`),
    ]);
    $("#workflows").innerHTML = workflows.map(w => `<li>${w.name} (${w.state})</li>`).join("");
    const tbody = $("#runs-table tbody");
    tbody.innerHTML = "";
    for (const r of runs) {
      const tr = document.createElement("tr");
      const canWrite = ME.scopes.includes("build:write");
      tr.innerHTML = `<td>${r.id}</td><td>${r.name}</td><td>${r.status}</td>
                      <td>${r.conclusion ?? ""}</td><td>${r.actor_login}</td>
                      <td>${canWrite ? `
                        <button data-rerun="${r.id}">Rerun</button>
                        <button data-cancel="${r.id}">Cancel</button>` : ""}</td>`;
      tbody.appendChild(tr);
    }
    $$("[data-rerun]").forEach(b => b.onclick = () =>
      api(`/api/builds/repos/${id}/runs/${b.dataset.rerun}/rerun`, { method: "POST" }).then(() => alert("rerun queued")));
    $$("[data-cancel]").forEach(b => b.onclick = () =>
      api(`/api/builds/repos/${id}/runs/${b.dataset.cancel}/cancel`, { method: "POST" }).then(() => alert("cancel requested")));
  };
}

async function renderAccess() {
  const tpl = $("#access-template").content.cloneNode(true);
  $("#content").replaceChildren(tpl);
  applyScopeGates();
  const [members, teams] = await Promise.all([
    api("/api/access/org/members"),
    api("/api/access/org/teams"),
  ]);
  $("#members").innerHTML = members.map(m => `<li>${m.login} (${m.type})</li>`).join("");
  $("#teams").innerHTML = teams.map(t => `<li>${t.name} — slug: ${t.slug} — id: ${t.id}</li>`).join("");
  $("#add-member")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api(`/api/access/teams/${fd.get("team_id")}/members/${fd.get("username")}`, { method: "PUT" });
    alert("added");
  });
}

bootstrap();
```

- [ ] **Step 4: Serve `web/` from the BFF**

Edit `services/bff/app/main.py`:

```python
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

app.mount("/static", StaticFiles(directory="/app/web"), name="static")


@app.get("/")
def root():
    return FileResponse("/app/web/index.html")
```

Edit `services/bff/Dockerfile` to also copy the web assets:

```dockerfile
COPY web /app/web
```

(Add this line after the existing `COPY services/bff/app /app/app`.)

Add to docker-compose `bff` volumes:

```yaml
      - ../web:/app/web:ro
```

- [ ] **Step 5: Manual browser smoke test**

Run: `make down && make up`

Open http://localhost:8080 in a browser:
- Expected: redirect to login.
- Click "Sign in with GitHub" — go through the GitHub authorize flow.
- Expected: bounce back to `/` with `sid` cookie set; `Signed in as <login>` visible.
- Click each tab and confirm data loads (Repos requires only `repo:read`; Builds/Access require the right scope).

(If you cannot complete the OAuth flow because you haven't filled in `infra/secrets/github-app.env` yet — do that now per spec §5. Run `make down && make up` to pick up the new env file.)

- [ ] **Step 6: Commit**

```bash
git add web services/bff/app/main.py services/bff/Dockerfile infra/docker-compose.yml
git commit -m "feat(ui): vanilla JS UI — login, tab routing, repos/builds/access views"
```

---

## Milestone I — Integration

### Task 19: End-to-end smoke + audit-log verification

**Files:**
- Create: `infra/scripts/seed.py`
- Create: `infra/scripts/e2e-smoke.sh`

- [ ] **Step 1: Create the seed script (optional helper)**

`infra/scripts/seed.py`:

```python
"""Creates a couple of dummy repos in the target org via the GitHub API for manual testing.
Run with: python infra/scripts/seed.py
"""
from __future__ import annotations

import os
import sys

import httpx

org = os.environ.get("TARGET_ORG", "acme")
token = os.environ.get("GITHUB_TOKEN")
if not token:
    print("Set GITHUB_TOKEN to a PAT with 'repo' scope on the test org.", file=sys.stderr)
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

for name in ("console-seed-a", "console-seed-b"):
    r = httpx.post(f"https://api.github.com/orgs/{org}/repos",
                   json={"name": name, "private": True, "auto_init": True},
                   headers=headers, timeout=15.0)
    print(name, r.status_code)
```

- [ ] **Step 2: Create the smoke-test script**

`infra/scripts/e2e-smoke.sh`:

```bash
#!/usr/bin/env bash
# Runs after the stack is up + the user has signed in via the UI (i.e., a valid sid cookie exists).
# Pass the cookie value as $1.

set -euo pipefail

SID="${1:?usage: e2e-smoke.sh <sid-cookie-value>}"
BASE="http://localhost:8080"

echo "== /me =="
curl -s -b "sid=$SID" "$BASE/me" | jq .

echo "== /api/repos/repos =="
curl -s -b "sid=$SID" "$BASE/api/repos/repos" | jq 'length'

echo "== /api/access/org/members =="
curl -s -b "sid=$SID" "$BASE/api/access/org/members" | jq 'length'

echo "== audit_events =="
docker compose -f infra/docker-compose.yml exec -T postgres \
  psql -U console -d console -c "select ts, user_login, action, result from audit_events order by ts desc limit 10"
```

- [ ] **Step 3: Full E2E walkthrough (manual)**

1. `make down && make up`
2. Open http://localhost:8080 — sign in.
3. Repos tab: list, create a repo, archive it.
4. Builds tab: enter a repo ID, list workflows + runs.
5. Access tab: list members, list teams, add a user to a team (if you have `access:write`).
6. Copy the `sid` cookie value from browser devtools, then:
   ```bash
   chmod +x infra/scripts/e2e-smoke.sh
   ./infra/scripts/e2e-smoke.sh <paste sid>
   ```
   Expected: `/me` returns identity + scopes; `/api/repos/repos` returns the array length; the audit_events table contains rows like `repo.post`, `repo.archive.post`, `access.put`, with `result='success'`.

- [ ] **Step 4: Commit**

```bash
git add infra/scripts/seed.py infra/scripts/e2e-smoke.sh
chmod +x infra/scripts/seed.py infra/scripts/e2e-smoke.sh
git commit -m "feat(infra): seed + e2e smoke scripts"
```

- [ ] **Step 5: Tag the POC milestone**

```bash
git tag -a poc-phase-1 -m "GitHub Management Console — Phase 1 POC complete"
```

---

## Self-Review Notes (filled during plan write — left here so the implementer sees them)

- **Spec §6.2 amendment:** the original "domain services call `/internal/installation-token`" path was simplified to "BFF attaches `X-Installation-Token` header when proxying". Cleaner separation, no extra hop. The `/internal/installation-token` endpoint remains for Phase 2 webhook handlers.
- **Spec §6.4 keypair:** generated by `make keys` into `infra/secrets/bff-jwt/`, mounted read-only.
- **Spec §7.2 step 2:** services do NOT fetch installation tokens; they read them from the request header. Updated per §6.2 amendment above.
- **Cookie `Secure` flag:** only added when `BFF_ENV=prod`; omitted in dev so http://localhost works.
- **Audit logging:** writes from the proxy include every `POST/PUT/DELETE/PATCH` plus login (already in `/auth/callback` if you add it — easy enhancement). Reads not audited per spec §10.
- **Test isolation:** unit tests use SQLite + fakeredis + respx; the docker-compose Postgres/Redis are used only at runtime.

---

**End of implementation plan.**
