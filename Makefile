# Common tasks. `make help` lists them.
#
# The local targets assume ../.venv is the interpreter the backend was pinned
# against (Python 3.9); the docker targets assume nothing but Docker.

SHELL := /bin/bash
VENV  := .venv
PY    := $(VENV)/bin/python
PIP   := $(VENV)/bin/pip
COMPOSE := docker compose

.DEFAULT_GOAL := help
.PHONY: help setup install-dev migrate migrate-status seed-demo api worker \
        frontend test test-live test-rls lint build up down logs ps clean \
        reset-db supabase-migrations supabase-check

help:  ## List the available targets
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	 | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ------------------------------------------------------------ local setup
setup:  ## Create the virtualenv and install runtime + dev dependencies
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r backend/requirements.txt -r backend/requirements-dev.txt
	cd frontend && npm install
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example - fill in the credentials.")

install-dev: ## Reinstall backend dependencies only
	$(PIP) install -r backend/requirements.txt -r backend/requirements-dev.txt

# -------------------------------------------------------------- database
migrate:  ## Apply pending SQL migrations to DATABASE_URL
	cd backend && ../$(PY) scripts/migrate.py

migrate-status:  ## Show which migrations have been applied
	cd backend && ../$(PY) scripts/migrate.py --status

seed-demo:  ## Load the development demo college, users and exam (never in production)
	cd backend && ../$(PY) scripts/dev_bootstrap.py

# ----------------------------------------------------------------- run
api:  ## Run the API with reload on :8000
	cd backend && ../$(VENV)/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

worker:  ## Run a Celery worker against REDIS_URL
	cd backend && ../$(VENV)/bin/celery -A app.workers.celery_app:celery_app worker --loglevel=info --concurrency=2

frontend:  ## Run the Next.js dev server on :3000
	cd frontend && npm run dev

# ---------------------------------------------------------------- tests
test:  ## Run the backend suite (mocked providers; spends nothing)
	cd backend && ../$(PY) -m pytest -q

test-live:  ## Run the opt-in real-provider tests (COSTS MONEY)
	cd backend && RUN_LIVE_AI_TESTS=1 ../$(PY) -m pytest tests/integration/test_live_deepseek.py -v -s

test-rls:  ## Prove RLS isolates colleges, against a scratch PostgreSQL
	@test -n "$(RLS_TEST_DATABASE_URL)" || { \
	  echo "Set RLS_TEST_DATABASE_URL to a SCRATCH database. For example:"; \
	  echo "  docker run -d --name pgtest -e POSTGRES_PASSWORD=testpw \\"; \
	  echo "      -e POSTGRES_DB=exameval -p 55432:5432 postgres:17-alpine"; \
	  echo "  make test-rls RLS_TEST_DATABASE_URL=postgresql+psycopg://postgres:testpw@127.0.0.1:55432/exameval"; \
	  exit 1; }
	cd backend && RLS_TEST_DATABASE_URL="$(RLS_TEST_DATABASE_URL)" \
	  ../$(PY) -m pytest tests/integration/test_rls_postgres.py -v

# -------------------------------------------------------------- supabase
supabase-migrations:  ## Regenerate supabase/migrations/ from the canonical set
	$(PY) backend/scripts/build_supabase_migrations.py

supabase-check:  ## CI: fail if supabase/migrations/ is out of date
	$(PY) backend/scripts/build_supabase_migrations.py --check

lint:  ## Type-check the frontend
	cd frontend && npx tsc --noEmit

# --------------------------------------------------------------- docker
build:  ## Build every image
	$(COMPOSE) build

up:  ## Start the whole stack in the background
	$(COMPOSE) up -d

down:  ## Stop the stack, keeping the volumes
	$(COMPOSE) down

logs:  ## Follow the logs of every service
	$(COMPOSE) logs -f

ps:  ## Show service status
	$(COMPOSE) ps

# ---------------------------------------------------------------- danger
reset-db:  ## Drop the database volume and re-migrate. DESTROYS DATA.
	@read -p "This deletes every row and every uploaded answer sheet. Type 'yes': " c; \
	 [ "$$c" = "yes" ] || { echo "aborted"; exit 1; }
	$(COMPOSE) down -v
	$(COMPOSE) up -d postgres redis
	$(COMPOSE) run --rm migrate

clean:  ## Remove build artefacts and caches (not data)
	find . -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
	rm -rf backend/.pytest_cache frontend/.next frontend/out
