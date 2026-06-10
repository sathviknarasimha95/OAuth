# GitHub Management Console — Design Spec

**Date:** 2026-06-10
**Status:** Draft (awaiting user review)
**Purpose:** Enterprise-grade learning POC for OAuth 2.0 authentication, JWT-bearer authorization, and GitHub App integration patterns.

---

## 1. Overview

A small enterprise-style web application that lets a signed-in GitHub user perform three categories of operations against an organization's GitHub resources:

- **Repository management** — list, view, create, archive repos.
- **Build management** — list workflows and runs, re-run, cancel.
- **Access management** — list org members and teams, manage team membership, view collaborators.

The application is intentionally split into a UI + 4 microservices to expose the auth patterns used in real enterprise GitHub tooling. It is not a production product; it is a teaching artifact whose primary deliverable is **understanding** of OAuth flows in a microservice context.

## 2. Learning Objectives

By the time this POC is running, the implementer will have hands-on experience with:

- Authorization Code + PKCE (browser → BFF → GitHub).
- JWT-bearer assertion grant (App private key → App JWT → GitHub installation token).
- Installation access tokens vs. user-to-server tokens — when to use which.
- Fine-grained GitHub App permissions vs. coarse OAuth App scopes.
- BFF (Backend-For-Frontend) pattern with HTTP-only session cookies.
- Internal RS256 JWT issuance with a `/.well-known/jwks.json` endpoint.
- Scope-based authorization at each microservice (`auth_required(scopes=[...])`).
- Token refresh for both user and installation tokens.
- Audit logging of write operations.

## 3. Out of Scope (Phase 1)

To keep the POC ship-able in 2 weekends:

- Webhook receivers (deferred to Phase 2).
- GitHub Actions secrets management.
- Branch protection rule management.
- Multi-organization support (single org install only).
- Production-grade secret management (private key mounted via docker volume; env-var path).
- Horizontal scaling, observability stack, distributed tracing.
- The original "Phase 2: build a custom IdP" idea — dropped because GitHub is the IdP; we cannot replace it for an app whose purpose is to call GitHub's API.

## 4. High-Level Architecture

```
                ┌────────────────────────────────────────┐
                │     Browser  (Vanilla JS + HTML)       │
                │     Login page · Dashboard (3 tabs)    │
                └────────────────────┬───────────────────┘
                                     │  HTTPS, session cookie (HTTP-only, SameSite=Lax)
                                     ▼
                ┌────────────────────────────────────────┐
                │   BFF / API Gateway  (FastAPI)         │
                │   - OAuth Authorization Code + PKCE    │
                │   - Session store (Redis)              │
                │   - Routes /api/* to internal services │
                │   - Mints internal RS256 JWTs          │
                │   - Exposes /.well-known/jwks.json     │
                │   - Writes audit_events to Postgres    │
                └──────┬──────────┬──────────┬───────────┘
                       │ JWT-bearer (internal)
                       ▼          ▼          ▼
              ┌──────────┐ ┌──────────┐ ┌──────────┐
              │  Repo    │ │  Build   │ │  Access  │
              │  Service │ │  Service │ │  Service │
              │ FastAPI  │ │ FastAPI  │ │ FastAPI  │
              └────┬─────┘ └────┬─────┘ └────┬─────┘
                   │            │            │
                   └────────────┼────────────┘
                                │  GitHub REST + GraphQL
                                │  (Installation Token from BFF/cache)
                                ▼
                ┌────────────────────────────────────────┐
                │           GitHub.com                   │
                │   /login/oauth/authorize  (user flow)  │
                │   /app/installations/.../access_tokens │
                │   /repos, /actions, /orgs APIs         │
                └────────────────────────────────────────┘

  Cross-cutting:  Redis (sessions, installation-token cache, JWKS cache)
                  Postgres (audit_events table)
                  docker-compose orchestrating all containers
```

## 5. GitHub App Setup (one-time, manual)

Implementer creates a GitHub App on the target org with:

- **App name:** `<unique>-mgmt-console-dev`
- **Homepage URL:** `http://localhost:8080`
- **Callback URL:** `http://localhost:8080/auth/callback`
- **Webhook:** disabled (Phase 1).
- **Permissions:**
  - Repository: `Administration: Write`, `Contents: Read`, `Actions: Write`, `Workflows: Read`
  - Organization: `Members: Write`, `Administration: Read`
- **User permissions:** `Email addresses: Read` (for displaying the signed-in user).
- **Where can this app be installed:** Only this account (the test org).
- **Expire user authorization tokens:** **enabled** (required for the refresh-token flow in 6.6; without it, user tokens never expire and refresh_token is not issued).
- **Request user authorization (OAuth) during installation:** enabled (so the install flow doubles as the first sign-in).

Generated artifacts placed in `infra/secrets/` (gitignored):
- `github-app-private-key.pem` — RSA private key for App JWT signing.
- `github-app.env` — `APP_ID`, `CLIENT_ID`, `CLIENT_SECRET`, `INSTALLATION_ID` (looked up once after install), `WEBHOOK_SECRET` (set but unused in Phase 1).

## 6. Authentication & Authorization

### 6.1 User Login Flow (Authorization Code + PKCE)

1. Browser hits `GET /login` on BFF.
2. BFF generates `code_verifier`, computes `code_challenge` (SHA-256, base64url), stores `code_verifier` and a CSRF `state` keyed by a temporary session ID in Redis (TTL 10 min).
3. BFF redirects browser to `https://github.com/login/oauth/authorize?client_id=…&redirect_uri=…&state=…&code_challenge=…&code_challenge_method=S256`.
4. User authorizes on GitHub. GitHub redirects back to `/auth/callback?code=…&state=…`.
5. BFF validates `state`, fetches `code_verifier` from Redis.
6. BFF POSTs to `https://github.com/login/oauth/access_token` with `code`, `client_id`, `client_secret`, `code_verifier`.
7. GitHub returns `{ access_token, refresh_token, expires_in, refresh_token_expires_in }` (user-to-server token, ~8h).
8. BFF calls `GET /user` and `GET /user/memberships/orgs` to load identity + team membership for role mapping (see 6.3).
9. BFF creates a server-side session in Redis: `session:{id} → { user, roles, github_user_token, github_refresh_token, expires_at }`. TTL = 8h.
10. BFF sets `Set-Cookie: sid={id}; HttpOnly; SameSite=Lax`. **`Secure` is added when `ENV=prod`**; omitted for local HTTP dev so the cookie actually survives the redirect on `http://localhost`.
11. Browser is redirected to `/dashboard`.

### 6.2 App JWT and Installation Token Lifecycle

- **App JWT:** Each microservice (Repo/Build/Access) needs an installation token to call GitHub. The cleanest pattern: **BFF mints installation tokens centrally** and exposes an internal endpoint `POST /internal/installation-token` returning a cached or freshly minted token.
- **Why centralize:** the App's private key only lives in BFF. Domain services never touch private key material.
- **Minting flow inside BFF:**
  1. Build JWT with claims `{ iat, exp (≤ 10 min), iss: APP_ID }`, sign with App private key (RS256).
  2. POST to `https://api.github.com/app/installations/{installation_id}/access_tokens` with `Authorization: Bearer <app_jwt>`.
  3. Cache the returned `{ token, expires_at }` in Redis (TTL = `expires_at - 60s`).
- Domain services call BFF's `/internal/installation-token` (authenticated by internal JWT, scope `internal:installation-token:read`) instead of GitHub directly for token minting.

### 6.3 Internal Role Mapping

At login (step 8 above), BFF computes the user's roles from GitHub team membership:

| GitHub team in target org | Internal role | Scopes granted |
|---|---|---|
| `platform-admins`         | `access-admin`   | `repo:read`, `repo:write`, `build:read`, `build:write`, `access:read`, `access:write` |
| `devops`                  | `build-operator` | `repo:read`, `build:read`, `build:write` |
| `developers`              | `developer`      | `repo:read`, `build:read` |
| _(no team match)_         | `viewer`         | `repo:read` |

Team names are configurable via `BFF_ROLE_MAPPINGS` env var (JSON).

### 6.4 Internal JWT (BFF → microservices)

- **Algorithm:** RS256. Key pair is **pre-generated by `make keys`** and mounted into the BFF container at `/run/secrets/bff-jwt/{private.pem,public.pem}`. (Startup generation rejected: would change `kid` every restart, invalidating service-side JWKS caches.)
- **Issuer:** `bff`. Audience: target service name (`repo-service`, etc.).
- **TTL:** 5 minutes. Minted fresh on every internal call (cheap; avoids stale-claim issues).
- **Claims:** `{ iss, aud, sub: <user_login>, exp, iat, roles: [...], scopes: [...], session_id, request_id }`.
- **JWKS:** BFF exposes `GET /.well-known/jwks.json` at port 8080. Services fetch + cache JWKS for 5 min.
- **Verification at services:** Standard `python-jose` / `authlib` JWT verify against JWKS. Then `auth_required(scopes=[...])` decorator checks required scopes against the token's `scopes` claim.

### 6.5 Per-endpoint scope requirements

| Service | Endpoint | Required scope |
|---|---|---|
| Repo  | `GET /repos`                      | `repo:read`  |
| Repo  | `GET /repos/{id}`                 | `repo:read`  |
| Repo  | `POST /repos`                     | `repo:write` |
| Repo  | `POST /repos/{id}/archive`        | `repo:write` |
| Build | `GET /repos/{id}/workflows`       | `build:read` |
| Build | `GET /repos/{id}/runs`            | `build:read` |
| Build | `POST /repos/{id}/runs/{rid}/rerun`  | `build:write` |
| Build | `POST /repos/{id}/runs/{rid}/cancel` | `build:write` |
| Access | `GET /org/members`               | `access:read` |
| Access | `GET /org/teams`                 | `access:read` |
| Access | `PUT /teams/{id}/members/{user}` | `access:write` |
| Access | `DELETE /teams/{id}/members/{user}` | `access:write` |
| Access | `GET /repos/{id}/collaborators`  | `access:read` |

### 6.6 Token Refresh

- **GitHub user-to-server token (8h):** Background task in BFF refreshes 10 minutes before expiry using the stored refresh token. If refresh fails, session is invalidated and user is forced back through `/login`.
- **GitHub installation token (1h):** Cache miss → mint fresh. No long-running refresh task needed.
- **Internal JWT (5 min):** Not refreshed — minted fresh per request.

## 7. Services

All four services are FastAPI apps; consistent layout:

```
services/<name>/
├── app/
│   ├── main.py          # FastAPI app + routes
│   ├── auth.py          # auth_required decorator, JWT verify (domain services)
│   ├── github.py        # GitHub API client
│   ├── config.py        # pydantic settings
│   └── models.py        # pydantic request/response models
├── tests/
├── Dockerfile
├── pyproject.toml
└── README.md
```

### 7.1 BFF (port 8080)

Routes:
- `GET  /` → serves the static UI
- `GET  /login` → starts OAuth flow
- `GET  /auth/callback` → completes OAuth flow, sets session cookie
- `POST /logout` → revokes GitHub token + deletes session
- `GET  /me` → returns `{ login, roles, scopes }` for the UI
- `GET  /api/repos/*` → proxies to repo-service with internal JWT
- `GET  /api/builds/*` → proxies to build-service with internal JWT
- `GET  /api/access/*` → proxies to access-service with internal JWT
- `POST /internal/installation-token` → mints/returns cached installation token (auth: internal JWT with scope `internal:installation-token:read`)
- `GET  /.well-known/jwks.json` → public keys for internal JWT verification

### 7.2 Repo Service (port 8081)

Endpoints per 6.5. Each endpoint:
1. `auth_required(scopes=[...])` verifies internal JWT.
2. Fetches an installation token from BFF (cached locally for ≤55 min).
3. Calls the corresponding GitHub REST endpoint.
4. Returns a trimmed pydantic response model.

### 7.3 Build Service (port 8082)

Same pattern as Repo Service. Uses GitHub Actions REST endpoints under `/repos/{owner}/{repo}/actions/*`.

### 7.4 Access Service (port 8083)

Same pattern. Uses `/orgs/{org}/*` and `/teams/*` endpoints.

## 8. Data Stores

- **Redis** (port 6379):
  - `session:{sid}` → JSON, TTL = remaining session lifetime
  - `pkce:{tmp_sid}` → `{ code_verifier, state }`, TTL 10 min
  - `installation_token` → `{ token, expires_at }`, TTL ≈ 55 min
  - `jwks_cache` (services) → JWKS document, TTL 5 min
- **Postgres** (port 5432):
  - Single table:
    ```sql
    CREATE TABLE audit_events (
      id          BIGSERIAL PRIMARY KEY,
      ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
      request_id  UUID         NOT NULL,
      user_login  TEXT         NOT NULL,
      action      TEXT         NOT NULL,        -- e.g. 'repo.create', 'access.team_member.add'
      resource    TEXT,                          -- e.g. 'orgs/acme/repos/foo'
      result      TEXT         NOT NULL,        -- 'success' | 'denied' | 'error'
      metadata    JSONB
    );
    CREATE INDEX ON audit_events (ts DESC);
    CREATE INDEX ON audit_events (user_login, ts DESC);
    ```
  - Written by BFF on every login + every write API call (read calls not audited in Phase 1).

## 9. UI

Single-page application — no framework. Three files:

- `web/index.html` — login page + dashboard shell.
- `web/app.js` — tab routing (#repos, #builds, #access), `fetch` calls to `/api/*`, table rendering.
- `web/styles.css` — minimal styling.

Tab structure:
- **Repos:** table of repos with [Archive] button; "New Repo" form at top.
- **Builds:** repo dropdown → workflow list → recent runs table with [Re-run] / [Cancel] buttons.
- **Access:** members list; teams list; "Add to team" + "Remove from team" actions; repo collaborators viewer.

Auth in UI:
- On load, calls `GET /me`. If 401 → redirect to `/login`.
- All API calls include credentials (cookies). 401 from any endpoint → redirect to `/login`.
- UI shows/hides actions based on `scopes` returned by `/me`. (Defence in depth: the services also enforce.)

## 10. Audit Logging

- Every write action and every login → row in `audit_events`.
- `request_id` is generated by BFF (UUID v4), propagated to services via `X-Request-Id` header, and included in every log line.
- Format conventions for `action`:
  - `auth.login.success`, `auth.login.failure`, `auth.logout`
  - `repo.create`, `repo.archive`
  - `build.run.rerun`, `build.run.cancel`
  - `access.team_member.add`, `access.team_member.remove`

## 11. Local Development

`infra/docker-compose.yml` brings up: `bff`, `repo-service`, `build-service`, `access-service`, `redis`, `postgres`.

Conventions:
- Each service has a `Dockerfile`. Local code mounted via volume for hot-reload (`uvicorn --reload`).
- Secrets (`github-app-private-key.pem`, `github-app.env`, BFF JWT keypair) mounted read-only from `infra/secrets/`.
- `make up` / `make down` wrappers around docker compose.
- `make keys` — generates the BFF internal-JWT RS256 keypair into `infra/secrets/bff-jwt/`. Run once on first checkout.
- `make seed` — populates a test org with a couple of dummy repos via the GitHub API.

## 12. Repo Layout

```
.
├── docs/superpowers/specs/2026-06-10-github-management-console-design.md
├── infra/
│   ├── docker-compose.yml
│   ├── postgres/init.sql
│   └── secrets/                    # gitignored
├── services/
│   ├── bff/
│   ├── repo/
│   ├── build/
│   └── access/
├── web/
│   ├── index.html
│   ├── app.js
│   └── styles.css
├── Makefile
├── .gitignore
└── README.md
```

## 13. Open Questions / Phase 2 Notes

Deferred but worth noting:

- **Webhooks:** A 5th service (`webhook-receiver`) subscribing to repo / workflow events. Demonstrates webhook signature verification with the App's webhook secret.
- **Multi-org install:** Drop the single `installation_id` env var; look up installation by org on demand. Requires installation discovery flow.
- **Production secret management:** Replace mounted PEM with HashiCorp Vault or cloud KMS.
- **Observability:** Structured logging (already conventional in this design) → ship to Loki/ELK; OpenTelemetry traces propagated via `traceparent`.
- **UI framework:** If/when the UI grows past ~500 LOC of vanilla JS, migrate to a small framework — but Phase 1 stays vanilla on purpose to keep the auth code visible.

---

**End of design spec.**
