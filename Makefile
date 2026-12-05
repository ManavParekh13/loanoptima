# LoanOptima developer commands. Run `make help`.
SHELL := /bin/sh
COMPOSE := docker compose
PY := $(if $(wildcard backend/.venv/Scripts/python.exe),backend/.venv/Scripts/python,$(if $(wildcard backend/.venv/bin/python),backend/.venv/bin/python,python3))

.PHONY: help env up down logs ps test test-backend test-frontend test-docker lint migrate train bench bench-api seed backup restore clean-room

help:  ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-15s %s\n", $$1, $$2}'

env:  ## Create .env from .env.example with random secrets (never committed)
	@test -f .env && echo ".env already exists" || python3 scripts/make_env.py

up: ## Build and start the full stack
	$(COMPOSE) up --build -d
	@echo "Web: http://localhost:8080   API docs: http://localhost:8000/docs"

down: ## Stop the stack (keeps data)
	$(COMPOSE) down

logs: ## Tail logs
	$(COMPOSE) logs -f --tail=100

ps:
	$(COMPOSE) ps

migrate: ## Apply migrations inside the running api container
	$(COMPOSE) exec api python -m alembic upgrade head

test: test-backend test-frontend ## Run all tests locally

test-backend:
	cd backend && $(abspath $(PY)) -m pytest

test-frontend:
	cd frontend && npm test

test-docker: ## Run the backend suite in the Linux test image
	docker build -f backend/Dockerfile --target test -t loanoptima-api-test .
	docker run --rm loanoptima-api-test

lint:
	cd backend && $(abspath $(PY)) -m ruff check app tests && $(abspath $(PY)) -m ruff format --check app tests
	cd frontend && npm run lint

train: ## Retrain the refinancing model (synthetic data) in Docker
	docker build -f backend/Dockerfile --target test -t loanoptima-api-test .
	docker run --rm -v "$(CURDIR):/repo" loanoptima-api-test sh /repo/ml/training/train_refinance.sh

bench: ## Engine benchmark: 100 / 1k / 10k calculations
	$(PY) scripts/benchmark.py engine --counts 100 1000 10000 --out docs/benchmarks/engine.json

bench-api: ## HTTP benchmark against the running stack
	$(PY) scripts/benchmark.py api --base-url http://localhost:8000 --counts 100 1000 10000 --out docs/benchmarks/api.json

seed: ## Create a demo user with sample loans (prints the generated password)
	$(PY) scripts/seed_database.py --base-url http://localhost:8000

backup: ## pg_dump to ./backups
	sh scripts/backup_db.sh

restore: ## Restore: make restore FILE=backups/xxx.sql.gz
	sh scripts/restore_db.sh $(FILE)

clean-room: ## Wipe venv, node_modules, images and volumes, then rebuild from scratch
	sh scripts/clean_room.sh
