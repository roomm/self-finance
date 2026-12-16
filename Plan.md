# Implementation Plan – Personal Finance App

Requirements are in `README.md`. Each phase ends with working, tested software.

## Phase 0 – Project setup
1. Initialize Git and add a `.gitignore` that covers `.env`, `keys/`, `session.json`, `transactions.json`, `*.txt` exports, `.venv/`, `node_modules/` and `.idea/`.
2. Restructure the repository:
   - `backend/` for FastAPI, managed with `uv`.
   - `frontend/` for React, built with Vite and TypeScript.
   - `docker/` for the container configuration.
3. Move the existing POC code (`bank_api.py`, `authorize.py`, `transactions.py`) into `backend/` as a starting point.
4. Create a `.env.example` that documents every variable: Enable Banking, database, the AI provider settings and the confidence threshold.
5. Set up the quality tooling:
   - Backend: ruff, pyright and pytest.
   - Frontend: oxlint, Prettier and Vitest.
   - Add pre-commit hooks.

## Phase 1 – Docker infrastructure
1. Write `docker-compose.yml` with these services:
   - `db`: PostgreSQL (staging/production only; dev uses SQLite), with a named volume and a healthcheck.
   - `backend`: FastAPI. It waits until `db` is healthy before starting.
   - `frontend`: React. Use the Vite dev server in development and nginx in production.
   - `llamacpp`: the llama.cpp server with a volume for models. Put it behind a Compose profile (`--profile local-llm`) so it is optional.
2. Mount the Enable Banking private key and `.env` as Docker secrets or volumes. Never copy them into images.
3. Create a `docker-compose.override.yml` for development with hot reload.
4. Verify the stack: `docker compose up` starts every service and they can reach each other.

## Phase 2 – Database (RF2)
1. Set up SQLAlchemy 2.x and Alembic migrations.
2. Design the schema with these tables:
   - `accounts`: uid, IBAN (masked in the UI), name, currency.
   - `bank_sessions`: session_id, valid_until, status.
   - `transactions`: id, account_id, booking_date, value_date, amount, currency, description, counterparty, raw JSON in a `jsonb` column, and a unique hash for deduplication.
   - `categories`: hierarchical, with a parent_id.
   - `category_rules`: pattern, field, match type, priority and category.
   - `transaction_categories`: category, source (`rule` / `ai` / `manual`), confidence and a confirmed flag.
   - `budgets`: category, month and limit.
   - `goals`: name, target amount, target date and current amount.
   - `sync_runs`: when each sync started and finished, its status and its counts.
3. Seed a default category tree (Housing, Food, Transport, Leisure, Health, Income, and so on).
4. Write tests for the models and migrations. They run on SQLite by default and against PostgreSQL (testcontainers) with `pytest --postgres`.
5. Keep the schema portable: SQLite for dev/test, PostgreSQL for staging/production. Define staging as the production stack under its own Compose project (`-p finance-staging --env-file .env.staging`).

## Phase 3 – Bank synchronization (RF1)
1. Refactor `bank_api.py` into an `EnableBankingClient` class. It signs JWTs, applies timeouts and retries, and returns typed responses (Pydantic).
2. Replace the copy-paste redirect URL with proper endpoints:
   - `POST /api/bank/auth` starts the consent and returns the bank's authorization URL.
   - `GET /api/bank/callback` checks `state`, creates the session and stores it in the database.
3. Build the incremental sync:
   - Fetch transactions starting from the last booking date minus a safety window.
   - Follow `continuation_key` pagination.
   - Upsert by the deduplication hash so no transaction is stored twice.
4. Add `POST /api/sync`, which records a `sync_run`.
5. Run the sync automatically every day (APScheduler, or a separate worker container).
6. Warn about consent expiry: `GET /api/bank/status` reports how many days the consent has left.
7. Import the existing `transactions.json` once, as historical data.
8. Write tests with a mocked Enable Banking API. Cover pagination, deduplication and expired sessions.
9. Remove the POC scripts; `python -m bank_poc.cli import-poc` and `python -m bank_poc.cli sync` replace them.
10. Move to a layered (clean) architecture. Later phases follow the same structure:
    - `domain/`: pure dataclass entities and business rules.
    - `application/`: use cases plus ports (repositories, Unit of Work, bank gateway).
    - `infrastructure/`: SQLAlchemy declarative models, domain ↔ ORM mappers (an identity map per Unit of Work that writes entity changes to the models), repositories, Unit of Work, Enable Banking gateway, scheduler.
    - `api/`: thin FastAPI routers.
    - Use cases are unit-tested with in-memory fakes; repositories and the gateway get integration tests.

## Phase 4 – Categorization (RF3)
1. **Rules engine.** Match on description or counterparty, using contains, regex or exact match. Rules are evaluated by priority, and they run automatically after every sync.
2. **AI provider abstraction.** Define an `LLMProvider` interface with two implementations:
   - `OpenRouterProvider`.
   - `LlamaCppProvider`, which uses the llama.cpp server's OpenAI-compatible API.
   - The provider and model are chosen in configuration or settings.
3. **AI categorization.**
   - Applies only to transactions that no rule matched.
   - The prompt contains the category list plus each transaction's description, amount and date. It never contains the IBAN or the account holder.
   - The model returns structured JSON: the category and a confidence value.
   - Suggestions below the confidence threshold are flagged as pending review.
4. **Manual review.**
   - Endpoints to confirm or correct a category.
   - A "create rule from this correction" option.
5. Add a few confirmed transactions as examples in the prompt, so the model learns from your corrections over time.
6. Write tests for rule matching and provider selection, using a mocked LLM.

## Phase 5 – Backend API (RF4–RF7)
1. Transactions endpoints:
   - List with pagination.
   - Filters by date, account, category, amount and text search.
   - CSV export.
2. Categories and rules: create, read, update and delete.
3. Dashboard endpoints:
   - Monthly income vs. expenses.
   - Spending by category.
   - Trends over time.
4. Budgets:
   - Create, read, update and delete.
   - Monthly progress, with alert states at 80% and 100%.
5. Goals:
   - Create, read, update and delete.
   - Progress and the monthly contribution needed to reach each goal.
6. Settings: AI provider, model and confidence threshold.
7. Generate the OpenAPI docs, and generate a typed TypeScript client from them for the frontend.
8. Write API tests with pytest and httpx2.

## Phase 6 – Frontend (React)
1. Base setup: Vite, React, TypeScript, React Router, TanStack Query, a UI library (for example shadcn/ui) and Recharts.
2. Layout and navigation: Dashboard, Transactions, Review, Budgets, Goals, Rules, Settings.
3. **Dashboard:** KPI cards, income vs. expenses chart, category breakdown, monthly trend.
4. **Transactions:** filterable table, inline category edit, CSV export.
5. **Review queue:** AI suggestions pending confirmation. Each one can be accepted, corrected or turned into a rule.
6. **Budgets:** progress bars with alert colors.
7. **Goals:** progress and the monthly contribution needed.
8. **Rules:** list and editor, with a preview of which transactions a rule would match.
9. **Settings:** bank connection status, a reconnect button, "sync now", and AI provider selection.
10. Write component tests with Vitest and React Testing Library.

## Phase 7 – Hardening and delivery
1. Mask sensitive data: IBANs in the UI and logs, and no secrets in logs.
2. Add structured logging and error handling across the backend.
3. Back up the database with a `pg_dump` script and document how to restore it.
4. Write end-to-end smoke tests (Playwright) against the Docker stack.
5. Extend `README.md` with setup, configuration, running instructions and troubleshooting.

## Out of scope (future)
- Multiple banks.
- Cash transactions.
- Investments.
