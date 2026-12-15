# WasteWise AI --- Intelligent Food Waste Reduction Platform

## 1. Project overview

### Objective

Help supermarkets, restaurants and bakeries reduce food waste and operational costs through demand forecasting, batch-level inventory management and mathematical optimization.

### Initial scope

Focus on supermarkets and grocery stores selling perishable products. Extend to bakeries and restaurants later. Build a decision-support platform rather than an inventory system with an isolated ML model.

### Career relevance

-   Machine Learning: forecasting, classification, regression and anomaly detection.
-   AI: intelligent recommendations and explainable predictions.
-   Data Science: exploratory analysis, feature engineering and experimental evaluation.
-   Software Engineering: full-stack development, database design, testing and deployment.
-   MLOps: experiment tracking, model versioning and monitoring.
-   Operations Research: constrained inventory and pricing optimization.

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

Track inventory at batch level because batches of the same product can have different expiry dates.

``` mermaid
erDiagram
    PRODUCTS ||--o{ INVENTORY_BATCHES : has
    STORES ||--o{ INVENTORY_BATCHES : stocks
    INVENTORY_BATCHES ||--o{ SALES : allocated_to
    INVENTORY_BATCHES ||--o{ WASTE_RECORDS : generates
    INVENTORY_BATCHES ||--o{ RECOMMENDATIONS : receives
    PRODUCTS {
        int product_id PK
        string name
        string category
        decimal unit_cost
        decimal selling_price
    }
    STORES {
        int store_id PK
        string name
        string location
        int storage_capacity
    }
    INVENTORY_BATCHES {
        int batch_id PK
        int product_id FK
        int store_id FK
        int quantity
        date expiry_date
    }
    SALES {
        int sale_id PK
        int batch_id FK
        int quantity
        decimal selling_price
        datetime sale_timestamp
    }
    WASTE_RECORDS {
        int waste_id PK
        int batch_id FK
        int quantity
        string reason
    }
    RECOMMENDATIONS {
        int recommendation_id PK
        int batch_id FK
        string action
        string status
    }
```

Additional tables: suppliers, purchase orders, inventory movements, demand forecasts, model versions, users, promotions and recommendation outcomes. The diagram is simplified; real transactions spanning multiple batches may require separate sales and allocation tables.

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
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   └── workers/
│   ├── migrations/
│   └── tests/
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
├── docker-compose.yml
└── README.md
```

## 12. Development roadmap

Estimated 16 weeks for an individual part-time developer; adjust based on available time and data.

  Weeks    Work
  -------- -------------------------------------
  1--2     Research, dataset selection and EDA
  2--4     Backend and database
  4--6     Demand forecasting
  5--7     Inventory simulator
  7--8     Waste prediction
  9--10    Inventory optimization
  10--11   Discount engine
  11--13   Frontend
  13--14   MLOps and testing
  14--15   Impact evaluation
  15--16   Deployment and documentation

### MVP checklist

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
