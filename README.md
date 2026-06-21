# GitHub Management Console (Learning POC)

Enterprise-grade OAuth learning project. See [`docs/superpowers/specs/2026-06-10-github-management-console-design.md`](docs/superpowers/specs/2026-06-10-github-management-console-design.md) for full design.

## Quickstart

1. Install Docker Desktop and Python 3.12.
2. Create a GitHub App following the spec §5; place secrets in `infra/secrets/`.
3. `make keys`   — generate BFF JWT signing keypair (run once).
4. `make up`     — start the full stack. (Creates empty placeholders for the GitHub App secrets on first run; replace them with real values before testing OAuth.)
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
