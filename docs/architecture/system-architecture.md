# System architecture

WasteWise AI is a modular monolith for supermarket inventory and food waste reduction.
The backend records batch inventory, sales and confirmed waste. It exposes
operational reports, listing forecasts, expiry projections, replenishment
recommendations, and discount recommendations.
[Updated project plan](WasteWise_AI_Project_Plan_Updated.md)

## Implemented system

FastAPI exposes unversioned liveness and database readiness endpoints, five legacy
authentication routes, four explicitly enabled browser authentication operations,
and organization, catalogue, procurement, inventory, sales, waste, analytics,
forecasting, expiry projection, and recommendation routes. PostgreSQL holds twenty-three
application tables at revision `0007`. Requests and business modules share one backend process boundary, and
SQLAlchemy uses synchronous Psycopg connections. Alembic applies schema changes as
a separate command. [Backend architecture](backend-architecture.md) ·
[Implemented schema](database-schema.md)

```mermaid
flowchart LR
    Client["HTTP caller"] -->|"Operational APIs, forecasts, projections and recommendations"| API["FastAPI application"]
    API -->|"Readiness, session and scoped business transactions"| DB[("PostgreSQL 17")]
    API -->|"In-process forecasting"| ML["wastewise_ml inference"]
    Migration["Alembic command"] -->|"Versioned schema changes"| DB
```

The application owns the HTTP boundary. PostgreSQL enforces relational constraints,
including consistency within an organization. Those constraints do not authorize a
caller. The application checks session state and scoped grants on protected routes. The [authentication architecture](authentication.md) defines these checks. Inventory receiving links submitted order lines to physical batches and their opening ledger movements. Inventory operations support opening stock, stock adjustments, quarantine, release, and operational reports. Sales record transactional FEFO deductions with historical financial snapshots. Waste recording deducts operator-reported disposal and preserves its historical acquisition cost. [Catalogue API](catalogue-api.md) · [Procurement API](procurement-api.md) · [Inventory API](inventory-api.md) · [Sales API](sales-api.md) and [Waste API](waste-api.md)

Operational analytics aggregates committed sales and waste and reports current inventory value through scoped PostgreSQL queries. [Analytics API](analytics-api.md)

The operational forecast reads scoped sales from PostgreSQL and invokes
Seasonal Naive (7) inside the API process. The inference package and the
optional local dataset workflow share a source tree and have distinct
dependency requirements. [Forecast API](forecasts-api.md)

Listing expiry projection combines that forecast with recorded sales today
and current batch balances in one operational snapshot. A deterministic
FEFO simulation estimates expiry waste and acquisition-cost exposure.
[Waste projection API](waste-projection-api.md)

Replenishment recommendations use the same forecast and FEFO domain engine
with an explicit hypothetical receipt schedule. A scoped advisory read uses
current supplier terms and committed order progress to compare one-order
scenarios. [Replenishment API](replenishment-api.md)

Discount recommendations use seven local dates of forecast and FEFO results
to evaluate a listing-wide markdown for the remainder of today. The price
floor uses historical acquisition costs and comparisons expose the cost of
unchanged sales. [Discount API](discount-recommendation-api.md)

The standalone ML project publishes validated, source-labelled daily sales
datasets to local Parquet and JSON manifests. Its file store and dependency
lock are separate from the backend. No operational extraction or benchmark
ingestion is required for the local fixture workflow.
[Dataset foundation](dataset-foundation.md)

## Local development

The primary workflow runs Python on Windows and Docker Compose in Ubuntu WSL.
The PostgreSQL port is published on loopback. Development and automated tests use
separate databases and roles in the same PostgreSQL container. A named volume
persists both databases. Compose also defines an optional API container that uses
the internal `db` service name. Its image builds from the repository root with
the sibling backend and ML source trees.
[Development environment](development-environment.md)

```mermaid
flowchart LR
    Host["Host FastAPI and development Alembic"] -->|"Loopback SQL"| Dev[("wastewise")]
    Tests["Host Pytest and guarded Alembic"] -->|"Loopback SQL with restricted role"| Test[("wastewise_test")]
    subgraph WSL["Ubuntu WSL and Docker Compose"]
        subgraph PG["PostgreSQL container"]
            Dev
            Test
        end
        PG --- Volume[("postgres_data volume")]
        Optional["Optional API container"] -.->|"SQL via db service"| Dev
    end
```

## Target system and production proposal

| Status | Components |
| --- | --- |
| Implemented foundation | Health, authentication, catalogue management, procurement, inventory operations, sales, waste and operational analytics APIs with database-backed sessions and scoped role checks |
| Implemented dataset foundation | Independent ML environment, local Parquet, source lineage, manifest validation and safe publication for canonical daily sales |
| Implemented MVP forecasting | On-demand, store-scoped listing forecasts using a statistical baseline over recorded sales |
| Implemented MVP waste projection | On-demand listing expiry scenarios over current batches and recorded-sales forecasts |
| Implemented MVP replenishment | Single-listing order-now recommendations with supplier, stock and expiry constraints |
| Implemented MVP discounts | Same-day advisory listing markdowns with expiry-risk and financial scenarios |
| Browser authentication backend | Same-origin cookie refresh with in-memory bearer access for the future React client. Browser coordination and real-browser tests remain pending. [Transport contract](authentication-api.md) |
| Next milestone | BQ-03.2 Public-Edge Security, followed by BQ-03.3 database and operational hardening |
| Research after MVP | Authorized M5 ingestion and EDA, point-in-time dataset preparation, advanced forecasting, inventory simulation and policy evaluation |
| Conditional proposals | Redis and Celery for scheduling when required, MLflow and artifact storage for model lifecycle, and AWS hosting. The roadmap mentions EC2/S3 as candidates and RDS as optional. |

```mermaid
flowchart LR
    Staff["Store staff"] --> UI["Planned React dashboard"]
    UI -->|"HTTPS API"| Monolith["Planned feature modules in the FastAPI monolith"]
    Monolith -->|"Scoped reads and transactions"| Operations[("PostgreSQL operational data")]
    Data["Public and simulated data"] --> Analysis["Planned forecasting, simulation and optimization"]
    Monolith -.->|"Conditional job submission"| Jobs["Proposed Redis and Celery"]
    Jobs -.-> Analysis
    Analysis -.->|"Conditional tracking and storage"| Artifacts["Proposed MLflow and artifact storage"]
```

The target keeps the monolith as the operational API and retains PostgreSQL
transactions for related business writes. Background execution, if needed, can
move long-running analysis outside the HTTP request without splitting the
application into independent services. Operational records, public observations
and simulations must retain distinct provenance.

Production topology remains a proposal. Before production deployment, verify
that the deployed application and database migration revision are compatible.
The current readiness endpoint checks database connectivity only. Review runtime
and migration privileges, secret delivery, backup and recovery, observability and TLS.
Module boundaries keep related writes and deployment simple today. They rely on
explicit in-process contracts, and synchronous database access uses worker
capacity while queries are waiting. [Architecture decisions](../decisions/README.md)
