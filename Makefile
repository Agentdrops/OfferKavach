# Common commands. `make help` lists them.
COMPOSE ?= docker compose
TF_DIR  := infra/terraform/envs/prod

.DEFAULT_GOAL := help
.PHONY: help up down clean build ps logs migrate seed psql install test test-backend test-frontend \
        test-api test-agent test-providers test-backtest test-infra test-e2e build-frontend check \
        fmt-check lint lint-backend lint-frontend fmt tf-fmt tf-validate

help: ## Show this list
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-16s %s\n", $$1, $$2}'

up: ## Build and start the local stack (dashboard on :3000, API on :8000)
	$(COMPOSE) up --build -d

down: ## Stop the local stack, keep the database
	$(COMPOSE) down

clean: ## Stop the local stack and delete the database and stored files
	$(COMPOSE) down --volumes

build: ## Build the images without starting them
	$(COMPOSE) build

ps: ## Show container status
	$(COMPOSE) ps

logs: ## Follow logs (one service: make logs s=worker)
	$(COMPOSE) logs -f $(s)

migrate: ## Apply database migrations
	$(COMPOSE) run --rm migrate

seed: ## Create the first college and officer: SEED_PASSWORD=... make seed args='--college "X" --email a@b.c --name "N"'
	$(COMPOSE) run --rm -e SEED_PASSWORD api python -m offerkavach.seed $(args)

psql: ## Open a psql shell on the local database
	$(COMPOSE) exec postgres psql -U offerkavach offerkavach

# ---------- testing ----------

install: ## Install backend and frontend dependencies for running tests outside Docker
	cd backend && uv sync
	cd frontend && pnpm install --frozen-lockfile

test: test-backend test-frontend ## Run all unit tests (no network, no Docker, no API keys)

test-backend: ## Backend tests. One area: make test-backend t=tests/api   One test: t="tests/api -k upload"
	cd backend && uv run pytest $(t)

test-frontend: ## Dashboard tests. One file: make test-frontend t=lib/status.test.ts
	cd frontend && pnpm test $(t)

test-api: ## Backend: HTTP routes and services
	cd backend && uv run pytest tests/api tests/services

test-agent: ## Backend: investigation agent, worker, queue and email
	cd backend && uv run pytest tests/agent tests/worker tests/queue tests/email

test-providers: ## Backend: web-data providers, storage and monitoring
	cd backend && uv run pytest tests/providers tests/storage tests/monitoring

test-backtest: ## Backend: backtest tool
	cd backend && uv run pytest tests/backtest

test-infra: tf-fmt tf-validate ## Terraform format, validate and mocked plan (no cloud account)
	cd $(TF_DIR) && terraform test

test-e2e: ## Full flow in Docker on spare ports, offline: upload, alert, approve, one email
	./scripts/smoke.sh

build-frontend: ## Production build of the dashboard
	cd frontend && pnpm build

check: lint fmt-check test build-frontend ## Everything CI runs for backend and frontend

fmt-check: ## Check backend formatting without changing files
	cd backend && uv run ruff format --check .

lint: lint-backend lint-frontend ## Run all linters

lint-backend: ## Ruff lint
	cd backend && uv run ruff check .

lint-frontend: ## ESLint and TypeScript check
	cd frontend && pnpm lint && pnpm typecheck

fmt: ## Format backend code and Terraform
	cd backend && uv run ruff check --fix . && uv run ruff format .
	terraform fmt -recursive infra/terraform

tf-fmt: ## Check Terraform formatting
	terraform fmt -check -recursive infra/terraform

tf-validate: ## Validate Terraform without touching any cloud account
	cd $(TF_DIR) && terraform init -backend=false -input=false && terraform validate
