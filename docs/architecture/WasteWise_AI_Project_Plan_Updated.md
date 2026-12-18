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
| Authentication libraries | Pending Milestone 3 Phase A review. Argon2id is the password-hashing requirement. |
| HTTPX / pytest-cov | API testing and coverage |

Start with FastAPI and PostgreSQL in Docker Compose. Use synchronous route handlers for blocking database access. Introduce Redis, Celery, MLflow and cloud services only when their respective features require them.

## 4. System architecture

The implemented backend is a layered modular monolith with health endpoints and
eight foundation tables. The [system architecture](system-architecture.md) covers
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

Use a normalized PostgreSQL operational database with batch-level inventory, multiple organizations and stores, and an auditable stock movement ledger. Start with the 18 core tables below, adding supporting tables when their features are implemented.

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

The ten tables below are planned. IDs and foreign keys are UUID unless
specified. Timestamps, money and quantities follow ?7.1.

| Table | Planned columns | Key rules |
|---|---|---|
| suppliers | id PK, organization_id FK, name, email (optional), phone (optional), address (optional), is_active, created_at | Tenant scoped |
| supplier_products | id PK, supplier_id FK, product_id FK, unit_cost, lead_time_days INTEGER, minimum_order_quantity, order_multiple, updated_at | UQ(supplier_id, product_id); same tenant; positive order multiple |
| purchase_orders | id PK, store_id FK, supplier_id FK, created_by FK users, order_number, status, ordered_at (optional), expected_delivery_date (optional), created_at | UQ(store_id, order_number); supplier must belong to tenant |
| purchase_order_items | id PK, purchase_order_id FK, store_product_id FK, ordered_quantity, unit_cost | Positive quantity; matching store and supplier catalog |
| inventory_batches | id PK, store_product_id FK, purchase_order_item_id (optional FK), batch_number, initial_quantity, current_quantity, unit_cost, manufactured_date (optional), expiry_date (optional for nonperishables), received_at, status, created_at, updated_at | Positive initial quantity; nonnegative balance; required expiry for perishables; matching PO item |
| inventory_movements | id PK, batch_id FK, movement_type, quantity_delta, sale_allocation_id (optional FK), waste_record_id (optional FK), performed_by (optional FK users), notes (optional), occurred_at, created_at | Nonzero signed delta; immutable; matching source and batch |
| sales | id PK, store_id FK, recorded_by (optional FK users), transaction_number, sold_at, created_at | UQ(store_id, transaction_number) |
| sale_items | id PK, sale_id FK, store_product_id FK, quantity, unit_list_price, unit_selling_price | Positive quantity; nonnegative prices; matching store |
| sale_allocations | id PK, sale_item_id FK, batch_id FK, quantity | Positive quantity; matching store/product; sum equals sale item quantity |
| waste_records | id PK, batch_id FK, quantity, reason, notes (optional), recorded_by (optional FK users), wasted_at, created_at | Positive quantity; immutable historical record |

Text lengths should be explicitly defined in ORM models (e.g. names 150–200, SKU 50, email 255, codes 30–100; free-form notes TEXT). Statuses and roles must be constrained. Purchase order statuses: draft, ordered, partially_received, received, cancelled. Batch statuses: available, quarantined, closed. Waste reasons: expired, damaged, spoiled, quality_issue, other. Organization roles are `organization_admin`, `member` and `analyst`. Store roles are `store_manager`, `inventory_staff` and `analyst`. Define a permission matrix before implementing authorization.

### 7.3 Planned relationships

The [implemented ER diagram](database-schema.md#relationships) covers revision
`0001`. The conceptual diagram below shows future transaction and procurement
relationships, including their links to foundation tables.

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
| Authentication sessions (proposed) | Table name, fields, lifecycle and transport pending Milestone 3 Phase A design approval. No session table exists in revision `0001`. |
| idempotency_keys | tenant/store scope, operation, key, request_hash, result reference; unique scoped key |
| data_sources | id, name, source_type, version; distinguish real, public and synthetic observations |
| daily_sales_history | store_product_id, date, quantity_sold, price (optional), promotion (optional), data_source_id; unique source/product/date grain |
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

These supporting tables are logical designs. Add the authentication and idempotency tables when implementing those features. Finalize ML schemas after dataset exploration. Keep simulation runs isolated from operational stock, with run identifiers, policy, seed and provenance. Do not invent transaction-level records when importing M5 daily sales. Missing stockout or promotion information must remain unknown rather than being treated as zero or false.

### 7.5 Constraints and indexes

Enforce positive transaction quantities, nonnegative balances and costs, valid date ordering, and movement sign/type consistency. Require matching source records for sale and waste movements. Enforce at most one movement per sale allocation or waste record. Add the sale/waste foreign keys to movements in the migration that creates those tables, rather than referencing nonexistent tables in earlier migrations.

Index foreign keys and frequent query patterns: sales(store_id, sold_at), inventory_movements(batch_id, occurred_at), waste_records(batch_id, wasted_at), purchase_orders(store_id, status), sale_items(store_product_id, sale_id), sale_allocations(batch_id), daily_sales_history(store_product_id, date), demand_forecasts(store_product_id, target_date).

```sql
CREATE INDEX idx_batches_fefo
ON inventory_batches (store_product_id, expiry_date, received_at, id)
WHERE current_quantity > 0 AND status = 'available';
```

### 7.6 Inventory business rules

- Receive stock by creating a batch and a positive RECEIVE movement atomically. Record partial purchase-order receipts and reject unauthorized over-receipt.
- Every stock change creates an immutable movement: RECEIVE, SALE, WASTE, RETURN, ADJUSTMENT_IN or ADJUSTMENT_OUT. Corrections use compensating movements rather than rewriting history. Full returns workflows can be deferred.
- Maintain current_quantity as a transactional cached balance. Reconcile it against SUM(quantity_delta).
- FEFO: allocate earliest-expiring eligible batches first, then received_at and id; non-expiring batches last. Exclude expired, quarantined and depleted batches. Define sale cutoff semantics explicitly before implementation.
- For a sale of 50 units, if the earliest batch has 40 and the next has 60, allocate 40 and 10 respectively. Create sale, items, allocations, movements and balance updates in one transaction.
- Lock affected rows with SELECT FOR UPDATE (SQLAlchemy with_for_update), using consistent product and batch lock ordering. Reject insufficient stock and roll back the entire sale. Test concurrent receipts, sales, waste and adjustments.
- Record physical waste only when disposal is confirmed. Expired inventory is unsellable but is not automatically recorded as discarded.
- Idempotent mutation requests must not repeat stock changes. Reject reuse of a key with a different request body.
- Preserve actual selling prices on sale items and acquisition costs on batches. Do not retroactively change historical costs.

### 7.7 REST API contract

Only the unversioned health routes are implemented below. Business endpoints are planned under `/api/v1`; authentication endpoint proposals are subject to Milestone 3 design approval. Use resource-level authorization, pagination, filters, stable sorting, consistent errors and OpenAPI documentation.

| Module | Endpoints (relative to prefix) |
|---|---|
| Authentication | POST /auth/login, /auth/refresh, /auth/logout; GET /auth/me |
| Organizations | GET/POST /organizations; GET/POST /stores; controlled onboarding and membership management |
| Products | GET/POST /categories, /products; GET/PATCH /products/{id}; GET/POST /stores/{id}/products; PATCH /store-products/{id} |
| Procurement | GET/POST /suppliers; POST /supplier-products; GET/POST /purchase-orders; GET /purchase-orders/{id}; POST /purchase-orders/{id}/submit, /receive, /cancel |
| Inventory | POST /inventory/receipts, /inventory/adjustments; GET /inventory/batches, /inventory/batches/{id}, /inventory/summary, /inventory/expiring, /inventory/movements |
| Sales | GET/POST /sales; GET /sales/{id} |
| Waste | GET/POST /waste-records |
| Analytics | GET /analytics/overview, /daily-sales, /waste-trends, /waste-by-product, /expiry-summary, /inventory-value |
| Health (unversioned) | GET /health/live; GET /health/ready (checks database connectivity) |

No generic stock quantity update endpoint. Use 409 for stock conflicts, 422 for invalid inputs, and appropriate 401/403 or scoped 404 responses for access failures.

### 7.8 Operational analytics

Inventory value = remaining quantity × batch unit cost; waste cost = wasted quantity × batch unit cost; revenue = sold quantity × actual price; COGS = allocated quantity × batch cost; gross profit = revenue − COGS. Report waste separately and define the waste-rate denominator and reporting period, including opening stock, receipts and adjustments. Do not aggregate incompatible quantity units without conversion.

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

  Authentication                      Planned authentication and role-based access control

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

Estimated 16 weeks part-time, subject to implementation and data availability. Backend-first sequencing is now the priority.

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

| Milestone | Status and deliverables |
|---|---|
| 1. Initialization | Complete. Python and uv, FastAPI, Compose, persistence tooling and health endpoints. |
| 1.1. Initial follow-up | Complete. Included in the verified environment baseline. |
| 1.2. Infrastructure hardening | Complete. Dedicated test database and role, connection safeguards and separate timeouts. |
| 2. Database foundation | Complete. Eight tables, tenant consistency and guarded migration round trip. |
| 2.1. Architecture documentation | Complete. Architecture, schema, environment and ADR alignment. |
| 3. Authentication and authorization | Next feature milestone. Phase A approval precedes implementation. Design password authentication, session lifecycle, scope permissions and tenant access tests. |
| 4. Product and procurement | Product APIs, supplier catalog, purchase order state transitions and tests |
| 5. Inventory | Batches, ledger, receiving, adjustments, expiry queries, idempotency and reconciliation |
| 6. Sales and waste | FEFO, atomic multi-item sales, waste recording, concurrent update and rollback tests |
| 7. Analytics and data preparation | Operational metrics, source-labelled historical sales ingestion and demo data |
| 8. Quality and documentation | CI, full integration suite, migration checks, ADRs, API and setup documentation |

### MVP checklist

-   [ ] Complete backend milestones 1–8.
-   [ ] Select dataset and perform EDA.
-   [ ] Implement product and batch inventory management.
-   [ ] Implement and compare forecasting models.
-   [ ] Build perishable inventory simulator.
-   [ ] Calculate expected waste.
-   [ ] Implement inventory optimization.
-   [ ] Build functional dashboard.
-   [ ] Evaluate business outcomes against baseline policies.
-   [ ] Deploy and document application.

### Post-MVP extensions

-   [ ] Intelligent discount recommendations.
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

### Milestone prompts

Give Codex one prompt at a time. Review the diff, run tests and commit each accepted milestone before moving on.

**Prompt 1 — Initialization**

> Read AGENTS.md and the project plan. Implement milestone 1 only. Configure Python 3.12 with uv, FastAPI, synchronous SQLAlchemy, Psycopg 3, PostgreSQL Docker Compose, Alembic and Pydantic Settings. Add .env.example, .gitignore, health/live and health/ready endpoints, dependency-injected sessions, Ruff, mypy, Pytest and reproducible README instructions. Test health endpoints. Present the plan before coding and report actual checks afterwards. Do not implement domain models, auth or ML yet.

**Prompt 2 — Database foundation**

> Implement the first eight core tables in section 7 using typed SQLAlchemy models and Alembic. Enforce tenant consistency, constraints, indexes and restrictive deletion. Test against PostgreSQL and verify clean upgrade, downgrade and re-upgrade on a disposable database. Explain deviations before implementing them.

**Prompt 3 — Authentication**

> Begin with design review. Confirm authentication and session architecture, token and transport choices, onboarding and the permission matrix. Request Phase A approval before implementing the approved design and its tests.

**Prompt 4 — Products and procurement**

> Implement product/category/store-product APIs and supplier/catalog/purchase-order models and APIs. Validate tenant consistency and order state transitions. Coordinate receiving with the next inventory milestone; do not create stock without a ledger. Test constraints and permissions.

**Prompt 5 — Inventory**

> Implement batches and movement ledger, receiving (including partial PO receipts), adjustments, stock summaries, expiry queries and reusable FEFO selection. Add idempotency, locking and reconciliation. Defer sale/waste foreign keys until their tables exist. Test expiry boundaries, rollback, concurrency and authorization.

**Prompt 6 — Sales and waste**

> Implement sales, items, allocations and waste records, and add corresponding movement foreign keys. Allocate across batches atomically, lock deterministically, reject insufficient stock, preserve prices and costs, and enforce idempotency. Test multi-batch sales, concurrent sales, expired inventory, waste, duplicate requests and rollback.

**Prompt 7 — Analytics and data preparation**

> Implement operational analytics and source-labelled historical sales ingestion. Keep public daily observations and simulated inventory separate from actual operational records. Document metric definitions, missing data and reproducible demo seed data.

**Prompt 8 — Quality and documentation**

> Complete PostgreSQL integration tests, migration checks, Ruff/mypy, GitHub Actions, API documentation and ADRs. Report actual test results and unresolved issues. Do not deploy or implement ML without approval.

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

- Approve credential and session design, the authentication schema, token strategy, onboarding and role permissions in Milestone 3 Phase A.
- Confirm production hosting, database runtime privileges and operational requirements before deployment.
- The first eight core tables have an implemented schema. The remaining core and supporting tables still need migration design and validation.
- Define expiry-label semantics, local sale cutoff, storage-capacity units, product unit conversion and stock adjustment policies before optimization or live use.
- Decide refresh-session transport, CSRF protections where applicable, onboarding and permission matrix before exposing authentication publicly.
- FEFO is an allocation policy; actual batch-level sales may require explicit scanned batch identifiers in a real pilot.
- M5 lacks complete expiry and waste observations. Dataset availability and library compatibility have not been independently verified in this revision.
- Backend-first sequencing does not remove the need for early dataset validation before finalizing ML schemas.
