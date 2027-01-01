# Common commands. `make help` lists them.
COMPOSE ?= docker compose
TF_DIR  := infra/terraform/envs/prod

.DEFAULT_GOAL := help
.PHONY: help up down clean build ps logs migrate seed psql test test-backend test-frontend \
        lint lint-backend lint-frontend fmt tf-fmt tf-validate

help: ## Show this list
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-16s %s\n", $$1, $$2}'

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

test: test-backend test-frontend ## Run all tests

test-backend: ## Run backend tests
	cd backend && uv run pytest

test-frontend: ## Run frontend tests
	cd frontend && pnpm test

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
