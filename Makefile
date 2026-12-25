.PHONY: test test-local e2e lint

test: ## Everything of Section 9 except the browser tests, in Docker
	docker compose run --rm api pytest -q
	docker compose build web

test-local: ## The same without Docker; needs PostgreSQL and Redis on localhost
	cd backend && python -m pytest -q
	cd frontend && npm test

e2e: ## Real browser tests (TC-21); needs PostgreSQL, Redis, Node and Chrome on this machine
	cd e2e && python -m pytest -q

lint:
	cd backend && ruff check . && ruff format --check . && mypy config ticketing gateway
	cd frontend && npm run lint
