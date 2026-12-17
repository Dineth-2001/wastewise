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
| PostgreSQL 17 | Proposed pinned database major version; relational integrity and ACID transactions |
| SQLAlchemy 2.0 (sync) | Typed mappings and straightforward transaction management |
| Psycopg 3 | PostgreSQL driver |
| Pydantic v2 / Pydantic Settings | Typed API validation and environment configuration |
| uv | Dependency management and reproducible lockfile |
| Ruff / mypy | Formatting, linting and static type checking |
| PyJWT / pwdlib with Argon2id | Access tokens and secure password hashing |
| HTTPX / pytest-cov | API testing and coverage |

Start with FastAPI and PostgreSQL in Docker Compose. Use synchronous route handlers for blocking database access. Introduce Redis, Celery, MLflow and cloud services only when their respective features require them.

## 4. System architecture

Use a modular monolith with separate background workers. This provides separation of responsibilities without the operational overhead of microservices for an individual developer.

``` mermaid
flowchart TD
    UI[React / TypeScript / ECharts] --> API[FastAPI REST API]
    API --> INV[Inventory module]
    API --> INT[Intelligence module]
    INV --> DB[(PostgreSQL)]
    INT --> DB
    INT --> Q[Redis task broker]
    Q --> W[Celery workers]
    W --> ML[Forecasting / Waste / Anomaly detection]
    ML --> OPT[Inventory and pricing optimization]
    OPT --> DB
    ML --> MLF[MLflow]
    MLF --> S3[Artifact storage / S3]
```

### Backend layers

API routes handle HTTP and authorization; Pydantic schemas validate inputs and outputs; services own business rules and transaction boundaries; repositories encapsulate reusable queries; SQLAlchemy models define persistence; core modules handle configuration, security and errors. Repositories must not independently commit transactions.

```mermaid
flowchart TD
    A[FastAPI routes] --> B[Services]
    B --> C[Repositories]
    C --> D[(PostgreSQL)]
    A --> E[Pydantic schemas and authorization]
    B --> F[Inventory / Sales / Waste / Procurement / Analytics]
```

ML lifecycle: ingestion → preprocessing → training → evaluation → registration → inference → monitoring.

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

### 7.2 Core schema (18 tables)

The first eight tables are implemented. The [database schema reference](database-schema.md)
is authoritative for their exact columns, constraints and indexes. Milestone 2 adds
organization keys to store memberships and store listings, with composite references
for tenant integrity. Categories support deactivation. Categories and both membership
tables track updates. Store codes and SKUs are trimmed uppercase identifiers.
Business types, units and membership roles use named checks. The remaining ten
tables below are planned.

Notation: PK = primary key, FK = foreign key, UQ = unique. All `id` and FK columns are UUID unless specified. `created_at` and `updated_at` are TIMESTAMPTZ. Money and quantity fields use the numeric types above.

| Table | Columns | Key rules |
|---|---|---|
| organizations | id PK, name, business_type, currency_code CHAR(3), is_active, created_at, updated_at | One currency per organization initially |
| stores | id PK, organization_id FK, name, code, address (optional), timezone, is_active, created_at, updated_at | UQ(organization_id, code) |
| users | id PK, full_name, email, password_hash, is_active, created_at, updated_at | Unique normalized email |
| organization_memberships | organization_id FK, user_id FK, role, created_at, updated_at | Composite PK(organization_id, user_id) |
| store_memberships | store_id, user_id, organization_id, role, created_at, updated_at | Composite PK(store_id, user_id); composite FKs to the store and the organization membership |
| categories | id PK, organization_id FK, name, description (optional), is_active, created_at, updated_at | UQ(organization_id, name) |
| products | id PK, organization_id FK, category_id FK, sku, barcode (optional), name, description (optional), unit_of_measure, is_perishable, default_shelf_life_days (optional), is_active, created_at, updated_at | UQ(organization_id, sku); category must belong to same tenant |
| store_products | id PK, store_id, product_id, organization_id, selling_price, reorder_point, safety_stock, max_stock (optional), is_active, created_at, updated_at | UQ(store_id, product_id); composite FKs enforce the same tenant; finite nonnegative prices and thresholds |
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

### 7.3 Relationships

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ STORES : owns
    ORGANIZATIONS ||--o{ CATEGORIES : defines
    ORGANIZATIONS ||--o{ PRODUCTS : owns
    ORGANIZATIONS ||--o{ SUPPLIERS : contracts
    ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERSHIPS : grants
    USERS ||--o{ ORGANIZATION_MEMBERSHIPS : joins
    ORGANIZATION_MEMBERSHIPS ||--o{ STORE_MEMBERSHIPS : permits
    STORES ||--o{ STORE_MEMBERSHIPS : grants
    CATEGORIES ||--o{ PRODUCTS : groups
    STORES ||--o{ STORE_PRODUCTS : stocks
    PRODUCTS ||--o{ STORE_PRODUCTS : listed_as
    SUPPLIERS ||--o{ SUPPLIER_PRODUCTS : supplies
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
| auth_sessions | user_id, refresh_token_hash, expires_at, revoked_at, token_family; rotation and logout |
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

Prefix business endpoints with `/api/v1`. Use resource-level authorization, pagination, filters, stable sorting, consistent errors and OpenAPI documentation.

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

  Authentication                      JWT and role-based access control

  CI/CD                               GitHub Actions

  Monitoring                          Structured logs; optional Prometheus and Grafana

  ML monitoring                       Forecast error, drift and degradation

  Security                            Input validation, authorization and secret management
  -------------------------------------------------------------------------------------------

Maintain Architecture Decision Records (ADRs) explaining PostgreSQL vs MongoDB, FastAPI vs Django, LightGBM vs LSTM, and modular monolith vs microservices.

## 11. Repository structure

``` text
wastewise-ai/
├── frontend/
│   ├── src/
│   └── tests/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── db/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   └── workers/
│   ├── migrations/
│   ├── tests/
│   │   ├── unit/
│   │   └── integration/
│   ├── scripts/
│   ├── alembic.ini
│   ├── pyproject.toml
│   ├── uv.lock
│   └── Dockerfile
├── ml/
│   ├── preprocessing/
│   ├── feature_engineering/
│   ├── forecasting/
│   ├── waste_prediction/
│   ├── anomaly_detection/
│   ├── optimization/
│   ├── training/
│   └── evaluation/
├── simulation/
│   ├── inventory_simulator/
│   ├── baseline_policies/
│   └── experiments/
├── notebooks/
├── data/
├── infrastructure/
├── docs/
│   ├── architecture/
│   └── decisions/
├── .github/workflows/
├── .env.example
├── .gitignore
├── AGENTS.md
├── docker-compose.yml
└── README.md
```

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

| Milestone | Deliverables and acceptance criteria |
|---|---|
| 1. Initialization | uv, FastAPI, Docker Compose, PostgreSQL, SQLAlchemy, Alembic, configuration, health endpoints, initial tests |
| 2. Database foundation | First eight core tables; tenant consistency; clean migration upgrade/downgrade/re-upgrade on disposable DB |
| 3. Authentication | Argon2id, JWT, refresh sessions, RBAC, tenant isolation tests |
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

### Initial setup

Create a Git repository and place this plan at `docs/WasteWise_AI_Project_Plan.md`. Create `AGENTS.md` at the root. Section 7 is the proposed schema specification; if extracting it into `docs/architecture/database-schema.md`, keep one authoritative version and avoid divergence.

```bash
mkdir wastewise-ai
cd wastewise-ai
git init
mkdir backend
cd backend
uv init --python 3.12
uv add fastapi "uvicorn[standard]" sqlalchemy "psycopg[binary]" alembic pydantic-settings
uv add --dev pytest pytest-cov httpx ruff mypy
# At authentication milestone:
uv add pyjwt "pwdlib[argon2]" email-validator
```

Alternatively let Codex perform initialization; do not duplicate setup. Use a local PostgreSQL Docker container initially, with secrets in ignored environment files. Swagger UI should be available at `http://localhost:8000/docs` once the API is running.

### Suggested AGENTS.md content

```markdown
# WasteWise AI agent instructions

Read docs/WasteWise_AI_Project_Plan.md before implementing changes.
Use Python 3.12, FastAPI, synchronous SQLAlchemy 2.0, PostgreSQL,
Psycopg 3, Alembic, Pydantic, uv, Docker, Pytest, Ruff and mypy.
Follow the layered modular monolith. Services own transactions;
repositories must not commit independently. Use typed models and schemas.
Use UUIDs, Decimal, timezone-aware timestamps and database constraints.
Use Alembic for all schema changes; never use create_all for application migrations.
Never rewrite applied migrations or perform destructive migrations without approval.
Enforce tenant/store authorization and preserve historical records.
Every stock mutation must create an immutable ledger entry atomically.
Use FEFO, reject expired/quarantined batches, prevent negative stock,
lock rows consistently, support idempotency and roll back on failure.
Never hardcode credentials or expose password hashes or tokens.
Use Argon2id and securely managed refresh sessions.
Test business logic and PostgreSQL integration, including concurrency,
rollback, idempotency and tenant isolation. Do not substitute SQLite.
Before coding, inspect the repository, propose changes and identify risks.
After coding, run checks and report actual results, changed files,
assumptions, unresolved issues and a suggested commit message.
Implement only the requested milestone. Do not add unrelated infrastructure,
frontend or ML features without approval. Do not claim unexecuted tests passed.
```

### Milestone prompts

Give Codex one prompt at a time. Review the diff, run tests and commit each accepted milestone before moving on.

**Prompt 1 — Initialization**

> Read AGENTS.md and the project plan. Implement milestone 1 only. Configure Python 3.12 with uv, FastAPI, synchronous SQLAlchemy, Psycopg 3, PostgreSQL Docker Compose, Alembic and Pydantic Settings. Add .env.example, .gitignore, health/live and health/ready endpoints, dependency-injected sessions, Ruff, mypy, Pytest and reproducible README instructions. Test health endpoints. Present the plan before coding and report actual checks afterwards. Do not implement domain models, auth or ML yet.

**Prompt 2 — Database foundation**

> Implement the first eight core tables in section 7 using typed SQLAlchemy models and Alembic. Enforce tenant consistency, constraints, indexes and restrictive deletion. Test against PostgreSQL and verify clean upgrade, downgrade and re-upgrade on a disposable database. Explain deviations before implementing them.

**Prompt 3 — Authentication**

> Implement Argon2id, short-lived JWT access tokens, persisted hashed refresh sessions with rotation and revocation, login/refresh/logout/me, and organization/store RBAC. Define permission and onboarding rules. Test invalid credentials, expired tokens, inactive users, refresh reuse and cross-tenant access.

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

Document ADRs with context, alternatives, decision, rationale and consequences:

- ADR-001 FastAPI vs Django
- ADR-002 PostgreSQL vs MongoDB
- ADR-003 Modular monolith vs microservices
- ADR-004 Batch-level inventory
- ADR-005 Ledger and cached balance consistency
- ADR-006 FEFO allocation
- ADR-007 Pessimistic locking
- ADR-008 Multi-organization isolation
- ADR-009 Operational vs ML data separation
- ADR-010 Synchronous database access
- Future ADR: LightGBM vs neural forecasting, based on experimental results.

## 19. Revision assumptions and open decisions

- Multi-organization support, UUIDs, decimal quantities, synchronous SQLAlchemy, local Docker and JWT authentication are proposed defaults, not confirmed business requirements.
- The first eight core tables have an implemented schema. The remaining core and supporting tables still need migration design and validation.
- Define expiry-label semantics, local sale cutoff, storage-capacity units, product unit conversion and stock adjustment policies before optimization or live use.
- Decide refresh-session transport, CSRF protections where applicable, onboarding and permission matrix before exposing authentication publicly.
- FEFO is an allocation policy; actual batch-level sales may require explicit scanned batch identifiers in a real pilot.
- M5 lacks complete expiry and waste observations. Dataset availability and library compatibility have not been independently verified in this revision.
- Backend-first sequencing does not remove the need for early dataset validation before finalizing ML schemas.
