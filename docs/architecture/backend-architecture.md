# Backend architecture

The backend is a layered modular monolith. Health, authentication, catalogue,
procurement, inventory, sales, waste, analytics, forecasting, expiry projection,
replenishment and discount routes share the request session dependency. Twenty-three SQLAlchemy models establish
persistence. [Schema reference](database-schema.md)

| Layer | Implemented today | Convention for business modules |
| --- | --- | --- |
| `api/` | Health routes, session dependency, and v1 operational, forecast, expiry projection, replenishment and discount routers. | Parse and validate requests, inject dependencies, map outcomes to HTTP responses and attach resource-level authorization. |
| `schemas/` | Operational, forecast, expiry projection, replenishment and discount contracts, including paged responses. | Define request and response contracts. Keep ORM persistence and sensitive fields out of public responses. |
| `services/` | Operational use cases and scope checks, forecasting, Decimal FEFO simulation, and advisory replenishment and discount policies. | Own use cases, business rules and transaction boundaries. Coordinate repositories with the same session. |
| `repositories/` | Readiness check, authentication lookups and locks, scoped catalogue, procurement, inventory, sales, waste and reporting queries, and daily listing sales for forecasting. | Encapsulate reusable scoped persistence queries. Repositories must never independently commit. |
| `models/` | Twenty-three typed SQLAlchemy mappings registered with shared metadata. | Represent persistent entities and database constraints. |
| `db/` | Declarative base, engine, session factory and test database guards. | Supply persistence infrastructure to the application and tooling. |
| `core/` | Separate database and signing settings, password hashing and JWT validation. | Maintain shared configuration and infrastructure policy. |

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
    Repositories -->|"Authentication queries"| Models["SQLAlchemy models"]
    Models --> Base["db.Base metadata"]
    Alembic["Alembic"] --> Models
    DB --> Core
```

Solid edges show implemented composition, call or metadata dependencies. The
readiness repository uses its injected session directly. Domain queries may use
models, and services may use model or application types as needed. Lower layers
should remain independent of HTTP routes, request objects and response mapping.
Business endpoints call services for transactions. Authentication, catalogue and
procurement and inventory services own their writes. Repository functions issue queries and locks.
Request session closure rolls back outstanding work after a failure.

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

Liveness returns 200 without requesting a session. Readiness checks database
connectivity only and can succeed before Alembic reaches head. Require a separate
migration compatibility check before production deployment. Session closure
rolls back uncommitted work. The readiness path has no write transaction or commit.
Future mutation services should own a single transaction per use case, pass the
same session to every repository, and commit or roll back the whole operation.
Request teardown is a cleanup boundary. It does not substitute for commit.

```mermaid
sequenceDiagram
    participant Client
    participant Route as Authentication route
    participant Dep as get_session and bearer dependency
    participant Service as Auth or authorization service
    participant Repo as Auth query helpers
    participant DB as PostgreSQL
    Client->>Route: Login, refresh or protected request
    Route->>Dep: Resolve settings, session and bearer
    Dep-->>Route: Dependencies
    Route->>Service: Validate credential or current access
    Service->>Repo: Lock user, session and token in order
    Repo->>DB: Read and lock current records
    DB-->>Repo: Current account and session state
    Service->>DB: Write rotation or revocation, then commit
    Service-->>Route: Safe response DTO
    Route-->>Client: Token pair, profile or generic error
```

## Analytics transaction lifecycle

Analytics uses an analytics-only PostgreSQL REPEATABLE READ, READ ONLY
transaction. The first session execution autobegins and issues SET TRANSACTION
before fetching the reference instant and before authentication. The service
checks session and bearer expiry at that instant, then resolves scope and reads
aggregates in the same snapshot. Authentication and scope reads take no row
locks. Successful and failed requests close the session and roll back, returning
the connection with its ordinary READ COMMITTED settings. A later request
establishes a fresh snapshot and can observe new commits and revocations.

The analytics repository groups sale headers, items and allocations independently,
then combines bounded aggregates, and reuses inventory eligibility and receipt-cost
joins. [Analytics API](analytics-api.md) ? [ADR-024](../decisions/024-operational-analytics.md)

## Forecasting

The listing forecast route starts the same read-only, repeatable-read
transaction pattern as analytics and uses its database reference instant for
authentication and store-local dates. The forecasting service resolves scoped
catalogue metadata, converts seven days of decimal sale-item sums into a typed
ML history, and calls the independent in-process `ForecastService`. Future
services can call the forecasting service within their own authorized read
snapshot. The available and unavailable responses carry coverage metadata.
[Forecast API](forecasts-api.md) · [Forecasting ADR](../decisions/026-operational-forecasting.md)

## Waste projection

The listing projection service resolves the current scoped inventory,
acquisition costs, today's sales, and forecast in the same read-only
snapshot. It calls the operational forecast service directly. The pure
expiry simulation takes Decimal quantities and dated batch balances,
while the orchestration service handles valuation, overflow, and paging.
[Projection API](waste-projection-api.md) ·
[Projection ADR](../decisions/027-expiry-waste-projection.md)

## Replenishment recommendations

The read-only listing recommendation reuses the forecasting session and scoped
inventory and procurement reads. The pure decision policy compares a baseline
with dated submitted supply and a bounded set of new-order candidates in the
shared FEFO simulator. Candidate evaluation maintains fixed coverage windows
and applies operational ordering terms, arrival stock targets, and a strict
expiry guard. [Recommendation API](replenishment-api.md) ·
[Replenishment ADR](../decisions/028-advisory-replenishment.md)

## Discount recommendations

The single-listing read reuses the forecast snapshot and scoped projection
inventory and sales queries. The service prepares the Decimal FEFO inputs and
passes them to a database-independent policy. Repricing at baseline demand
reuses its allocations, and a second FEFO run evaluates the analytical
additional-sales target. [Discount API](discount-recommendation-api.md) ·
[Discount ADR](../decisions/029-advisory-discount-recommendations.md)

## Errors, testing and authorization

Legacy auth and the same-origin browser routes use the same services and
PostgreSQL sessions. The browser route guard validates origin, headers,
media and streamed size before auth work. The browser layer issues or
clears the cookie after the service outcome. Business routes and the
profile endpoint continue to use bearer authentication. The auth OpenAPI
responses describe the sanitized error object and relevant headers.
[Auth API](authentication-api.md) · [Browser transport ADR](../decisions/030-browser-authentication.md)

Readiness returns a generic 503 when its query fails. The API sanitizes
credentials, scope, validation and database errors. Recognized transient
database errors return 503 and unexpected failures return 500. Catalogue services
translate allowlisted PostgreSQL integrity failures after rollback. [Catalogue API](catalogue-api.md#error-responses)

Unit tests override the session dependency or mock database infrastructure.
PostgreSQL tests cover readiness, privileges, constraints, rollback and the guarded
migration round trip. Authentication tests exercise replay, transaction races, session expiry and current tenant grants.
[Test database safeguards](development-environment.md#test-database-and-migrations)

Protected routes use the bearer and current-user dependencies. Catalogue services
verify tenant scope in queries, recheck authorization in mutation transactions,
and retrieve page rows and their total from one authorized relation. The catalogue
management lock applies to these writes and has its own throughput trade-off.
[Authentication architecture](authentication.md) · [Catalogue write serialization](../decisions/018-catalogue-write-serialization.md)

Procurement uses a shared organization lock and narrower supplier, order, and
line locks. Catalogue retirement uses its exclusive organization lock when
checking outstanding orders. Order detail retrieves its header, complete-order
total, and item page in one statement. [Procurement API](procurement-api.md) · [Procurement locking](../decisions/019-procurement-locking.md)

Receiving locks the purchase order before reading cumulative receipts, writing
batches and opening movements, and advancing the order. The receipt itself is
the durable idempotency result. The shared organization lock coordinates with
catalogue retirement. Operational inventory uses the same shared organization lock
and takes an exclusive scoped batch lock for corrections and transitions. Cached
quantity, movement, status event and replay data commit as one transaction where
applicable. Sales and all stock or sellability changes also take scoped listing locks
before batch locks. Sales uses the FEFO candidate query after this coordination point,
locks the selected batches and records the resulting allocations and ledger movements.
[Sales and FEFO](../decisions/022-sales-fefo.md) · [Inventory operations](../decisions/021-inventory-operations.md) [Inventory API](inventory-api.md) · [Receiving ADR](../decisions/020-inventory-receiving.md)

Confirmed waste uses the shared inventory coordination helper, locks its exact batch and writes the waste record, movement, cached balance and any closure event in one service transaction. [Waste recording](../decisions/023-waste-recording.md)
