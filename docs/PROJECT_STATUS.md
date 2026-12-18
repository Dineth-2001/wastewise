# Project status

## 1. Project overview

WasteWise AI helps supermarkets and grocery stores reduce food waste and operating costs. The intended users are organization administrators, store managers, inventory staff and analysts. The roadmap combines batch inventory and expiry tracking with demand forecasting, waste prediction and inventory optimization.

## 2. Current development status

| Milestone | Completed work |
| --- | --- |
| 1 — Project initialization | FastAPI backend, uv, PostgreSQL Compose setup, Alembic, health endpoints and quality tools |
| 1.1 — Infrastructure verification | Reviewed and checked the local backend, database connectivity and development workflow |
| 1.2 — Infrastructure hardening | Isolated PostgreSQL test role and database, fail-closed guards and configurable timeouts |
| 2 — Database foundation | Eight typed foundation tables and Alembic revision `0001` |
| 2.1 — Architecture documentation and alignment | Current and planned architecture, schema reference and ADRs |
| 3 — Authentication and authorization | Database-backed sessions, scoped permissions, operator bootstrap and Alembic revision `0002` |
| 3.1 — Database diagnostic security correction | Sanitized connection, configuration and tooling failures with synthetic-credential regression tests |

**Next milestone** — 4.1, Organization and Product Catalogue Management. Design review is pending.

## 3. Current technology stack

- **Implemented** — Python 3.12 and uv, FastAPI and Uvicorn, Pydantic v2 and Pydantic Settings, PostgreSQL 17, synchronous SQLAlchemy 2.0 and Psycopg 3, Alembic, Docker Compose, PyJWT and pwdlib with Argon2id. Pytest, HTTPX, Ruff and strict mypy support verification.
- **Planned or conditional** — React and TypeScript for the frontend, forecasting and optimization tooling for research, and Redis, Celery, MLflow and cloud services when justified by those features.

## 4. Implemented functionality

- **Backend and database** — Layered modular monolith with a FastAPI application factory, lifespan-managed engine, request-scoped sessions, liveness and database readiness endpoints. Local PostgreSQL runs in Ubuntu WSL via Docker Compose with a persistent volume and separate development, migration and test timeout settings.
- **Tables** — Revision `0001` creates `organizations`, `stores`, `users`, `organization_memberships`, `store_memberships`, `categories`, `products` and `store_products`. Revision `0002` adds `auth_sessions` and `refresh_tokens`.
- **Authentication and authorization** — Login, refresh, logout, logout-all and current-user endpoints. Argon2id protects passwords. Short-lived signed access tokens and rotating opaque refresh tokens use database-backed session checks and replay revocation. Authorization checks current organization and store grants. The member role deliberately grants `org.catalog.read`; store access requires its own grant, except for the owning organization administrator’s override.
- **Bootstrap and tenant isolation** — An interactive operator CLI creates the first organization and administrator only on an empty installation. Composite foreign keys enforce tenant consistency for related records. Application authorization and scoped queries enforce access.
- **Test isolation and diagnostics** — PostgreSQL integration and migration tests require the explicit `wastewise_test` database and restricted role, verified before use. Database and signing settings are separate. Application and CLI boundaries sanitize database errors, and database parameter hiding and log controls limit credential exposure.

## 5. Current verification baseline

**Previously executed in Milestone 3.1.** Pytest reported **135 passed** with one Starlette/httpx deprecation warning. Ruff lint and format checks passed. Strict mypy passed across **54 files**. Development and guarded test databases both reported **Alembic `0002 (head)`**. PostgreSQL tests exercised migration consistency and isolation, and Alembic offline SQL generation succeeded.

**Executed for this handover.** Inspected tracked implementation and documentation, checked Git state, and verified internal Markdown links and the documentation diff. The prior test, lint, type and database results are carried forward from Milestone 3.1.

## 6. Important architectural constraints

- Services own business transaction boundaries. Repositories issue queries and locks without committing. Keep HTTP concerns in routes and validation in schemas. [Backend architecture](architecture/backend-architecture.md)
- Authenticate and authorize using current user, session and membership state. Check active scopes and constrain queries by the authorized organization and store. Preserve deny-by-default behavior and composite tenant constraints. [Authentication and authorization](architecture/authentication.md) · [Database schema](architecture/database-schema.md)
- Keep local secrets in ignored configuration or process environment. Suppress raw driver diagnostics and avoid credential-bearing telemetry. [Development environment](architecture/development-environment.md#credential-safe-database-diagnostics)
- Preserve the isolated PostgreSQL guards. Use reviewed Alembic revisions, test upgrades and downgrades only against the guarded test database, and apply verified upgrades to development. Preserve existing data, credentials, ownership and volumes. [Database and migration workflow](architecture/development-environment.md#test-database-and-migrations)

## 7. Remaining limitations and technical debt

- **Approval gate** — Milestone 4.1 requires a reviewed and approved design before implementation. No other Milestone 4.1 blocker was identified in this handover.
- **Public deployment prerequisites** — HTTPS, browser cookie transport and CSRF protections, rate and request-size limits, compromised-password screening and Argon2 load testing, secure account recovery, audit logging, session retention cleanup, signing-key rotation and least-privilege database roles. The current bearer/JSON transport serves local development and API clients. [Deployment boundary](architecture/authentication.md#bootstrap-and-deployment-boundary)
- **Non-blocking development limitations** — The development database still uses the local superuser. The optional API image build remains unverified. The Starlette/httpx warning remains. Debugger locals, container environment inspection and server or proxy logs sit outside application diagnostic controls. [Development environment](architecture/development-environment.md)

## 8. Next milestone

Milestone 4.1 covers organization and store management and the organization product catalogue, including categories, products and store-product listings. Review how to reuse the existing foundation models and scoped permissions. The design must settle endpoint contracts, role access, activation and deactivation behavior, pagination and validation, and whether membership administration needs a separate increment. Supplier and purchase-order workflows remain later procurement work. Obtain approval for the detailed design before starting implementation.

## 9. Documentation map

| Document | Authority |
| --- | --- |
| [Updated project plan](architecture/WasteWise_AI_Project_Plan_Updated.md) | Scope, milestone sequence and research objectives |
| [System architecture](architecture/system-architecture.md) | Implemented and proposed system boundaries |
| [Backend architecture](architecture/backend-architecture.md) | Layer responsibilities, session lifecycle and transaction ownership |
| [Database schema](architecture/database-schema.md) | Implemented tables, constraints, indexes and relationships |
| [Authentication and authorization](architecture/authentication.md) | Session lifecycle, API contract, role matrix and deployment requirements |
| [Development environment](architecture/development-environment.md) and [README](../README.md) | Database safety, local setup and verification commands |
| [ADR index](decisions/README.md) | Accepted decisions and reserved identifiers |

## 10. Handover instructions

1. Read [AGENTS.md](../AGENTS.md), this status document, the project plan and the architecture references above. Inspect the actual models, authorization dependencies, service transaction boundaries, migration history and PostgreSQL test guards before proposing the design.
2. Check `git status --short --branch` and `git log -1 --oneline`. At the handover snapshot, branch `main` matched local tracking ref `origin/main` at `d00d131c35c4f11cb4a03c8ec8b4c9a6e30c714d`. That revision includes Milestones 3 and 3.1. The working tree was clean before this handover. Pending changes at delivery are this document, AGENTS.md, README.md and the updated project plan.
3. Use the README for local setup and verification. Check PostgreSQL availability and the guarded test connection before rerunning integration tests. Report fresh results separately from the baseline above. Begin with the Milestone 4.1 design review and record verified outcomes here after each completed milestone.
