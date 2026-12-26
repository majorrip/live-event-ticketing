.PHONY: test test-local lint

test: ## Every test of Section 9, browser included, in Docker
	docker compose run --rm --build tests

test-local: ## The same without Docker; needs PostgreSQL, Redis, Node and Chrome on this machine
	sh deploy/run-tests.sh

lint:
	cd backend && ruff check . && ruff format --check . && mypy config ticketing gateway
	cd frontend && npm run lint
