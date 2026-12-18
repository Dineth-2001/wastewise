# Backend architecture

The backend is a layered modular monolith. The implemented request path is health
only. The eight SQLAlchemy models establish persistence, and future business
modules will use the same layer boundaries. [Schema reference](database-schema.md)

| Layer | Implemented today | Convention for business modules |
| --- | --- | --- |
| `api/` | Health routes and the `get_session` dependency. The v1 router is a placeholder. | Parse and validate requests, inject dependencies, map outcomes to HTTP responses and attach resource-level authorization. |
| `schemas/` | Pydantic health response. | Define request and response contracts. Keep ORM persistence and sensitive fields out of public responses. |
| `services/` | Readiness orchestration, mapping SQLAlchemy errors to an unavailable result. | Own use cases, business rules and transaction boundaries. Coordinate repositories with the same session. |
| `repositories/` | Readiness executes `SELECT 1`. | Encapsulate reusable scoped persistence queries. Repositories must never independently commit. |
| `models/` | Eight typed SQLAlchemy mappings registered with shared metadata. | Represent persistent entities and database constraints. |
| `db/` | Declarative base, engine, session factory and test database guards. | Supply persistence infrastructure to the application and tooling. |
| `core/` | Validated Pydantic Settings. | Maintain shared configuration and infrastructure policy. |

```mermaid
flowchart TD
    Main["app.main composition root"] --> API["api routes and dependencies"]
    Main --> Core["core settings"]
    Main --> DB["db engine and session factory"]
    API --> Schemas["Pydantic schemas"]
    API --> Services["Services"]
    Services --> Repositories["Repositories"]
    Repositories --> PG[("PostgreSQL")]
    API -.->|"Session provided by composition root"| DB
    Repositories -.->|"Future domain queries"| Models["SQLAlchemy models"]
    Models --> Base["db.Base metadata"]
    Alembic["Alembic"] --> Models
    DB --> Core
```

Solid edges show implemented composition, call or metadata dependencies. The
readiness repository uses its injected session directly. Domain queries may use
models, and services may use model or application types as needed. Lower layers
should remain independent of HTTP routes, request objects and response mapping.
Business endpoints should call services rather than putting transactions in routes
or scattering them across repositories.

## Request lifecycle and transaction ownership

`create_app()` accepts optional settings for injection. Lifespan constructs the
engine and session factory, stores the factory on application state and disposes
the engine on shutdown. The engine uses pool pre-ping and connects on demand.
FastAPI runs synchronous handlers in its worker pool.

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI health route
    participant Dep as get_session
    participant Service as Readiness service
    participant Repo as Health repository
    participant PG as PostgreSQL
    Client->>API: GET /health/ready
    API->>Dep: Resolve request session
    Dep-->>API: Yield session
    API->>Service: Check readiness
    Service->>Repo: Ping with session
    Repo->>PG: SELECT 1
    PG-->>Repo: Result or error
    Repo-->>Service: Result or SQLAlchemy exception
    Service-->>API: Available or unavailable
    API-->>Client: 200 ready or 503 Database unavailable
    API->>Dep: Finalize dependency and close session
```

Liveness returns 200 without requesting a session. Readiness checks connectivity
and can succeed before Alembic reaches head. Session closure rolls back
uncommitted work. The readiness path has no write transaction or commit.
Future mutation services should own a single transaction per use case, pass the
same session to every repository, and commit or roll back the whole operation.
Request teardown is a cleanup boundary. It does not substitute for commit.

## Errors, testing and authorization

Today readiness catches SQLAlchemy errors in the service and returns a generic
503 through the route. Other framework behavior uses FastAPI defaults. There is
no domain exception mapping or resource-level error policy implemented yet.

Unit tests override the session dependency or mock database infrastructure.
PostgreSQL tests cover readiness, privileges, constraints, rollback and the guarded
migration round trip. Scope enforcement in future services will need authorization
tests in addition to today's composite FK tests.
[Test database safeguards](development-environment.md#test-database-and-migrations)

Milestone 3 will design authentication at the API dependency boundary and
resource authorization in the service/query path. The data model already provides
users and scope-specific membership roles. Permission mapping, onboarding,
session schema, token lifecycle and error behavior are pending Phase A approval.
[Authentication roadmap](WasteWise_AI_Project_Plan_Updated.md#backend-milestones-implement-sequentially)
