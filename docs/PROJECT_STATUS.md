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
| 4.1 — Organization and Product Catalogue Management | Tenant-scoped organization, store and catalogue APIs, including listing reactivation, on the existing ten-table schema |
| 4.2 — Supplier and Procurement Management | Scoped supplier and purchasing terms, internal draft/submit/cancel workflows, and four new tables in revision `0003` |
| 5.1 — Inventory Foundation and Receiving | Idempotent purchase-order receiving, batch balances, opening ledger movements, and scoped history in revision `0004` |
| 5.2 — Inventory Operations and Expiry Tracking | Opening stock, adjustments, lifecycle history, stock summaries, expiry views, reconciliation and the FEFO query foundation in revision 0005 |
| 6.1 — Sales Recording and Transactional FEFO | Live multi-item sales, allocation-linked SALE movements, historical financials and scoped sales reads in revision 0006 |
| 6.2 — Waste Recording and Transactional Inventory Deduction | Confirmed disposal, exact batch deductions, historical acquisition cost and scoped waste history in revision 0007 |
| 7.1 — Operational Analytics | Six scoped read-only reports over live sales, recorded waste and the current store inventory snapshot. Revision 0007 is unchanged. |
| 7.2.1 — Dataset Foundation and Source Provenance | Separate ML environment, canonical daily sales Parquet, versioned provenance manifests, streaming quality checks and immutable local publication. |
| MVP-ML-01 and MVP-ML-02 — Synthetic sales and publication | Reproducible 3,600-row simulated daily sales dataset with immutable publication and verification. |
| MVP-ML-03 through MVP-ML-05 — Contracts, baselines and evaluation | Typed forecasting contracts, three baseline models and expanding-window evaluation on simulated sales. |
| MVP-ML-06 — Inference interface | Public replaceable forecasting service, output validation, dependency-free inference and standalone demonstration. |
| MVP-BE-01 — Operational forecasting | One scoped on-demand listing forecast backed by recorded sales. [Forecast API](architecture/forecasts-api.md) |
| MVP-BE-02 — Forecast-based waste projection | One scoped listing expiry scenario with daily and batch outcomes and acquisition-cost exposure. [Projection API](architecture/waste-projection-api.md) |
| MVP-BE-03 — Replenishment Recommendations | Completed and approved. One advisory order-now decision for a listing, with scheduled outstanding receipts, supplier constraints and strict expiry checks. [Replenishment API](architecture/replenishment-api.md) · [Policy and metrics](architecture/replenishment-policy.md) · [ADR-028](decisions/028-advisory-replenishment.md) |
| MVP-BE-04 — Discount Recommendations | Implemented. The seven-day expiry assessment returns a same-day listing markdown and financial comparisons. [Discount API](architecture/discount-recommendation-api.md) · [ADR-029](decisions/029-advisory-discount-recommendations.md) |
| BQ-01 — Backend Quality Audit | Completed and reviewed. [Backend quality backlog](architecture/backend-quality-backlog.md) |
| BQ-02 — Database and API Performance | Implemented scoped outstanding-order receipt validation using existing indexes. [Guarded plans](architecture/replenishment-policy.md#outstanding-order-query-performance) |
| BQ-02.1 — Open-Order Selection Optimization | Implemented a scoped listing-item probe for each eligible order header. [Guarded plans](architecture/replenishment-policy.md#bq-021-open-order-selection) |
| BQ-03.1 — API Contract and Browser Authentication | Implemented auth OpenAPI corrections and same-origin browser session routes. React coordination and real-browser verification are pending. [Auth API](architecture/authentication-api.md) · [ADR-030](decisions/030-browser-authentication.md) |

**Next milestone** — BQ-03.2 Public-Edge Security after BQ-03.1 review.
M5 ingestion and advanced forecasting are deferred until
after the platform MVP.

## 3. Current technology stack

- **Implemented** — Python 3.12 and uv, FastAPI and Uvicorn, Pydantic v2 and Pydantic Settings, PostgreSQL 17, synchronous SQLAlchemy 2.0 and Psycopg 3, Alembic, Docker Compose, PyJWT and pwdlib with Argon2id. Pytest, HTTPX, Ruff and strict mypy support verification.
- **Planned or conditional** — React and TypeScript for the frontend, forecasting and optimization tooling for research, and Redis, Celery, MLflow and cloud services when justified by those features.

## 4. Implemented functionality

- **Backend and database** — Layered modular monolith with a FastAPI application factory, lifespan-managed engine, request-scoped sessions, liveness and database readiness endpoints. Local PostgreSQL runs in Ubuntu WSL via Docker Compose with a persistent volume and separate development, migration and test timeout settings.
- **Tables** — Revision `0001` creates eight foundation tables and revision `0002` adds two authentication tables. Revision `0003` adds four procurement tables and the store-product key. Revision `0004` adds receipt, batch and movement tables and the order-item key. Revision 0005 adds receipt sources, status events and lifecycle requests for 19 application tables. Revision 0006 adds sales, sale items and sale allocations, bringing the total to 22. Revision 0007 adds waste_records and its exact WASTE ledger relationship for 23 tables. [Database schema](architecture/database-schema.md)
- **Authentication and authorization** — Login, refresh, logout, logout-all and current-user endpoints. Argon2id protects passwords. Signed access tokens default to and are capped at 15 minutes. Rotating opaque refresh tokens use database-backed session checks and replay revocation. Authorization checks current organization and store grants. The member role deliberately grants `org.read` and `org.catalog.read`. Store access requires its own grant or the owning organization administrator’s override.
- **Bootstrap and tenant isolation** — An interactive operator CLI creates the first organization and administrator only on an empty installation. Composite foreign keys enforce tenant consistency for related records. Application authorization and scoped queries enforce access.
- **Organization and catalogue management** — Organizations support scoped reads and permitted updates. Stores, categories, products and store-product listings support scoped management and explicit deactivation. Listings can be reactivated under their original identity while their parents are active. [Catalogue API](architecture/catalogue-api.md)
- **Procurement** — Suppliers and purchasing terms are organization-scoped. Store orders support drafts, item editing, submissions, cancellations, and terminal history inspection under existing grants. Submitted order lines preserve captured costs and ordering terms. [Procurement API](architecture/procurement-api.md)
- **Inventory** — Procurement and opening stock record batch cost, provenance and receipt currency. Adjustments pair signed movements with cached balances. Quarantine, release and terminal closure have status history. Store-scoped reads include summary, expiry and reconciliation, and the repository exposes reusable sellable-stock selection in FEFO order. [Inventory API](architecture/inventory-api.md)
- **Sales** — Operational recording uses atomically allocated FEFO batches, historical prices and costs, currency-separated financial amounts, stable replay, and scoped history. Participating writers lock listings before batches. [Sales API](architecture/sales-api.md)
- **Waste** — Live operator-reported disposal deducts an exact batch with an atomically linked WASTE movement, historical cost, idempotent replay and optional terminal closure. [Waste API](architecture/waste-api.md)
- **Operational analytics** — Store-local sales and waste, reason and product breakdowns, a current inventory overview, and a UTC organization overview. Reports reuse existing role grants, financial snapshots and inventory eligibility in a PostgreSQL read-only, repeatable-read transaction. [Analytics API](architecture/analytics-api.md) · [Metric definitions](architecture/analytics-metrics.md)
- **Dataset foundation** — The independent ML project stores canonical daily sales as local Parquet with source lineage, strict manifests and quality reports. Validated dataset versions are published under a per-version claim. An original local fixture exercises publication, reuse and reading. [Dataset foundation](architecture/dataset-foundation.md)
- **Operational forecasting** — Seasonal Naive (7) estimates recorded sales for 1–14 days from the most recent seven completed local dates with eligible recorded observations. The endpoint uses a read-only snapshot and the independent inference package. [Forecasting ADR](decisions/026-operational-forecasting.md)
- **Waste projection** — The listing service adjusts the current day's forecast for recorded sales, simulates FEFO over current sellable balances, and estimates projected expiry exposure by acquisition currency and provenance. [Projection ADR](decisions/027-expiry-waste-projection.md)
- **Replenishment** — The advisory service combines forecast sales, current sellable stock and dated outstanding supply, then compares bounded new-order scenarios under procurement and expiry constraints. [Replenishment ADR](decisions/028-advisory-replenishment.md)
- **Discounts** — The advisory service uses projected expiry risk to choose a same-day listing price subject to historical costs. It shows unchanged-sales and target-sales financial comparisons. [Discount ADR](decisions/029-advisory-discount-recommendations.md)
- **Test isolation and diagnostics** — PostgreSQL integration and migration tests require the explicit `wastewise_test` database and restricted role, verified before use. Database and signing settings are separate. Application and CLI boundaries sanitize database errors, and database parameter hiding and log controls limit credential exposure.

## 5. Current verification baseline

**Last verified implementation checkpoint before the pre-4.1 corrections.** Milestone 3.1 at `d00d131c35c4f11cb4a03c8ec8b4c9a6e30c714d` reported **135 passing tests** with one Starlette/httpx deprecation warning. Ruff lint and format checks passed. Strict mypy passed across **54 files**. Development and guarded test databases both reported **Alembic `0002 (head)`**. PostgreSQL tests exercised migration consistency and isolation, and Alembic offline SQL generation succeeded.

**Git snapshot for the pre-4.1 review.** The inspected `HEAD` was `68c7037e473b0b8ebf55af4200ba6ecee3e02a81`, a documentation commit adding this status file. At the start of the review, `main` and the local `origin/main` tracking ref matched at that commit, with earlier working-tree edits in `AGENTS.md`, `README.md` and the updated project plan.

**Executed on the pre-4.1 correction working tree.** The full suite passed **138 tests**, including the guarded PostgreSQL integration tests and three new access-token settings tests. The Starlette/httpx deprecation warning remains. Ruff lint and format checks and strict mypy passed across **54 Python files**. Read-only Alembic checks reported `0002 (head)` for both development and the guarded test database. Internal Markdown links and the Git diff were checked.

**Executed for Milestone 4.1.** The full suite passed **169 tests** with one existing Starlette/httpx deprecation warning. Ruff lint and formatting and strict mypy passed across **66 Python files**, and the uv lockfile check passed. Both PostgreSQL 17 databases reported `0002 (head)` and no Alembic upgrade operations. Each contained exactly the ten application tables with the expected named check constraints. OpenAPI describes 24 management operations across 15 paths. Internal documentation links, diff whitespace, and credential-pattern checks passed.

**Executed for Milestone 4.2.** The full suite passed **206 tests** with the existing Starlette/httpx deprecation warning. Ruff lint and formatting and strict mypy passed across **74 Python files**. The uv lockfile, internal documentation link, Git diff and credential-pattern checks passed. OpenAPI describes 22 procurement operations across 15 paths. The guarded migration round trip preserved foundation, authentication and catalogue sentinels. Development was then upgraded forward. Both PostgreSQL 17 databases report `0003 (head)`, fourteen application tables, and no unexpected Alembic operations.

**Executed for Milestone 5.1.** The full suite passed **235 tests** with one existing Starlette/httpx deprecation warning. The targeted PostgreSQL scope and movement-sign recheck also passed. Ruff lint and formatting and strict mypy passed across **82 Python files**. The uv lockfile, internal links, Git diff and credential-pattern checks passed. OpenAPI describes 59 operations including six new inventory operations. The guarded `0003 → 0004 → 0003 → 0004` migration round trip preserved foundation, authentication, catalogue and submitted procurement sentinels. Development was upgraded forward after verification. Both PostgreSQL 17 databases report `0004 (head)`, seventeen application tables, and no unexpected Alembic operations.

**Executed for Milestone 5.2.** All **264 tests** passed with the existing
Starlette/httpx deprecation warning. Ruff lint and format checks and strict
mypy passed across **85 Python files**. The uv lockfile, documentation links,
Git diff and added-line credential pattern checks passed. OpenAPI describes
**67 operations**. PostgreSQL 17.12 development and guarded test databases
both report **0005 (head)** and **19 application tables**. Alembic reported no
schema changes and the named check constraints matched on both databases.
Guarded tests verified the compatible procurement round trip, original receiving
replay and fail-closed downgrade for opening stock, adjustments, status events
and lifecycle requests, including a no-op request by itself. With a rolled-back
fixture of 2,500 receipts, batches and movements, the guarded upgrade and downgrade
took about 1.55 s and 0.04 s respectively. The FEFO plan used its partial index
with 9,500 mixed-status batches. Development was upgraded forward after guarded
verification.

**Executed for Milestone 6.1.** All **301 tests** passed with the existing
Starlette/httpx deprecation warning, using the process-local IPv4 loopback
override for the Windows/WSL endpoint. Ruff lint and formatting, strict mypy
across **93 Python files**, dependency lock consistency, OpenAPI, documentation
links, Git diff and added-line credential checks passed. OpenAPI documents
**70 operations** across 53 paths. Development and guarded test PostgreSQL 17.12
both report **0006 (head)** and **22 application tables**, with matching named
checks and foreign keys and no unexpected Alembic changes.

Guarded PostgreSQL tests covered concurrent sales and inventory writes on
both sides of the listing lock, midnight savepoint behavior, complete rollback,
historical replay, and exact currency-aware totals. The compatible migration
round trip preserved earlier inventory records and replay behavior. A downgrade
with sales history preserved the revision, schema and records. Representative
rolled-back fixtures with 9,500 rows showed the FEFO partial index and scoped
sales history indexes in use. Development was upgraded forward after guarded
verification. [ADR-022](decisions/022-sales-fefo.md) ?
[Windows/WSL verification](architecture/development-environment.md#windows-loopback-and-postgresql-test-runtime)

**Executed for Milestone 6.2.** All **344 tests** passed with the existing
Starlette/httpx deprecation warning. Ruff lint and formatting and strict mypy
across **101 Python files** passed. Dependency lock consistency, offline
migration SQL, OpenAPI, documentation links, Git diff and added-line
credential checks passed. OpenAPI documents **73 operations** across 55 paths.

Docker Desktop reported the existing PostgreSQL container healthy. The tests
and live checks used the documented process-local IPv4 loopback override.
Development and guarded test identities, permissions and isolation were checked
at revision 0006 before migration. The guarded migration round trip preserved
foundation, authentication, catalogue, procurement, inventory and sales
sentinels, including prior replay outcomes. A downgrade containing waste
history failed and preserved revision, schema and data. Concurrency tests
covered both listing-lock orderings for sales, receiving, opening stock,
adjustments, quarantine and release, as well as same-batch deductions,
retirement, independent listings, grant changes and midnight waits.

Representative guarded fixtures with 9,500 waste records used the scoped
store/time and batch/time indexes and the unique movement link. Development
was upgraded forward after guarded verification. Both PostgreSQL 17.12
databases are at **0007 (head)** with **23 application tables**, matching named
checks and foreign keys, and no unexpected Alembic operations.
[Waste API](architecture/waste-api.md) and [ADR-023](decisions/023-waste-recording.md)

**Executed for Milestone 7.1.** All **363 tests** passed, including 19 new
analytics test cases, with the existing Starlette/httpx deprecation warning.
Ruff lint and formatting, strict mypy across **108 Python files**, and the uv
lock consistency check passed. The app generates **79 OpenAPI operations across
61 paths**, including six read-only analytics routes. The ORM still has
**23 application tables**, the checked-in head remains **0007**, and the
existing migrations, indexes and dependencies are unchanged.

Read-only checks used the documented Windows/WSL IPv4 loopback override.
Development and the guarded test database both reported PostgreSQL 17.12,
Alembic **0007**, **23 application tables**, **204 matching named constraints**
and no Alembic metadata differences. Internal links and anchors, Git diff
whitespace, and added-line credential checks passed.

Guarded PostgreSQL tests covered cost completeness and provenance, date
boundaries and DST, historical visibility, tenant permissions, read-only
enforcement, concurrent snapshot behavior and pooled connection cleanup.
The representative rolled-back plan fixture had four stores, 80 products,
320 listings, 1,280 batches, 9,600 sales, 19,200 sale items, 38,400 allocations
and 12,000 waste records. Total measured statement execution times were about
1.3 ms for one-day sales, 38 ms for 92-day daily sales, 141 ms for 366-day
store sales, 111 ms for the 92-day organization sales and waste aggregates,
14 ms for 92-day daily waste, 12 ms for 366-day weekly waste, 24–25 ms per
ranking page and 1.5 ms for the current inventory rollup. The plans used scoped
index or bitmap access on narrower fact queries and sequential scans with hash
joins for the broader organization aggregates. Sorts stayed in memory and the
reported plans had no temporary block I/O. These are local warm-fixture
measurements. [Analytics API](architecture/analytics-api.md) ·
[ADR-024](decisions/024-operational-analytics.md)

**Executed for Milestone 7.2.1 from `980e37d`.** Windows Python 3.12.12
installed and imported the independent ML package with PyArrow 26.0.1 using
uv 0.10.2. The locked ML sync and lock check passed. **86 ML tests** passed,
including ordered multi-part validation, logical hash comparisons, recovery,
and concurrent processes exercising the same version claim. Ruff lint and
formatting and strict mypy across **13 ML Python files** passed. The example
published and then reused a verified four-row dataset in a local root. The
lock contains a Linux CPython 3.12 x86-64 wheel. Linux execution was unverified
because WSL access was denied in the execution environment.

All **363 backend tests** passed with the existing Starlette/httpx
deprecation warning. Ruff lint and formatting, strict mypy across **108**
backend Python files and the backend uv lock check passed. OpenAPI still
reports **79 operations across 61 paths**. Development and guarded test
PostgreSQL 17.12 had **Alembic 0007**, **23 application tables** and **204
matching named constraints**, with no metadata differences. The checks used
the documented Windows/WSL IPv4 loopback override. No backend code, lock,
migration or permission changes were needed. Checks also passed for 263
internal documentation links and anchors, Git whitespace, credential
patterns, generated artifact ignores, and tracked artifact sizes.
[Dataset foundation](architecture/dataset-foundation.md) ·
[ADR-025](decisions/025-dataset-foundation.md)

**Executed for MVP-BE-01.** All **156 ML tests** and **384 backend tests**
passed, including the guarded PostgreSQL integration tests. The existing
Starlette/httpx warning remains. Ruff, configured strict mypy, and both uv
lock checks passed. Both databases reported Alembic **0007 (head)** with no
metadata drift. Fresh Windows inference and backend installs and a non-root
Linux container smoke test ran without optional ML dependencies. OpenAPI lists
**80 operations**. The synthetic dataset published and reused successfully
under a fresh root, and backtesting reproduced **15.75% WAPE** for Seasonal
Naive (7) on simulated observations.
The guarded listing query returned seven days in about **3.3 ms** on a local
fixture with 2,400 older rows. PostgreSQL read the bounded headers once using
the existing sales timestamp index. This fixture does not establish production
latency.

**Executed for MVP-BE-02.** All **404 backend tests**, including guarded
PostgreSQL integration tests, and all **156 ML tests** passed. The focused
projection suite had 20 tests. The existing Starlette/httpx warning remains.
Ruff, configured strict mypy, and both uv lock checks passed. The complete API
examples round-trip through the response schema, and OpenAPI lists 81 operations.
Development and guarded PostgreSQL both reported Alembic `0007 (head)` with no
metadata changes. The Linux API image built and ran inference and expiry simulation
as a non-root user.

On the local guarded fixture, the grouped inventory read returned two
currency groups in about 5.7 ms and the 5,000-row detail read took about
7.4 ms. PostgreSQL used sequential inventory and receipt scans with a hash
join for that dense fixture. The current-day sum over 6,000 sales used the
existing sales timestamp and sale-item indexes and took about 16.6 ms.
All three plans used shared buffers without physical or temporary I/O.
An independent, fully rolled-back fixture with 5,000 positive batches in
one listing and 6,000 additional sales measured 11.7 ms for grouped stock,
12.8 ms for details, and 17.1 ms for current-day sales. Its inventory plans
used the positive-stock index and a nested-loop receipt join.
At the cap, a 14-day request with a fixture forecast and 200 detail rows
took about 222 ms and serialized 91,237 bytes. The pure simulation with
tracing enabled took about 146 ms and peaked at 1,833,850 traced bytes.
These local measurements do not establish production throughput.

**Executed for MVP-BE-03.** All **420 backend tests**, including guarded
PostgreSQL integration tests, and **156 ML tests** passed. The existing
Starlette/httpx warning remains. The 29 focused replenishment and simulation
checks also passed. Ruff lint and formatting, configured strict mypy,
and both uv lock checks passed. Development and guarded PostgreSQL have
23 application tables at Alembic `0007 (head)`, with no ORM metadata drift.
OpenAPI lists 82 operations across 64 paths. All five complete response examples round-trip with their
expected decisions and quantity and cost checks. The Linux image built
and ran forecast inference and replenishment as a non-root user in a
network-isolated container.

The approved limits are 5,000 positive physical batches, 256 scoped open
purchase-order lines, 16 eligible suppliers, and three distinct candidate
quantities per supplier. The service forecasts 14 local dates, uses
three-day review and post-delivery coverage windows, and returns at most
three alternative suppliers. The joint cap allows 49 simulations including
the baseline. [Replenishment policy](architecture/replenishment-policy.md)

The guarded joint-cap fixture included 128 split receipts. An untraced
request with a fixture forecast took **915 ms** for **49 simulations**,
including **600 ms** of policy execution, and returned 6,545 bytes. The
traced request took 6.362 s and peaked at **12.93 MB** of traced allocations
(12,929,551 bytes).

In the rolled-back plan fixture, indexed stock and current-day sales over
6,000 headers took about 13.8 ms and 16.2 ms. The raw per-line receipt sum and
the bounded per-line sum with provenance validation returned the same
256 quantities. They took about 10.5 ms and 323 ms, with 15,443 and 1,369,478
shared buffer hits respectively. In a prior run over the same data shape,
pre-aggregation took about 1.31 s and timed out
during the earlier full suite. The selected shape uses order-item indexes,
and the receipt identity check can still use a sequential scan under local
planner estimates. The plans had no physical reads or temporary I/O in the
reported run. These fixture results do not establish production throughput.

**Executed for MVP-BE-04.** All 451 backend tests passed, including 248
guarded PostgreSQL tests. The independent ML suite passed all 156 tests.
Ruff lint and formatting, configured strict mypy, and both uv lock checks
passed. The existing Starlette/httpx deprecation warning remains.
The development and guarded PostgreSQL databases both report Alembic
`0007`, 23 application tables, and zero ORM metadata drift. Generated
OpenAPI contains 83 operations across 65 paths. All six complete discount
responses validate against the response schema. A non-root Linux container
passed a read-only, network-isolated forecast, FEFO, markdown, and OpenAPI
smoke test. The milestone adds no schema, dependency, or grant changes.

The guarded discount fixture used a fixed forecast for one, 500, and 5,000
positive batches. All three responses used two FEFO runs. Each baseline
projected expiry on the first date. Request times without tracing were
75.7, 42.3, and 378.1 ms, including 0.2, 3.7, and 173.6 ms in the pure policy.
Responses were 3,272, 5,847, and 5,868 bytes. Tracing-enabled requests took
51.1, 118.3, and 838.1 ms, including 1.1, 27.6, and 307.2 ms in the policy,
with peak traced allocations of 214,553, 1,551,604, and 14,464,330 bytes.
These are local fixture measurements.

Guarded `EXPLAIN (ANALYZE, BUFFERS)` measured 10.3 ms for grouped stock and
11.9 ms for details at 5,000 batches, with 5,139 shared buffer hits each.
The current-day sales sum took 18.6 ms over a 6,000-header fixture and
recorded 24,065 shared buffer hits. These plans had no physical reads or
temporary I/O. The existing seven-date forecast query completed in 3.1 ms
on its separate guarded fixture with 2,400 older listing observations.

**Executed for BQ-02.** All 453 backend tests passed, including 250 guarded
PostgreSQL tests. All 156 independent ML tests passed. Ruff, configured strict
mypy and both offline uv lock checks passed. The existing Starlette/httpx
warning and exploration typing exclusion remain. OpenAPI still contains
83 operations across 65 paths. PostgreSQL 17.12 reports revision `0007`,
23 registered application tables and zero metadata differences on development
and guarded test databases. The rebuilt Linux image passed a non-root,
read-only, network-isolated smoke test.

BQ-M01 is resolved for the comparable joint-cap fixture. Five warm plans
reduced median validated query time from 425.0 ms to 15.3 ms and shared
buffer hits from 1,370,763 to 16,404. Exact outstanding quantities and
fail-closed receipt behavior are preserved, with no schema, index, dependency
or API contract change. The paired HTTP fixture retained the same decision
and 49 simulations. Deep order history remains a separate bottleneck
and the auth OpenAPI mismatch is pending for BQ-03.
[Replenishment measurements](architecture/replenishment-policy.md#outstanding-order-query-performance) ·
[Quality backlog](architecture/backend-quality-backlog.md)

**Executed for BQ-02.1.** All 454 backend tests passed, including 251 guarded
PostgreSQL tests, and all 156 independent ML tests passed. Ruff, configured
strict mypy, both uv lock checks, the fresh Linux image build, and the
non-root, network-isolated smoke test passed. OpenAPI contains 83 operations
across 65 paths. Both PostgreSQL 17.12 databases remain at Alembic `0007` with
23 application tables and zero ORM metadata differences.

BQ-M05 is resolved on the guarded deep-order fixture. The query starts from
eligible order headers and probes the scoped listing item before the
cap-plus-one limit. With the same deep fixture rows, a 6.98 s baseline
sample dropped to a 5.57 ms median and shared hits fell from 19,900,218 to
8,535. The receipt aggregation and API contract are unchanged. The paired
joint-cap requests returned equivalent decisions and used 49 simulations.
The auth response contract and browser transport are next for BQ-03.1,
following review. [Guarded plans](architecture/replenishment-policy.md#bq-021-open-order-selection)

**Executed for BQ-03.1 Phase B.** All 533 backend tests passed, including 267
guarded PostgreSQL tests, and all 156 independent ML tests passed. Ruff lint
and formatting, configured strict mypy, and both uv lock checks passed. The
Linux Docker build and non-root, read-only, network-isolated smoke checks
passed. OpenAPI contains 87 operations across 69 paths with unique operation
IDs. Both PostgreSQL 17.12 databases are at Alembic `0007` with 23 application
tables and zero ORM metadata differences.

BQ-M02 is resolved. BQ-H02 backend support covers cookie rotation, request
guards, session binding, lock races, and failure recovery. React coordination
and real-browser verification are pending. The existing Starlette/httpx
warning and exploration typing exclusion remain. [Auth API](architecture/authentication-api.md) ·
[Browser handover](architecture/authentication.md#browser-frontend-handover)

## 6. Important architectural constraints

- Services own business transaction boundaries. Repositories issue queries and locks without committing. Keep HTTP concerns in routes and validation in schemas. [Backend architecture](architecture/backend-architecture.md)
- Authenticate and authorize using current user, session and membership state. Check active scopes and constrain queries by the authorized organization and store. Preserve deny-by-default behavior and composite tenant constraints. [Authentication and authorization](architecture/authentication.md) · [Database schema](architecture/database-schema.md)
- Keep local secrets in ignored configuration or process environment. Suppress raw driver diagnostics and avoid credential-bearing telemetry. [Development environment](architecture/development-environment.md#credential-safe-database-diagnostics)
- Preserve the isolated PostgreSQL guards. Use reviewed Alembic revisions, test upgrades and downgrades only against the guarded test database, and apply verified upgrades to development. Preserve existing data, credentials, ownership and volumes. [Database and migration workflow](architecture/development-environment.md#test-database-and-migrations)

## 7. Remaining limitations and technical debt

- **Catalogue write throughput** — Management writes to one organization serialize on its row. Participating inventory, sales and waste writers use listing and batch coordination. Store, category and product reactivation remain deferred. [Catalogue write serialization](decisions/018-catalogue-write-serialization.md) · [Sales coordination](decisions/022-sales-fefo.md)
- **Procurement boundaries** — Submission records an internal order. Totals exclude taxes, freight and other fees. Orders with receipts cannot be cancelled. Partial-order closure, supplier returns and reversals are deferred. [Procurement API](architecture/procurement-api.md)
- **Inventory boundaries** — Expiry derives from the store-local date. Same-actor writes serialize. Distinct receipt keys or actors can duplicate physical stock. Expected-balance comparison cannot detect intervening changes that restore the same quantity. Lifecycle requests have no automatic cleanup. Ledger and status records are append-only through application services. Downgrade rejects history that revision 0004 cannot represent. [Inventory operations ADR](decisions/021-inventory-operations.md)
- **Sales boundaries** — A sale is limited to 50 listings and 200 allocations. The FEFO guarantee covers participating writers. Listing and actor contention can serialize work. External references do not independently deduplicate sales. Estimated batch costs can produce estimated profitability. Incompatible cost currencies leave profit and margin null. [Sales API](architecture/sales-api.md)
- **Waste boundaries** — An operator report describes one batch and observed disposal. Reasons can leave the underlying cause unresolved. Distinct keys or actors can duplicate a disposal. Estimated costs produce estimated acquisition-cost impact. Reversals and historical imports require separate workflows. [Waste API](architecture/waste-api.md)
- **Analytics boundaries** — Store inventory is a current snapshot. Historical transaction groups use current product labels and immutable financial snapshots. Bounded response sizes still allow aggregation work to grow with transactional volume. Local query plans do not establish production throughput. [Metric definitions](architecture/analytics-metrics.md) · [Operational analytics ADR](decisions/024-operational-analytics.md)
- **Public deployment prerequisites** — Trusted HTTPS termination, public-edge rate and request limits, compromised-password screening and Argon2 load testing, secure account recovery, audit logging, session retention cleanup, signing-key rotation and least-privilege database roles remain open. Browser login and refresh use the implemented cookie and CSRF controls. React coordination and real-browser verification remain pending. [Deployment boundary](architecture/authentication.md#bootstrap-and-deployment-boundary)
- **Migration compatibility** — `/health/ready` verifies database connectivity only. Verify compatibility between the deployed application and the database migration revision before production deployment. [Backend architecture](architecture/backend-architecture.md#request-lifecycle-and-transaction-ownership)
- **Non-blocking development limitations** — The development database still uses the local superuser. The Starlette/httpx warning remains. Debugger locals, container environment inspection and server or proxy logs sit outside application diagnostic controls. [Development environment](architecture/development-environment.md)
- **Forecasting limits** — Unknown days block inference. Stockouts and incomplete capture can censor recorded sales. A listing edit, including a price or threshold change, restarts the conservative history eligibility period. Synthetic data deliberately used weekly seasonality. Real-world accuracy and waste reduction remain unmeasured. Eight existing exploration typing errors remain outside the runtime type-check targets. [Synthetic evaluation](../ml/reports/mvp_forecast_evaluation.md)
- **Projection limits** — Today's adjustment uses unverified transaction capture. The projection assumes no future stock changes or demand interventions. Beyond-horizon dated balances remain unresolved. Detail pages recompute on a live snapshot and the listing input cap is 5,000 positive batches. [Projection metrics](architecture/waste-projection-metrics.md)
- **Replenishment order history** — BQ-02 and BQ-02.1 remove the repeated broad batch and order scans seen on the guarded fixtures. Open-line selection can still scale with eligible order headers and a single scoped order-history scan. Policy simulation remains the largest timed component in the joint-cap HTTP fixture. [Replenishment measurements](architecture/replenishment-policy.md#outstanding-order-query-performance) · [Quality backlog](architecture/backend-quality-backlog.md)
- **Replenishment assumptions** — Expected delivery dates are unconfirmed, same-day arrivals are assumed available before remaining sales, and the product's default shelf life is an assumption for future receipts. Missing perishable shelf life can exclude incoming stock or block a new recommendation. Dated balances past day 13 remain unresolved. The strict waste guard can reject orders that trade additional expiry waste for improved service. Recommendations are advisory, and real-world savings and waste reduction remain unmeasured. [Replenishment policy](architecture/replenishment-policy.md)
- **Discount assumptions** — The heuristic uses today's price and current stock over seven local dates. Incompatible batch currencies can block a markdown, estimated costs carry uncertainty, and dated stock beyond the assessment remains unresolved. The sales target is conditional and the model has no causal price-response estimate. [Discount policy](architecture/discount-policy.md)
- **Timezone verification** — The Windows backend resolves representative IANA keys with the locked dependency. Guarded discount tests exercise New York's DST date boundaries, and the Linux smoke test resolved Asia/Colombo. [Catalogue API](architecture/catalogue-api.md#request-and-response-fields)

## 8. Next milestone

1. BQ-03.2 — Public-Edge Security after BQ-03.1 review, followed by BQ-03.3 Database and Operational Hardening.
2. BQ-04 — Backend release checkpoint.
3. CI/CD and reproducible demo data.
4. Frontend development.
5. End-to-end testing.
6. Deployment and portfolio documentation.
7. Advanced ML and optimization, including authorized M5 acquisition, EDA,
   and point-in-time dataset preparation from milestones 7.2.2 and 7.2.3.
[Updated project plan](architecture/WasteWise_AI_Project_Plan_Updated.md)

## 9. Documentation map

| Document | Authority |
| --- | --- |
| [Updated project plan](architecture/WasteWise_AI_Project_Plan_Updated.md) | Scope, milestone sequence and research objectives |
| [System architecture](architecture/system-architecture.md) | Implemented and proposed system boundaries |
| [Backend architecture](architecture/backend-architecture.md) | Layer responsibilities, session lifecycle and transaction ownership |
| [Database schema](architecture/database-schema.md) | Implemented tables, constraints, indexes and relationships |
| [Authentication and authorization](architecture/authentication.md) | Session lifecycle, API contract, role matrix and deployment requirements |
| [Authentication API](architecture/authentication-api.md) | Legacy and browser contracts, error statuses, cookie and request guards |
| [Catalogue API](architecture/catalogue-api.md) | Milestone 4.1 contracts, pagination, scoped writes and lifecycle rules |
| [Procurement API](architecture/procurement-api.md) | Supplier and order contracts, pricing snapshots, and lifecycle rules |
| [Inventory API](architecture/inventory-api.md) | Receiving, idempotency, batch history and expiry behavior |
| [Sales API](architecture/sales-api.md) | Live sale contract, historical financial totals and visibility |
| [Waste API](architecture/waste-api.md) | Observed disposal, WASTE movements, acquisition cost and visibility |
| [Analytics API](architecture/analytics-api.md) and [metric definitions](architecture/analytics-metrics.md) | Store and organization reports, periods, snapshot guarantees and metric interpretation |
| [Dataset foundation](architecture/dataset-foundation.md) and [ML setup](../ml/README.md) | Dataset contracts, provenance, local publication, reproducible fixture and integration boundaries |
| [Replenishment API](architecture/replenishment-api.md) and [policy and metrics](architecture/replenishment-policy.md) | Advisory order-now decisions, receipt assumptions, resource limits and examples |
| [Backend quality backlog](architecture/backend-quality-backlog.md) | Audit findings, performance follow-ups and release gates |
| [Discount API](architecture/discount-recommendation-api.md) and [policy and metrics](architecture/discount-policy.md) | Advisory listing markdowns, expiry risk, price floor, and financial comparisons |
| [Development environment](architecture/development-environment.md) and [README](../README.md) | Database safety, local setup and verification commands |
| [ADR index](decisions/README.md) | Accepted decisions and reserved identifiers |

## 10. Handover instructions

1. Read [AGENTS.md](../AGENTS.md), this status document, the project plan and the architecture references above. Inspect the actual models, authorization dependencies, service transaction boundaries, migration history and PostgreSQL test guards before proposing the design.
2. Check `git status --short --branch`, `git log -1 --oneline`, and the intended branch ancestry before beginning the next milestone. Identify any pending work and verify that the branch contains the required implementation.
3. Use the README for local setup and verification. Check PostgreSQL availability and the guarded test connection before rerunning integration tests. Report fresh results separately from earlier baselines. Begin the next milestone with its design review and record verified outcomes here after each completed milestone.
