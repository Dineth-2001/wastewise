# WasteWise AI — Agent Instructions

## Project objective

WasteWise AI is an intelligent food waste reduction platform for supermarkets. It combines batch-level inventory management, demand forecasting, waste prediction and inventory optimization.

Use the [updated project plan](docs/architecture/WasteWise_AI_Project_Plan_Updated.md)
for scope and the [project status](docs/PROJECT_STATUS.md) for the current baseline,
next milestone and handover. Use the [database schema](docs/architecture/database-schema.md)
for implemented tables, the [backend architecture](docs/architecture/backend-architecture.md)
for layer boundaries and the [system architecture](docs/architecture/system-architecture.md)
for current and proposed components. Follow the [README](README.md) for setup.
Verify planned features against code before describing them as implemented. Update the
affected documentation with implementation changes and record significant decisions
in the [ADR index](docs/decisions/README.md). Update
[PROJECT_STATUS.md](docs/PROJECT_STATUS.md) after each completed milestone with
verified results, known limitations and the next milestone.

## Technology stack

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy 2.0
- Alembic
- Pydantic v2
- Psycopg 3
- uv
- Docker and Docker Compose
- Pytest
- Ruff
- mypy

## Architecture

Use a modular monolith with layered architecture.

- API routes handle HTTP requests and responses.
- Pydantic schemas handle validation.
- Services contain business logic and transaction boundaries.
- Repositories contain reusable database queries.
- Repositories must not independently commit transactions.
- SQLAlchemy models define database entities.
- Core modules contain configuration, security and shared infrastructure.

Keep modules cohesive. Avoid unnecessary abstractions and premature microservices.

## Database conventions

- Use snake_case names and plural table names.
- Use UUID primary keys.
- Use NUMERIC and Python Decimal for monetary values.
- Use timezone-aware timestamps.
- Define foreign keys, unique constraints and check constraints.
- Use Alembic for all schema changes.
- Do not use create_all() to manage the application database.
- Do not modify previously applied migrations.
- Preserve historical transactions.
- Enforce organization and store isolation.
- Do not introduce destructive migrations without approval.

## Inventory business rules

- Track inventory at batch level.
- Never allow negative inventory.
- Every inventory quantity change must create an inventory movement.
- Update inventory balances and movement records atomically.
- Allocate sales using First Expired, First Out.
- Never allocate expired or quarantined batches.
- Use row-level locking for concurrent inventory updates.
- Roll back the entire operation when any transaction step fails.
- Preserve historical selling prices and acquisition costs.
- Support idempotency for stock receipts, sales and waste recording.

## Security

- Never hardcode secrets or credentials.
- Use environment variables for configuration.
- Hash passwords using Argon2id.
- Validate all external inputs.
- Enforce authorization at resource level.
- Never expose password hashes or authentication secrets.
- Do not log sensitive information.

## Testing

- Write unit tests for business logic.
- Write integration tests against PostgreSQL.
- Test successful operations and failure scenarios.
- Test transaction rollback and concurrent inventory updates.
- Test cross-organization access restrictions.
- Do not use SQLite as a substitute for PostgreSQL integration tests.
- Do not claim tests passed unless they were executed successfully.

## Code quality

- Use type hints.
- Follow Ruff formatting and linting rules.
- Use clear and descriptive names.
- Keep functions focused.
- Avoid duplicated business logic.
- Document non-obvious architectural decisions.
- Avoid unnecessary dependencies.

## ML dataset work

Use the independent uv project under ml/ with a platform-specific virtual
environment. Run local contract tests with small original fixtures and keep
generated artifacts and source credentials outside Git. Preserve origin and
upstream lineage. Keep external and synthetic datasets outside operational
tables and preserve tenant isolation for any future approved export. See the
[dataset foundation](docs/architecture/dataset-foundation.md).

## Agent workflow

Follow the MVP-first milestone sequence in the project plan. Start each
milestone by verifying its branch baseline and reviewing the design. Keep
advanced forecasting research and infrastructure on the post-MVP roadmap
unless explicitly requested.

Before implementing a task:

1. Inspect the existing repository.
2. Explain the proposed implementation.
3. Identify affected files and database changes.
4. Identify assumptions and potential risks.

After implementing a task:

1. Run relevant tests, linting and type checks.
2. Summarize the changes.
3. Report actual test results.
4. Explain any unresolved issues.
5. Suggest an appropriate Git commit message.

Do not implement unrelated features, silently change requirements, delete existing work or introduce new infrastructure without approval.

Implement only the requested milestone. Defer frontend development, new ML training, Redis, Celery and cloud deployment until explicitly requested. Preserve existing operational forecasting and shared FEFO contracts. When optimizing replenishment reads, retain scoped receipt integrity and provenance checks and reconcile immutable received quantities across split receipts. [Replenishment policy](docs/architecture/replenishment-policy.md)
