.PHONY: keys up down logs test seed clean fmt lint

keys:
	bash infra/scripts/gen-jwt-keys.sh

up:
	@mkdir -p infra/secrets
	@touch infra/secrets/github-app.env infra/secrets/github-app-private-key.pem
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
