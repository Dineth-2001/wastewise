# WasteWise AI --- Intelligent Food Waste Reduction Platform

**Revision 2 — Backend-first implementation plan**

This revision retains the original ML and optimization objectives and expands the operational architecture, database and development workflow. Proposed choices are subject to validation during implementation.

## 1. Project overview

### Objective

Help supermarkets, restaurants and bakeries reduce food waste and operational costs through demand forecasting, batch-level inventory management and mathematical optimization.

### Initial scope

Focus on supermarkets and grocery stores selling perishable products. Extend to bakeries and restaurants later. Build a decision-support platform rather than an inventory system with an isolated ML model.

## 2. Core features

  -----------------------------------------------------------------------------------------------------------------
  Feature                    Functionality                                  Technical area
  -------------------------- ---------------------------------------------- ---------------------------------------
  Demand forecasting         Predict future product demand                  ML

  Expiry tracking            Track expiration dates at batch level          Software engineering

  Waste prediction           Estimate inventory at risk of expiry           ML

  Inventory optimization     Recommend order quantities and timing          Operations research

  Discount recommendations   Recommend markdowns for near-expiry products   Predictive analytics and optimization

  Anomaly detection          Detect unusual sales and waste patterns        ML

  Analytics dashboard        Visualize business performance                 Data science

  Automated alerts           Notify managers about high-risk inventory      Backend engineering

  Explainable AI             Explain predictions and recommendations        Explainable ML
  -----------------------------------------------------------------------------------------------------------------

### Example scenario

A supermarket has 100 units of yogurt expiring in three days. Forecast demand is 65 units, leaving 35 units at risk. The system recommends prioritizing the earliest-expiring batch, evaluating discounts, postponing unnecessary replenishment and notifying the manager. A 20% discount is an illustrative candidate, not an empirically established optimum.

## 3. Technology stack and justifications

**Current stack.** Python 3.12, uv, FastAPI, Pydantic and Pydantic Settings,
synchronous SQLAlchemy 2.0 with Psycopg 3, PostgreSQL 17, Alembic, Docker Compose,
Pytest and HTTPX, Ruff and strict mypy. The following selection table also
retains future candidates. React and the analytical stack are planned.
Redis, Celery, MLflow and cloud services are conditional proposals. CI and
browser testing remain planned.
  ----------------------------------------------------------------------------------------------------------------------------------
  Technology              Purpose and reason for selection                                             CV value
  ----------------------- ---------------------------------------------------------------------------- -----------------------------
  React                   Component-based interactive dashboard                                        Frontend engineering

  TypeScript              Static typing and maintainability                                            Type-safe development

  Tailwind CSS            Consistent responsive styling                                                UI development

  shadcn/ui               Reusable accessible UI components                                            Component design

  Apache ECharts          Forecast intervals, heatmaps and analytical charts                           Data visualization

  FastAPI                 Python-native ML integration, validation and OpenAPI documentation           REST APIs and model serving

  PostgreSQL              Relational integrity, transactions and batch-level inventory relationships   SQL and database design

  SQLAlchemy              Database access and ORM                                                      Persistence architecture

  Alembic                 Version-controlled database migrations                                       Schema management

  Redis                   Task broker and optional caching                                             Distributed systems

  Celery                  Scheduled forecasting, alerts and retraining                                 Background processing

  Python                  Mature ML and numerical ecosystem                                            ML engineering

  Pandas                  Tabular preprocessing and feature engineering                                Data science

  NumPy                   Vectorized numerical computation                                             Numerical programming

  Scikit-learn            Baseline models, preprocessing and evaluation                                Applied ML

  StatsForecast           Efficient statistical forecasting baselines                                  Time-series analysis

  LightGBM                Nonlinear relationships in structured retail data                            Gradient boosting

  XGBoost (optional)      Alternative boosting benchmark                                               Model comparison

  PyTorch (optional)      Neural forecasting experiments if justified                                  Deep learning

  SHAP                    Explain individual tree-model predictions                                    Explainable AI

  Google OR-Tools         Constrained inventory and markdown optimization                              Operations research

  Jupyter                 Exploratory analysis and experiments                                         Reproducible research

  MLflow                  Track parameters, metrics, artifacts and model versions                      MLOps

  Docker / Compose        Reproducible multi-component environments                                    Containerization

  GitHub Actions          Automated tests, linting and builds                                          CI/CD

  AWS EC2 / S3            Application hosting and artifact storage                                     Cloud deployment

  AWS RDS (optional)      Managed PostgreSQL                                                           Cloud databases

  Pytest / Playwright     Backend and end-to-end tests                                                 Quality assurance
  ----------------------------------------------------------------------------------------------------------------------------------

### Backend development standards

| Technology | Purpose and justification |
|---|---|
| Python 3.12 | Shared backend and ML ecosystem |
| PostgreSQL 17 | Pinned database major version with relational integrity and ACID transactions |
| SQLAlchemy 2.0 (sync) | Typed mappings and straightforward transaction management |
| Psycopg 3 | PostgreSQL driver |
| Pydantic v2 / Pydantic Settings | Typed API validation and environment configuration |
| uv | Dependency management and reproducible lockfile |
| Ruff / mypy | Formatting, linting and static type checking |
| Authentication libraries | PyJWT HS256 and pwdlib Argon2id. See [authentication architecture](authentication.md). |
| HTTPX / pytest-cov | API testing and coverage |

Start with FastAPI and PostgreSQL in Docker Compose. Use synchronous route handlers for blocking database access. Introduce Redis, Celery, MLflow and cloud services only when their respective features require them.

## 4. System architecture

The implemented backend is a layered modular monolith with health, authentication, catalogue, procurement, inventory, sales and waste endpoints and twenty-three application tables. The [system architecture](system-architecture.md) covers
the running system, local topology and planned production architecture. The
[backend architecture](backend-architecture.md) defines the current request path
and dependency and transaction conventions. The [development environment](development-environment.md)
describes database provisioning and safeguards. See the [ADR index](../decisions/README.md)
for accepted decisions.

The planned ML lifecycle covers ingestion, preprocessing, training, evaluation,
registration, inference and monitoring.

## 5. Machine learning implementation

### 5.1 Demand forecasting

Predict product-store demand over 1, 3, 7 and 14 days.

**Features:** historical sales, lagged sales, rolling averages, calendar information, holidays, promotions, price, product category and stock availability where available.

  Model            Reason
  ---------------- -------------------------------------------------
  Seasonal Naive   Establish a simple baseline
  SARIMA           Capture temporal patterns and seasonality
  LightGBM         Capture nonlinear effects and external features
  XGBoost          Optional alternative boosting benchmark
  LSTM             Optional neural sequence model

Start with Seasonal Naive, SARIMA and LightGBM. Evaluate using MAE, RMSE, WAPE and forecast bias. Use chronological splits and rolling-window backtesting. Ensure lag features use only information available at prediction time. Sales may underestimate true demand during stockouts.

Advanced extension: probabilistic forecasting with prediction intervals or quantile forecasts to support decisions under uncertainty.

### 5.2 Waste prediction

Start with a rule-based baseline for a single batch:

$$W = \\max(0, I-D)$$

Here, I is inventory and D is forecast demand before expiry. For multiple batches, allocate demand using First Expired, First Out (FEFO). With uncertain demand, simulate scenarios and average the resulting waste rather than treating the point forecast as exact.

If historical waste labels are available, train supervised models.

  ---------------------------------------------------------------------------------------------------------------
  Component                           Selection
  ----------------------------------- ---------------------------------------------------------------------------
  Features                            Remaining shelf life, inventory, forecast demand, historical waste, price

  Classification target               Whether a batch experiences waste

  Regression target                   Units wasted

  Models                              Logistic Regression, Random Forest, LightGBM

  Classification metrics              Precision, recall, F1, PR-AUC

  Regression metrics                  MAE, RMSE
  ---------------------------------------------------------------------------------------------------------------

Use SHAP to explain model predictions. Clearly label any models trained on synthetic waste records.

### 5.3 Inventory optimization

Forecasting predicts what might happen; optimization recommends what to do.

Minimize the total cost:

$$C_{total}=C_{ordering}+C_{holding}+C_{waste}+C_{stockout}$$

Constraints include supplier lead times, storage capacity, shelf life, minimum order quantities, available inventory and service-level requirements.

  ---------------------------------------------------------------------------
  Approach                            Purpose
  ----------------------------------- ---------------------------------------
  Reorder point                       Traditional baseline

  Newsvendor model                    Single-period perishable inventory

  Mixed Integer Linear Programming    Multi-period constrained optimization

  Google OR-Tools                     Implement optimization solver
  ---------------------------------------------------------------------------

Compare traditional inventory policies against ML-driven policies.

### 5.4 Intelligent discount recommendations

The implemented MVP uses a seven-day expiry assessment, fixed urgency
tiers, and a same-day advisory price constrained by historical acquisition
costs. Its extra-sales replay uses an explicit target quantity. The response
function below is illustrative research scope. [MVP discount policy](discount-policy.md)

Evaluate candidate markdowns using predicted demand, revenue, acquisition cost, waste cost and business constraints. Estimate price elasticity from historical price and sales data where possible. Avoid interpreting observational price associations as causal effects without appropriate evidence.

Illustrative simulator: 100 units, original price LKR 300, acquisition cost LKR 180, baseline demand 65 units. For discount fraction d, assume demand = min(100, round(65 × (1 + 2d))). Revenue = demand × 300 × (1 − d). Batch profit = revenue − 18,000, excluding other costs. Evaluate discounts from 0% to 50%. This response function is assumed, not learned.

Keep managers in control of approvals. Never recommend selling products past applicable safety limits. Reinforcement learning is a future extension, not an MVP requirement.

### 5.5 Anomaly detection

Detect demand spikes, unusual waste, sudden sales drops and inventory discrepancies. Compare Z-score, IQR, Isolation Forest and forecast-residual methods.

## 6. Datasets and data strategy

  ---------------------------------------------------------------------------------------------------------------------------------------------------------
  Dataset                                                                                               Use
  ----------------------------------------------------------------------------------------------------- ---------------------------------------------------
  [M5 Forecasting](https://www.kaggle.com/competitions/m5-forecasting-accuracy/data)                    Product-level sales, prices and calendar features

  [Corporación Favorita](https://www.kaggle.com/competitions/favorita-grocery-sales-forecasting/data)   Grocery sales and promotions

  [Store Sales](https://www.kaggle.com/competitions/store-sales-time-series-forecasting/data)           Multivariate forecasting

  [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii)                      Transaction analysis

  [Open Food Facts](https://world.openfoodfacts.org/data)                                               Product metadata
  ---------------------------------------------------------------------------------------------------------------------------------------------------------

### Recommended strategy

Use M5 as the primary forecasting dataset. Build a synthetic perishable inventory simulator with batch arrivals, shelf life, expiry dates, supplier lead times, sales allocation, replenishment and waste records. M5 does not provide the complete batch-level expiry and waste information needed by the platform.

``` mermaid
flowchart TD
    A[Real retail sales data] --> B[Perishable inventory simulator]
    B --> C[Traditional inventory policy]
    B --> D[AI-driven policy]
    C --> E[Comparative evaluation]
    D --> E
```

If possible, obtain anonymized sales and waste records from a local grocery store or bakery in Sri Lanka and conduct a small pilot. Clearly distinguish real observations from simulated data. Do not claim simulated reductions as real-world achievements.

## 7. Database design

### 7.1 Scope and conventions

Use a normalized PostgreSQL operational database with batch-level inventory, multiple organizations and stores, and an auditable stock movement ledger. Introduce core and supporting tables as their workflows are implemented.

- UUID primary keys; snake_case plural table names.
- NUMERIC(14,4) for money and NUMERIC(14,3) for quantities; Python Decimal, not float. Enforce whole units for count-based products.
- TIMESTAMPTZ for events; DATE for expiry labels; store-specific IANA timezone for business dates.
- Required fields are NOT NULL unless marked optional. Use server defaults for creation timestamps and explicitly maintain update timestamps.
- Restrict deletion of historical records; deactivate master data instead.
- Use Alembic migrations, foreign keys, unique constraints and checks.
- Enforce tenant and store consistency using composite foreign keys where practical and transactional service validation otherwise.

### 7.2 Implemented foundation and planned core tables

Revision `0001` implements organizations, stores, users, two membership tables,
categories, products and store listings. The [database schema](database-schema.md)
is authoritative for columns, constraints, indexes and relationships. Tenant-scoped
composite foreign keys, canonical identifiers and controlled roles and units are
part of the implemented design.

Revision `0003` implements suppliers, supplier-product terms, purchase orders and purchase
order items. Revision `0004` adds receipt, batch and movement tables with
receipt-specific idempotency. Revision 0005 adds operational inventory and lifecycle
records. Revision 0006 implements sales, sale items and sale allocations with historical
price and acquisition-cost snapshots and exact scoped batch references. Revision 0007
implements waste_records with historical acquisition snapshots, structured observed
reasons and exact movement links. [Database schema](database-schema.md) and [Waste API](waste-api.md)

Text lengths should be explicitly defined in ORM models (e.g. names 150–200, SKU 50, email 255, codes 30–100; free-form notes TEXT). Statuses and roles must be constrained. Purchase order statuses: draft, ordered, partially_received, received, cancelled. Batch statuses: available, quarantined, closed. Waste reasons: expired, damaged, spoiled, quality_issue, other. Organization roles are `organization_admin`, `member` and `analyst`. Store roles are `store_manager`, `inventory_staff` and `analyst`. The permission matrix is implemented for the foundation roles. See the [authentication architecture](authentication.md#exact-permission-grants).

### 7.3 Planned relationships

The [implemented ER diagrams](database-schema.md#relationships) cover foundation revision
`0001` and authentication revision `0002`. The [procurement schema](database-schema.md#procurement-tables)
describes revision `0003`. The conceptual diagram below includes future transaction relationships.

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ SUPPLIERS : contracts
    PRODUCTS ||--o{ SUPPLIER_PRODUCTS : sourced_as
    STORES ||--o{ PURCHASE_ORDERS : places
    SUPPLIERS ||--o{ PURCHASE_ORDERS : fulfills
    PURCHASE_ORDERS ||--o{ PURCHASE_ORDER_ITEMS : contains
    STORE_PRODUCTS ||--o{ PURCHASE_ORDER_ITEMS : ordered_as
    PURCHASE_ORDER_ITEMS o|--o{ INVENTORY_BATCHES : received_as
    STORE_PRODUCTS ||--o{ INVENTORY_BATCHES : stocks
    STORES ||--o{ SALES : records
    SALES ||--|{ SALE_ITEMS : contains
    STORE_PRODUCTS ||--o{ SALE_ITEMS : sold_as
    SALE_ITEMS ||--|{ SALE_ALLOCATIONS : allocated_as
    INVENTORY_BATCHES ||--o{ SALE_ALLOCATIONS : fulfills
    INVENTORY_BATCHES ||--o{ WASTE_RECORDS : generates
    INVENTORY_BATCHES ||--o{ INVENTORY_MOVEMENTS : tracks
    SALE_ALLOCATIONS o|--o| INVENTORY_MOVEMENTS : records
    WASTE_RECORDS o|--o| INVENTORY_MOVEMENTS : records
```

The diagram is conceptual; actor foreign keys and tenant consistency keys are omitted for readability.

### 7.4 Supporting and ML tables

| Table | Important fields / purpose |
|---|---|
| Authentication sessions (implemented) | Revision `0002` adds auth_sessions and refresh_tokens. See the [schema](database-schema.md#authentication-tables). |
| Durable mutation idempotency (implemented) | Receiving, sales and waste persist scoped keys, versioned fingerprints and replay results on their respective records. |
| Dataset sources and daily sales observations (implemented locally) | Versioned manifests identify origin, lineage and artifacts. Canonical Parquet rows use source-scoped store and product identifiers. No operational dataset registry. [Dataset foundation](dataset-foundation.md) |
| daily_inventory_snapshots | store_product_id, date, opening_stock, closing_stock, stockout_duration (optional), data_source_id |
| price_history | store_product_id, price, effective_from, effective_to |
| promotions | store_product_id, discount, start_at, end_at |
| model_versions | id, model_type, version, mlflow_run_id, training_cutoff |
| forecast_runs | id, model_version_id, generated_at, status |
| demand_forecasts | forecast_run_id, store_product_id, target_date, predicted_quantity, lower_bound, upper_bound; unique run/product/date |
| waste_predictions | batch_id, model_version_id (optional for rule baseline), predicted_waste, risk_probability (optional), predicted_at |
| recommendations | store_product_id, batch_id (optional), type, parameters JSONB, status, explanation, generated_at, approved_by (optional), decided_at (optional) |
| recommendation_outcomes | recommendation_id, observed_waste, observed_revenue, evaluation_window, evaluated_at |
| alerts | store_id, batch_id (optional), severity, message, status, created_at |

The other supporting tables remain logical designs. Finalize ML schemas after dataset exploration. Keep simulation runs isolated from operational stock, with run identifiers, policy, seed and provenance. Do not invent transaction-level records when importing M5 daily sales. Missing stockout or promotion information must remain unknown rather than being treated as zero or false.

### 7.5 Constraints and indexes

Enforce positive transaction quantities, nonnegative balances and costs, valid date ordering, and movement sign/type consistency. Require matching source records for sale and waste movements. Enforce at most one movement per sale allocation or waste record. Add the sale/waste foreign keys to movements in the migration that creates those tables, rather than referencing nonexistent tables in earlier migrations.

Index foreign keys and frequent query patterns: sales(store_id, sold_at), inventory_movements(batch_id, occurred_at), waste_records(batch_id, wasted_at), purchase_orders(store_id, status), sale_items(store_product_id, sale_id), sale_allocations(batch_id), daily_sales_history(store_product_id, date), demand_forecasts(store_product_id, target_date).

```sql
CREATE INDEX idx_batches_fefo
ON inventory_batches (store_product_id, expiry_date, received_at, id)
WHERE current_quantity > 0 AND status = 'available';
```

### 7.6 Inventory business rules

- Receive stock by creating receipt-linked batches and a positive RECEIVE movement per batch atomically. Derive purchase-order progress from original batch quantities and reject over-receiving.
- The implemented movement types are RECEIVE, ADJUSTMENT_IN, ADJUSTMENT_OUT, SALE and WASTE. The application preserves movement history. RETURN and the associated workflow are deferred.
- Maintain current_quantity as a transactional cached balance. Reconcile it against SUM(quantity_delta).
- FEFO: allocate earliest-expiring eligible batches first, then received_at and id; non-expiring batches last. Exclude expired, quarantined and depleted batches. Define sale cutoff semantics explicitly before implementation.
- For a sale of 50 units, if the earliest batch has 40 and the next has 60, allocate 40 and 10 respectively. Create sale, items, allocations, movements and balance updates in one transaction.
- Coordinate inventory writes on scoped listings with FOR NO KEY UPDATE before locking batches with FOR UPDATE. Lock multiple listings and batches in ascending UUID order and allocate in FEFO order. Reject insufficient sellable stock and roll back the entire sale. [Sales and FEFO](../decisions/022-sales-fefo.md)
- Record physical waste only when disposal is confirmed. Expired inventory is unsellable but is not automatically recorded as discarded.
- Idempotent mutation requests must not repeat stock changes. Reject reuse of a key with a different request body.
- Preserve actual selling prices on sale items and acquisition costs on batches. Do not retroactively change historical costs.

### 7.7 REST API contract

Unversioned health and versioned authentication, catalogue, procurement, inventory, live sales and waste routes are implemented. Further business endpoints are planned under `/api/v1`. The [catalogue API](catalogue-api.md) records the management contracts and shared conventions.

| Module | Endpoints (relative to prefix) |
|---|---|
| Authentication | POST /auth/login, /auth/refresh, /auth/logout, /auth/logout-all; GET /auth/me |
| Organizations | GET /organizations; GET/PATCH /organizations/{org_id} |
| Stores and catalogue | Scoped stores, categories, products and store-product listings under /organizations/{org_id}, with explicit deactivation and listing reactivation. See the [catalogue endpoint matrix](catalogue-api.md#endpoints). |
| Procurement | Scoped supplier and supplier-product management, eligible store lookups, draft, submit and cancel workflows, and per-item receiving progress. [Procurement API](procurement-api.md) |
| Inventory | POST /organizations/{org_id}/stores/{store_id}/purchase-orders/{order_id}/receive. Store-scoped receipt, batch and movement reads. Adjustments, quarantine and release, expiry, summary and reconciliation are implemented. [Inventory API](inventory-api.md) |
| Sales | Store-scoped GET/POST /sales and GET /sales/{id}. [Sales API](sales-api.md) |
| Waste | Store-scoped GET/POST /waste-records and GET /waste-records/{id}. [Waste API](waste-api.md) |
| Analytics | Store GET /analytics/overview, /daily-sales, /waste-trends, /waste-by-product and /waste-by-reason. Organization GET /analytics/overview. Existing inventory APIs provide expiry and listing valuation detail. [Analytics API](analytics-api.md) |
| Health (unversioned) | GET /health/live; GET /health/ready (checks database connectivity only) |

Milestone 4.1 defers public organization creation, public registration and
additional organization onboarding. The fresh-install operator CLI remains the
path for creating the initial organization and administrator. Membership
administration is deferred. Before production deployment,
verify migration compatibility separately from the current readiness endpoint.

No generic stock quantity update endpoint. Use 409 for stock conflicts, 422 for invalid inputs, and appropriate 401/403 or scoped 404 responses for access failures.

### 7.8 Operational analytics

Store and organization reports use event-period sales and confirmed waste. The store overview has a separate current inventory snapshot. Inventory value uses remaining quantity × historical batch unit cost. Waste cost uses recorded waste quantity × historical acquisition cost. Revenue uses actual item prices, and COGS uses allocated batch costs. Gross profit requires complete compatible acquisition costs. The per-product waste outflow share uses recorded sales and waste quantities. Receipt-cohort rates remain deferred. Reports retain canonical units and separate currency groups. [Metric definitions](analytics-metrics.md)

## 8. Application pages

  ---------------------------------------------------------------------------------------------------------------------
  Page                                Functionality
  ----------------------------------- ---------------------------------------------------------------------------------
  Overview                            Inventory value, sales, waste rate, financial losses and urgent recommendations

  Inventory                           Products, batches, stock movements, expiry dates and suppliers

  Demand forecasting                  Historical sales, forecasts, intervals and accuracy

  Waste risk                          High-risk batches, remaining shelf life and explanations

  Recommendation center               Markdown and replenishment suggestions; approve or reject

  Model monitoring                    Model versions, accuracy, drift and training history
  ---------------------------------------------------------------------------------------------------------------------

## 9. Evaluation strategy

Compare policies using identical simulated demand scenarios, initial inventory and random seeds.

  -------------------------------------------------------------------------------------------------------
  Policy                              Description
  ----------------------------------- -------------------------------------------------------------------
  Baseline A                          Fixed ordering policy

  Baseline B                          Forecast-based ordering

  Proposed                            Forecasting, waste prediction and inventory/discount optimization
  -------------------------------------------------------------------------------------------------------

  Metric                        Desired outcome
  ----------------------------- -------------------------------
  Food waste rate               Decrease
  Financial losses from waste   Decrease
  Stockout rate                 Decrease or remain acceptable
  Holding cost                  Decrease
  Gross profit                  Increase
  Product availability          Increase or remain acceptable
  Forecast error                Decrease

Illustrative results only (not measured): waste rate 18% → 11%; stockout rate 12% → 8%; forecast WAPE 24% → 15% when comparing forecasting models separately.

Perform sensitivity analysis for demand uncertainty, supplier lead times, shelf life and price elasticity. Repeat simulations across seeds and report uncertainty intervals. Evaluate forecasting accuracy separately from policy performance.

## 10. Software engineering practices

  -------------------------------------------------------------------------------------------
  Practice                            Implementation
  ----------------------------------- -------------------------------------------------------
  Clean architecture                  Separate domain, service and infrastructure logic

  API documentation                   OpenAPI / Swagger

  Unit tests                          Pytest

  Integration tests                   API and database interactions

  End-to-end tests                    Playwright

  Code quality                        Ruff, ESLint and type checking

  Database migrations                 Alembic

  Authentication                      Session authentication and scoped role-based access control

  CI/CD                               GitHub Actions

  Monitoring                          Structured logs; optional Prometheus and Grafana

  ML monitoring                       Forecast error, drift and degradation

  Security                            Input validation, authorization and secret management
  -------------------------------------------------------------------------------------------

Maintain Architecture Decision Records (ADRs) explaining PostgreSQL vs MongoDB, FastAPI vs Django, LightGBM vs LSTM, and modular monolith vs microservices.

## 11. Repository structure

```text
backend/
  app/{api,core,db,models,schemas,repositories,services}/
  migrations/versions/
  scripts/
  tests/{unit,integration}/
  Dockerfile, alembic.ini, pyproject.toml, uv.lock
docs/
  architecture/
  decisions/
AGENTS.md, README.md, .env.example, docker-compose.yml
```

The frontend, ML experiments, simulator and deployment automation are planned.
Use the [README](../../README.md) for development setup.

## 12. Development roadmap

The backend milestone list below governs the MVP-first sequence. The schedule
is an earlier planning estimate. Authorized M5 ingestion, EDA, and advanced
forecasting remain post-MVP work.

| Weeks | Work |
|---|---|
| 1–4 | Backend foundation, schema, authentication, procurement, inventory, sales, waste and tests |
| 4–6 | Dataset selection, EDA and demand forecasting |
| 5–7 | Inventory simulator |
| 7–8 | Waste prediction |
| 9–10 | Inventory optimization |
| 10–11 | Discount engine if time permits |
| 11–13 | Frontend |
| 13–14 | MLOps and testing |
| 14–15 | Impact evaluation |
| 15–16 | Deployment and documentation |

### Backend milestones (implement sequentially)

See [project status](../PROJECT_STATUS.md) for the current verification baseline and handover.

| Milestone | Status and deliverables |
|---|---|
| 1. Initialization | Complete. Python and uv, FastAPI, Compose, persistence tooling and health endpoints. |
| 1.1. Initial follow-up | Complete. Included in the verified environment baseline. |
| 1.2. Infrastructure hardening | Complete. Dedicated test database and role, connection safeguards and separate timeouts. |
| 2. Database foundation | Complete. Eight tables, tenant consistency and guarded migration round trip. |
| 2.1. Architecture documentation | Complete. Architecture, schema, environment and ADR alignment. |
| 3. Authentication and authorization | Implemented. Database-backed sessions, refresh rotation, scoped grants, administrator bootstrap and PostgreSQL concurrency tests. |
| 3.1. Database diagnostic security correction | Complete. Sanitized database diagnostics and synthetic-credential regression tests. |
| 4.1. Organization and Product Catalogue Management | Implemented. Scoped organization retrieval and permitted updates, stores, categories, products and store listings. Organization creation and additional onboarding are deferred. |
| 4.2. Procurement | Implemented. Supplier management, scoped purchasing terms, internal orders and term snapshots. |
| 5.1. Inventory foundation and receiving | Implemented. Purchase-order receiving, batch balances, opening ledger movements, receipt idempotency and scoped reads. |
| 5.2. Inventory operations | Implemented in code and revision 0005. Opening stock, adjustments, quarantine and release, history, expiry, summary and valuation, reconciliation and reusable FEFO selection. |
| 6.1. Sales and transactional FEFO | Atomic multi-item sales, currency-aware financial snapshots, history and listing-level concurrency guarantees in revision 0006. |
| 6.2. Waste recording | Confirmed disposal, exact batch deductions, historical cost and scoped history in revision 0007. |
| 7.1. Operational Analytics | Store and organization reports over live sales, waste and current inventory. [Metric definitions](analytics-metrics.md) |
| 7.2.1. Dataset Foundation and Source Provenance | Independent environment and validated, versioned local publication for canonical daily sales. [Dataset foundation](dataset-foundation.md) |
| MVP-ML-01 and MVP-ML-02. Synthetic Sales and Publication | Complete. Original reproducible simulated daily sales and immutable publication. |
| MVP-ML-03 through MVP-ML-05. Contracts, Baselines and Evaluation | Complete. Three baselines evaluated by expanding-window backtesting of simulated sales. [Evaluation report](../../ml/reports/mvp_forecast_evaluation.md) |
| MVP-ML-06. Forecasting Interface | Complete. Public inference-only service, replaceable model and standalone demo. |
| MVP-BE-01. Operational Forecasting | Implemented. On-demand scoped listing forecasts over recorded sales. [API contract](forecasts-api.md) |
| MVP-BE-02. Forecast-based Waste Projection | Implemented. Deterministic batch-level FEFO projection with daily results and acquisition-cost exposure. [API contract](waste-projection-api.md) |
| MVP-BE-03. Replenishment Recommendations | Completed and approved. One listing decision using forecast demand, scheduled outstanding receipts, and ordering constraints. [API contract](replenishment-api.md) · [Policy and metrics](replenishment-policy.md) |
| MVP-BE-04. Discount Recommendations | Implemented. One listing-wide advisory markdown using seven-day expiry risk, a historical price floor, and bounded financial comparisons. [API contract](discount-recommendation-api.md) |
| BQ-01. Backend quality audit | Completed. Verified the backend baseline and recorded findings in the [quality backlog](backend-quality-backlog.md). |
| BQ-02. Database and API performance | Scoped batch lookup for outstanding-order receipt validation. See [guarded measurements](replenishment-policy.md#outstanding-order-query-performance). |
| BQ-02.1. Open-Order Selection Optimization | Scoped listing-item lookup from eligible orders before receipt validation. See [guarded measurements](replenishment-policy.md#bq-021-open-order-selection). |
| BQ-03.1. API Contract and Browser Authentication | Implemented the auth OpenAPI correction and backend cookie refresh routes. React coordination and real-browser verification remain pending. [Auth API](authentication-api.md) |
| BQ-03.2. Public-Edge Security | Next after BQ-03.1 review. Verify trusted HTTPS proxy behavior, rate and concurrency limits, and public-edge request controls. |
| BQ-03.3. Database and Operational Hardening | Planned. Verify role separation, schema compatibility, credential-safe operations and recovery. |
| BQ-04. Backend release checkpoint | Planned. Verify the release image, runtime privileges, migration compatibility and recovery. |

After backend hardening, complete CI/CD and reproducible demo data, then
frontend development, end-to-end testing, and deployment and portfolio
documentation. Advanced ML and optimization follow the delivered MVP.
| 7.2.2. M5 Ingestion and Exploratory Data Analysis | Post-MVP. Authorized local ingestion, source-specific validation, scale measurements and EDA. |
| 7.2.3. Forecasting Dataset Preparation | Post-MVP. Point-in-time feature and target contracts, reproducible derived datasets and temporal splits. |
| 8. Quality and documentation | CI, full integration suite, migration checks, ADRs, API and setup documentation |

### MVP checklist

-   [ ] Complete backend milestones 1–8.
-   [x] Implement product and batch inventory management.
-   [x] Generate reproducible simulated sales, evaluate baselines, and integrate the default forecast.
-   [x] Project unsold batch quantities at expiry with forecast sales and FEFO.
-   [x] Implement forecast-based replenishment recommendations.
-   [x] Implement expiry-aware discount recommendations.
-   [ ] Build functional dashboard.
-   [ ] Evaluate business outcomes against baseline policies.
-   [ ] Deploy and document application.

### Post-MVP extensions

-   [ ] Authorized M5 ingestion, EDA, and advanced forecasting with independent temporal evaluation.
-   [ ] Perishable inventory simulation and advanced replenishment and markdown optimization.
-   [ ] Anomaly detection.
-   [ ] Explainable AI.
-   [ ] Automated retraining and drift monitoring.
-   [ ] Real-world pilot.

## 13. Career and portfolio value

The project demonstrates end-to-end ML engineering, data science, AI decision support, software engineering, backend development, MLOps and full-stack development. Its value depends on implementation quality and measurable results rather than the number of technologies used.

## 14. CV description (use after implementation)

**WasteWise AI --- Intelligent Food Waste Reduction Platform**

*Python, FastAPI, React, TypeScript, PostgreSQL, LightGBM, OR-Tools, MLflow, Docker, AWS*

-   Developed an end-to-end ML-powered inventory management platform integrating demand forecasting, waste prediction and inventory optimization.
-   Implemented and evaluated time-series forecasting models using rolling-window backtesting and automated experiment tracking.
-   Designed a constrained optimization engine to recommend replenishment quantities and product markdowns while minimizing waste and operational costs.
-   Developed a batch-level inventory simulation framework to evaluate ML-driven decision policies against traditional inventory management strategies.
-   Containerized and deployed the application with automated testing, CI/CD pipelines and interactive analytics dashboards.

Only include completed features and technologies actually used. Replace generic bullets with measured achievements when available, clearly identifying simulated outcomes.

### GitHub portfolio deliverables

Include a live demo, architecture diagram, screenshots, API documentation, experimental results, technology selection justifications and reproducible setup instructions.

## 15. Implementation priorities

Start with three technical questions:

1.  Can demand for perishable products be forecast accurately?
2.  Can inventory expiry be simulated under different ordering policies?
3.  Can ML-driven optimization reduce waste without unacceptable effects on availability and profitability?

Build the full-stack application around these validated components. Defer Kubernetes, Kafka, Spark, LLM integration and reinforcement learning unless a demonstrated requirement justifies them. Add Redis, Celery and cloud infrastructure when needed rather than making them prerequisites for initial experiments.

**Key differentiator:** combine predictive machine learning with prescriptive optimization and rigorous experimental evaluation.

## 16. Assumptions and limitations

-   Initial supermarket scope and 16-week schedule are proposed defaults, not confirmed requirements.
-   Public dataset links and availability have not been independently rechecked for this document.
-   Real batch-level expiry, waste and causal price-response data may be unavailable.
-   All example predictions, discounts and performance results are illustrative.
-   Architecture and technology choices should be revisited as actual requirements emerge.


## 17. Codex implementation workflow

### Setup and implementation guidance

Use the [README](../../README.md) for setup, [AGENTS.md](../../AGENTS.md) for
implementation constraints and the [database schema](database-schema.md) for
implemented persistence.

## 18. Backend acceptance tests and architectural decisions

| Test | Expected outcome |
|---|---|
| Receive 100, sell 25, waste 10 | Balance 65; ledger reconciles |
| Sale across multiple batches | FEFO allocation and exact quantity sum |
| Expired/quarantined batch | Excluded from sellable inventory |
| Insufficient inventory | Entire sale rejected |
| Concurrent sales of 8 against stock 10 | At most one succeeds; no overselling |
| Failure during movement creation | Entire transaction rolled back |
| Repeated mutation request | No duplicate stock change |
| Same idempotency key, different payload | Conflict |
| Cross-organization access | Denied for list and detail operations |
| Duplicate SKU within tenant | Rejected |
| Negative stock | Rejected |
| Partial PO receipt | Correct received quantity and status |
| Migration on clean PostgreSQL | Upgrade succeeds; disposable downgrade/re-upgrade tested |

Accepted decisions and reserved identifiers are tracked in the
[ADR index](../decisions/README.md). Inventory acceptance cases above describe
target behavior. Baseline schema checks are covered by PostgreSQL integration tests.

## 19. Revision assumptions and open decisions

### Resolved

The [ADR index](../decisions/README.md) records accepted implementation choices
including the relational tenant model, synchronous SQLAlchemy, versioned migrations
and Docker-based local development.

### Open

- Confirm production hosting, database runtime privileges and operational requirements before deployment.
- The operational schema through revision 0007 includes twenty-three application tables. Operational analytics reads these tables. Future ML data preparation schemas need separate design and validation.
- Define expiry-label semantics, local sale cutoff, storage-capacity units, product unit conversion and stock adjustment policies before optimization or live use.
- Review browser cookie transport, CSRF, account recovery, onboarding and deployment safeguards before exposing authentication publicly.
- FEFO is an allocation policy; actual batch-level sales may require explicit scanned batch identifiers in a real pilot.
- M5 lacks complete expiry and waste observations. Dataset availability and library compatibility have not been independently verified in this revision.
- Backend-first sequencing does not remove the need for early dataset validation before finalizing ML schemas.
