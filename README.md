# WasteWise AI

WasteWise AI is a supermarket food waste reduction platform planned around batch
inventory, demand forecasting and inventory optimization.

## Current status

The inventory backend supports purchase-order receiving, opening stock, batch adjustments,
quarantine and release, operational reports and an append-only ledger. Sales record
transactional FEFO allocations and historical financial snapshots. Waste recording deducts observed disposal from exact batches.
Store and organization analytics report recorded sales and waste with a separate current store inventory snapshot. On-demand listing forecasts use recorded sales and a seven-day Seasonal Naive baseline. Revision `0007` defines twenty-three application tables.
Store listing waste projections use those forecasts and current batch balances
to estimate expiry outcomes under deterministic FEFO.
The replenishment recommendation compares current supplier terms and
expected arrivals using a bounded, read-only FEFO scenario.
The discount recommendation assesses projected expiry over seven local dates
and evaluates a listing-wide markdown through the end of today.
[Current project status](docs/PROJECT_STATUS.md)

## Documentation

| Document | Maintains |
| --- | --- |
| [Project status](docs/PROJECT_STATUS.md) | Current baseline, next milestone and handover |
| [Updated project plan](docs/architecture/WasteWise_AI_Project_Plan_Updated.md) | Milestones, product scope and research roadmap |
| [System architecture](docs/architecture/system-architecture.md) | Implemented system, target boundaries and deployment proposals |
| [Backend architecture](docs/architecture/backend-architecture.md) | Layer dependencies, session lifecycle and transaction ownership |
| [Database schema](docs/architecture/database-schema.md) | Authoritative implemented tables, constraints and indexes |
| [Authentication](docs/architecture/authentication.md) | API contract, permission matrix, bootstrap and production requirements |
| [Authentication API](docs/architecture/authentication-api.md) | JSON and browser routes, errors, cookies and request guards |
| [Catalogue API](docs/architecture/catalogue-api.md) | Management endpoints, validation, pagination, lifecycle and scoped transactions |
| [Procurement API](docs/architecture/procurement-api.md) | Supplier, purchasing term, and store purchase-order contracts |
| [Inventory API](docs/architecture/inventory-api.md) | Receiving, idempotency, batch and movement history |
| [Sales API](docs/architecture/sales-api.md) | Transactional sales, FEFO and historical financials |
| [Waste API](docs/architecture/waste-api.md) | Observed disposal, WASTE ledger links and historical acquisition cost |
| [Operational analytics](docs/architecture/analytics-api.md) | Read-only reports, permissions, date ranges, and [metric definitions](docs/architecture/analytics-metrics.md) |
| [Store sales forecasts](docs/architecture/forecasts-api.md) | On-demand predictions, history eligibility and API responses |
| [Store waste projections](docs/architecture/waste-projection-api.md) | Listing projections, current-day adjustment and acquisition-cost exposure |
| [Store replenishment recommendations](docs/architecture/replenishment-api.md) | Advisory order-now decisions and supplier constraints |
| [Store discount recommendations](docs/architecture/discount-recommendation-api.md) | Advisory markdowns, expiry risk, and financial comparisons |
| [Dataset foundation](docs/architecture/dataset-foundation.md) | Local Parquet contracts, provenance, validation and publication |
| [Development environment](docs/architecture/development-environment.md) | Host/container boundaries and database safeguards |
| [ADR index](docs/decisions/README.md) | Accepted architectural decisions and reserved IDs |

## Dataset foundation

The independent [ML project](ml/README.md) validates and publishes local
daily sales observations with source-labelled manifests. The reproducible
fixture workflow uses original data and a separate uv lock and environment.
[Local data layout](data/README.md)

Backend uv installs the sibling `ml/` package for in-process inference. Keep
both directories in the checkout. The backend runs on operational PostgreSQL
sales and requires no synthetic dataset or optional ML dependencies. The
[synthetic evaluation report](ml/reports/mvp_forecast_evaluation.md) documents
performance on simulated sales with weekly seasonality.

## Stack and structure

| Technology | Reason |
| --- | --- |
| Python 3.12 and uv | Shared backend/ML ecosystem and reproducible dependency locking |
| FastAPI and Pydantic v2 | Typed HTTP APIs and validated schemas |
| Pydantic Settings | Explicit environment configuration |
| PostgreSQL 17 | Relational integrity, transactions and concurrency controls |
| SQLAlchemy 2.0, synchronous Psycopg 3 | Typed persistence and straightforward transactions |
| Alembic | Reviewed, versioned schema changes |
| PyJWT and pwdlib with Argon2 | Signed access tokens and adaptive password hashing |
| Docker Compose in Ubuntu WSL | Reproducible local PostgreSQL with persistent storage |
| Pytest, Ruff, mypy | Behavior verification, formatting, linting and strict typing |

```text
backend/
  app/
    main.py                # Application factory and lifespan
    api/                   # HTTP routes and session dependency
    core/                  # Environment settings
    db/                    # Engine, sessions, metadata and test safety
    schemas/               # API validation
    services/              # Use cases and transaction ownership
    repositories/          # Queries; no independent commits
    models/                # Application table mappings
  migrations/              # Alembic environment and revisions 0001 through 0007
  scripts/                 # Test database provisioning and administrator bootstrap
  tests/unit/              # No real database required
  tests/integration/       # Restricted PostgreSQL test database required
  pyproject.toml, uv.lock, .python-version, alembic.ini, Dockerfile
docs/architecture/
docs/decisions/
docker-compose.yml
.env.example
```

Synchronous HTTP handlers run blocking queries in FastAPI worker threads. Each
request receives an injected session; closing it rolls back uncommitted work.
Services own their use-case transactions. Lifespan creates the engine/session factory
and disposes the engine on shutdown. Startup does not require a healthy database.

## Prerequisites

- uv (validated with 0.10.2); it can provision Python 3.12.
- Docker Engine and Docker Compose available inside **Ubuntu WSL**.
- Git. Run commands from the repository root unless specified otherwise.

Docker does not need to be installed again on Windows if it works inside WSL.
Windows and WSL require separate Python virtual environments; never reuse a
Windows `.venv` from Linux. The documented primary flow runs Python on Windows
and PostgreSQL in WSL, exposed through localhost.

## Environment and Python setup

PowerShell:

```powershell
Copy-Item .env.example .env  # First setup only; never overwrite an existing .env
uv sync --project backend --locked
# Optional activation; uv run does not require activation:
.\backend\.venv\Scripts\Activate.ps1
```

Edit root `.env`, replacing the example development password in `POSTGRES_PASSWORD`,
`DATABASE_URL` and `DOCKER_DATABASE_URL`. URL-encode special characters in URL
passwords. The host URL uses `localhost:5432`; the container URL uses `db:5432`.
Keep the database, username and port consistent with `POSTGRES_*`.
Keep existing working development credentials unchanged during hardening.

Settings and test settings load the **repository root `.env`**, independently of
the current directory. Process environment variables take precedence. Tests never
fall back from `TEST_DATABASE_URL` to `DATABASE_URL`. Provisioning below writes
test configuration without printing secrets. `.env` is ignored by Git and excluded
from the Docker build context. Commit `.env.example`, never real credentials.

For Python inside Ubuntu WSL, use its own uv installation and a separate environment:

```bash
cd /mnt/d/Projects/wastewise
export UV_PROJECT_ENVIRONMENT="$HOME/.cache/wastewise-venv"
uv sync --project backend --locked
```

Keep this variable set for subsequent WSL `uv run` commands.

## Docker and PostgreSQL

From PowerShell, access the existing WSL installation:

```powershell
wsl.exe -d Ubuntu -- docker version
wsl.exe -d Ubuntu -- docker compose version
wsl.exe -d Ubuntu -- bash -lc 'cd /mnt/d/Projects/wastewise && docker compose ps'
```

Inside Ubuntu WSL:

```bash
cd /mnt/d/Projects/wastewise
docker compose up -d --wait db  # Needed only when the database is stopped
docker compose ps
docker compose port db 5432
docker inspect --format '{{.State.Health.Status}}' wastewise-db-1
docker inspect --format '{{json .Mounts}}' wastewise-db-1
docker volume inspect wastewise_postgres_data
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Container/volume names assume the default project name `wastewise`; use
`docker compose ps` and inspect its container ID if your project name differs.
The named PostgreSQL volume mounts at `/var/lib/postgresql/data` and survives
container restarts. Ports bind only to `127.0.0.1`. **Never run `down -v`, volume
prune or delete a volume to resolve a connection problem.** PostgreSQL initialization
variables do not change credentials in an already initialized volume.

If an agent cannot execute WSL, run the exact commands above manually. An access
denial in its execution environment does not establish that Docker is misconfigured.

## Provision the isolated test database

From `backend/` in PowerShell (or WSL with its separate Python environment):

```powershell
uv run --locked python -m scripts.provision_test_database --write-env
```

The script uses the existing development admin connection to create database
`wastewise_test`, owned by login role `wastewise_test`. It generates a random
password on first provisioning and saves the URL, approved name and role to the
ignored root `.env`. Repeating the command reuses that password and preserves all
existing test data. For externally supplied credentials, set `TEST_DATABASE_PASSWORD`
securely in the process environment before provisioning. Do not put it in shell
history. Do not run provisioning while test jobs are active.

The test role has no superuser, database/role creation, replication, bypass-RLS or
role-membership privileges. It owns the test database and cannot connect to
development. The script refuses unexpected existing ownership or elevated test roles;
it never drops databases or changes database owners.

PostgreSQL has no per-role DENY privilege. To prevent test access inherited through
`PUBLIC`, provisioning revokes `PUBLIC CONNECT` on the development database and
revokes `PUBLIC` privileges on the test database and its public schema. Development
ownership and explicit grants remain unchanged; other development users relying
on `PUBLIC CONNECT` need an explicit administrator-reviewed CONNECT grant. The
script verifies the test role has no effective development CONNECT privilege.
It refuses existing test-role sessions outside the test database rather than
terminating sessions.

The generated configuration is equivalent to:

```dotenv
TEST_DATABASE_URL=postgresql+psycopg://wastewise_test:URL_ENCODED_TEST_PASSWORD@localhost:5432/wastewise_test
TEST_DATABASE_NAME=wastewise_test
TEST_DATABASE_ROLE=wastewise_test
```

Both shells can simply use root `.env`. To override it explicitly for a CI session:

```powershell
$env:TEST_DATABASE_NAME = 'wastewise_test'
$env:TEST_DATABASE_ROLE = 'wastewise_test'
# Supply TEST_DATABASE_URL through your CI secret/environment configuration.
# A local masked prompt avoids recording the URL in shell history:
$env:TEST_DATABASE_URL = [System.Net.NetworkCredential]::new('', (Read-Host 'Test URL' -AsSecureString)).Password
```

```bash
export TEST_DATABASE_NAME=wastewise_test
export TEST_DATABASE_ROLE=wastewise_test
read -rs -p 'Test URL: ' TEST_DATABASE_URL; printf '\n'
export TEST_DATABASE_URL
```

Do not export the development URL as the test URL. Missing/invalid integration
configuration causes a visible **test error**, not a silent skip. Unit-only runs
do not require test database configuration.

## Run FastAPI

From `backend/`:

```powershell
uv run --locked uvicorn app.main:create_app --factory --reload
```

- Swagger UI: <http://localhost:8000/docs>
- OpenAPI: <http://localhost:8000/openapi.json>
- Organization, catalogue, and procurement routes use `/api/v1/organizations`. See the contract
  for permissions, decimal strings and inactive-resource inspection. [Catalogue API](docs/architecture/catalogue-api.md)
- Store-scoped procurement includes draft, submit and cancel operations, with
  eligible supplier lookup and frozen submitted costs. [Procurement API](docs/architecture/procurement-api.md)
- Store-scoped inventory receives submitted orders, records opening stock and
  corrections, and supports quarantine and release. Inventory writes require an
  Idempotency-Key. Reports cover summaries, expiry and read-only reconciliation.
  [Inventory API](docs/architecture/inventory-api.md)
- Store-scoped sales record live FEFO deductions and historical financials. Recording
  requires an Idempotency-Key and the quoted listing price for each item.
  [Sales API](docs/architecture/sales-api.md)
- Store-scoped waste records deduct confirmed disposal from an exact batch.
  Recording requires an Idempotency-Key. [Waste API](docs/architecture/waste-api.md)
- `GET /health/live`: `200 {"status":"alive"}`; no database query.
- `GET /health/ready`: `200 {"status":"ready"}` after `SELECT 1`, or
  `503 {"detail":"Database unavailable"}`. This checks connectivity only.
  Before production deployment, require a separate check that the deployed
  application and database migration revision are compatible.

Alternatively, inside WSL at the root:

```bash
docker compose up -d --build api
docker compose exec api /app/backend/.venv/bin/alembic current
```

Use either the host API or container API on port 8000. Apply migrations explicitly
before serving traffic; startup never creates tables automatically.

## Alembic and timeouts

From `backend/`, the following ordinary commands target **development**:

```powershell
uv run --locked alembic current
uv run --locked alembic heads
uv run --locked alembic history
uv run --locked alembic upgrade head --sql
# Apply reviewed migrations only:
uv run --locked alembic upgrade head
```

Revision `0001` creates eight foundation tables. Revision `0002` adds two authentication tables.
Revision `0003` adds four procurement tables and the supporting store-listing key.
Revision `0004` adds three inventory tables and the supporting order-item key. Revision 0005 adds
receipt sources, adjustment metadata, status events and lifecycle requests. Revision 0006 adds
sales, sale items and allocations, with allocation-linked SALE movements. Revision 0007
adds transactional waste records and WASTE movements. After upgrading,
`current` should report `0007 (head)`. Add future model imports in `app/models/__init__.py`; generate changes
using `alembic revision --autogenerate -m "description"` and review the result.
Never use `create_all()` or edit applied revisions.

The explicit guarded test CLI connects to the **test database** for migrations:

```powershell
uv run --locked alembic -x test=true current
uv run --locked alembic -x test=true upgrade head
```

Test migrations require online identity checks; test offline mode is rejected.
Integration fixtures and guarded Alembic load development configuration to
verify isolation. On the test connection, they check actual database, login/current
role, database ownership and role privileges, and verify that the restricted test
role lacks `CONNECT` access to the development database. All tests marked
`integration` automatically require the guarded engine fixture. Alembic also
rejects unguarded invocation under Pytest, including
subprocesses inheriting its test context. Future destructive test cleanup must call
`verify_test_connection` immediately before operating. Foundation tests roll back
their data, and the migration round trip checks that the test tables are empty
before downgrading inside a transaction.

| Environment setting | Default | Purpose |
| --- | --- | --- |
| `DB_CONNECT_TIMEOUT_SECONDS` | 3 | Fail quickly on unavailable local PostgreSQL |
| `DB_POOL_TIMEOUT_SECONDS` | 5 | Bound connection-pool wait |
| `DB_STATEMENT_TIMEOUT_MS` | 3000 | Bound normal application queries; 0 disables it |
| `MIGRATION_STATEMENT_TIMEOUT_MS` | 120000 | Allow development DDL without unlimited hangs |
| `TEST_STATEMENT_TIMEOUT_MS` | 30000 | Allow test queries/DDL independently of application timeout |

All values are validated. These are individual limits, not an HTTP deadline.
Guarded test migrations use the test timeout. Increase it explicitly for slower
migration checks. Compose forwards application/migration timeouts to the API.

## Testing and quality checks

Run these commands from the repository root to keep each suite in its own project directory.

```powershell
uv run --directory backend --locked pytest
uv run --directory ml --locked --extra dataset pytest
```

`--directory` sets the working directory for pytest. With `--project` alone,
pytest runs from the repository root and can collect tests from both projects.
The backend suite requires the guarded
PostgreSQL test database. The ML suite installs PyArrow through the `dataset`
extra.

From `backend/`:

```powershell
uv run --locked pytest -m 'not integration'
uv run --locked pytest -m integration
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
```

Run `uv lock --check --project backend` from the root to verify lock consistency.
Unit tests cover health behavior, cleanup and unsafe test configuration/identity
rejection. Integration tests verify real readiness, guarded Alembic connectivity,
transactional test DDL/DML and denied development login. They also verify model
constraints, tenant consistency and the initial migration round trip.

## Roles and database safety

| Responsibility | Proposed role | Permissions |
| --- | --- | --- |
| Administration | Existing PostgreSQL admin | Provision roles/databases and grant privileges; keep out of runtime after transition |
| Development migrations | Future `wastewise_migrator` | Own application schema/objects; DDL in development database |
| Application runtime | Future `wastewise_app` | CONNECT, schema USAGE, required table DML/sequence access; no DDL or ownership |
| Automated tests | `wastewise_test` | Owns the test database and has no development CONNECT |

The existing development URL still uses its original superuser credentials and
ownership. Migrating runtime and schema roles is a separate approved change.
Separate runtime and migration roles are recommended before deployment or shared
environments to limit an application compromise to runtime privileges. New runtime roles
must receive explicit CONNECT grants after removal of PUBLIC access. Do not grant
the test role membership in any development/admin role.

Use the test database for future migration upgrade/downgrade/re-upgrade tests.
Do not downgrade development or run automated cleanup there. Database ownership
and grants protect data in addition to URL guards; arbitrary administrator SQL
can still bypass application safeguards. Never log full connection URLs/passwords.

## Troubleshooting

Database errors omit connection details. See the operational guidance for collecting diagnostics safely. [Credential-safe database diagnostics](docs/architecture/development-environment.md#credential-safe-database-diagnostics)

- If uv reports a cache access error, set a writable cache for the current
  PowerShell session from the repository root with
  `$env:UV_CACHE_DIR = Join-Path $PWD '.uv-cache'`.
- **Docker missing in PowerShell:** use `wsl.exe -d Ubuntu -- ...`; verify Docker
  inside WSL before considering any installation/configuration change.
- **Connection refused:** check WSL container health, published port, localhost
  forwarding and whether your URL uses the host or container hostname.
- **Authentication failure:** check ignored `.env`, URL encoding and process
  overrides. Existing volumes retain their original credentials.
- **Test configuration error:** provision first; verify all three `TEST_DATABASE_*`
  settings. A value exported earlier overrides `.env`; remove stale overrides.
- **Isolation guard rejects a connection:** inspect actual database/role grants
  as administrator; never disable the guard or reuse development credentials.
- **Provisioning refuses existing privileges/ownership:** review the existing
  role/database manually. The script intentionally refuses automatic ownership
  changes and does not remove existing data.
- **Statement timeout:** choose the relevant application, migration or test
  timeout rather than disabling limits globally.
- **Windows/WSL Python mismatch:** use separate environments as described above.
- **Git dubious ownership:** verify repository ownership and use a scoped
  `git -c safe.directory=D:/Projects/wastewise status`; do not trust every path.
- **HTTPX deprecation warning:** current upstream Starlette emits a warning for
  its HTTPX test client. Tests still run; no extra dependency was added for it.

## Authentication setup

From `backend/`, after syncing dependencies, generate the API signing key once in the ignored root .env. This command preserves an existing nonempty key and does not print the generated value.

```console
uv run --locked python -c "import secrets; from dotenv import dotenv_values,set_key; p='../.env'; existing=dotenv_values(p).get('JWT_SECRET'); existing or set_key(p,'JWT_SECRET',secrets.token_urlsafe(32))"
```

Keep the key consistent across API restarts. Database-only tools operate without it.
Optional settings include `JWT_ISSUER` and `JWT_AUDIENCE`. `ACCESS_TTL_SECONDS`
defaults to 900 seconds and accepts values from 1 to 900, up to
`SESSION_TTL_SECONDS`, which defaults to 604800 seconds (7 days). An existing
`ACCESS_TTL_SECONDS` setting above 900 must be lowered before the API can start.

After applying migrations, a local operator can bootstrap an **empty installation** from an interactive terminal. Supply the real organization identity and administrator email in place of these example values.

```console
uv run --locked python -m scripts.bootstrap_admin --organization "Example Market" --business-type supermarket --currency USD --name "Initial Administrator" --email admin@example.test
```

Enter and confirm the password at the hidden prompt. In local Swagger at `/docs`, call `POST /api/v1/auth/login` and use the returned access token in **Authorize**. Refresh one request at a time. Browser cookie authentication is disabled by default. See the [browser development setup](docs/architecture/development-environment.md#browser-authentication-development) for the future React integration and the [authentication API](docs/architecture/authentication-api.md) for both transports.
