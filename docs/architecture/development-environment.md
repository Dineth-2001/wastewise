# Development environment

The [README](../../README.md) is the authoritative setup runbook. This document
explains the environment boundaries and the safeguards behind those commands.

## Host and container boundaries

The primary setup uses Python 3.12 on Windows and Compose inside Ubuntu WSL.
Python can run in WSL with its own environment. Windows and Linux virtual
environments are platform-specific. uv uses `backend/pyproject.toml`,
`backend/.python-version` and `backend/uv.lock` to reproduce the dependency set.
[Environment and Python setup](../../README.md#environment-and-python-setup)

Backend uv installs `wastewise-ml` from the sibling `ml/` directory. The ML
project retains its own lock and platform-specific environment. Use the
[ML setup commands](../../ml/README.md) for inference, datasets, or exploration.
After editing ML source, reinstall the path dependency with
`uv sync --project backend --locked --reinstall-package wastewise-ml` before
testing the backend. Refresh both locks when changing shared package metadata.

Compose runs PostgreSQL 17 with a health check and publishes its port on loopback.
The `postgres_data` named volume mounts at `/var/lib/postgresql/data`. It holds
both local databases and persists across container replacement. Keep it when
troubleshooting. The optional API service reaches PostgreSQL via `db` on the
Compose network, and receives environment configuration from Compose. The image
uses the root context and the checked-in backend Dockerfile and ignore rules.
[Docker and PostgreSQL](../../README.md#docker-and-postgresql)

## Configuration and secrets

Pydantic Settings reads the root `.env` and gives process environment variables
precedence. Host runs use `DATABASE_URL`. Compose sets the API's
`DATABASE_URL` from `DOCKER_DATABASE_URL`. PostgreSQL initialization uses
`POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB`. Existing volume
credentials are independent of later edits to those initialization values.
Keep real credentials in the ignored environment file or process environment.
Store placeholder values in `.env.example`. The API requires a separate random `JWT_SECRET` at startup. Configure it using the [README instructions](../../README.md#authentication-setup). Signing settings live in `AuthSettings`; database-only migrations and provisioning do not load that key. The settings type masks database URLs in representations, and application and tooling output should omit credentials.

## Browser authentication development

Browser mode defaults to `disabled`. The browser routes remain in OpenAPI
and return 404 in this mode. `BROWSER_AUTH_MODE=https` requires an exact
canonical HTTPS `BROWSER_AUTH_ORIGIN` and an HTTPS ASGI request scheme.
The origin consists of scheme, host and port, with default ports omitted.
Paths, query strings, fragments, wildcard hosts and credentials are rejected.
The application checks the ASGI scheme. The deployment must terminate TLS,
strip client-supplied forwarding headers, and trust only the configured
proxy hop. BQ-03.2 covers that deployment configuration.

For local HTTP, explicitly set `ENVIRONMENT=development`,
`BROWSER_AUTH_MODE=loopback`, and an exact loopback origin, such as
`BROWSER_AUTH_ORIGIN=http://localhost:5173`. Keep both servers bound to loopback.
When the React app exists, configure its Vite development proxy to send
relative `/api` requests to the local FastAPI listener without rewriting the
browser Origin. Pick one browser hostname consistently. The backend can
run natively on Windows or in WSL with its own uv environment. The browser
still sees one origin. Loopback mode uses a separate development cookie and
rejects non-loopback origins and non-development environments. Use local
HTTPS to verify production cookie behavior. No credentialed CORS setup is
required. [Browser API](authentication-api.md#browser-operations)

## Test database and migrations

The provisioning script creates or reuses `wastewise_test` and its restricted
owner role. It revokes inherited public CONNECT access to development, restricts
public access to the test database and schema, and checks effective development
CONNECT privilege. It refuses unexpected test ownership or elevated roles.
The development connection still uses the local superuser. Separate runtime and
migration roles are proposed before shared or production use, with no credential
or ownership change approved here. [Provisioning](../../README.md#provision-the-isolated-test-database)

Pytest's integration fixture requires the explicit test URL, database name and role.
It rejects an unsafe connection or missing configuration. The URL is checked before
connection, and the live guard checks the database, login, current role, ownership,
elevated privileges, role membership and effective development CONNECT access.
Foundation data tests roll back fixture data. The migration test confirms
emptiness under locks before downgrading within a test transaction.

Alembic imports the shared model metadata and applies reviewed, versioned
revisions through explicit commands. Ordinary CLI commands use development
settings. Guarded test execution uses the test database for migrations through
`-x test=true` or an explicitly supplied test connection and test configuration.
It also loads development configuration to verify isolation and checks on the
test connection that the restricted test role lacks `CONNECT` access to the
development database. The guard verifies the live connection before changes,
rejects offline test mode and rejects unguarded Alembic execution under Pytest.
Validate upgrade, downgrade and re-upgrade in the isolated database before
applying a reviewed revision to development. [Alembic commands](../../README.md#alembic-and-timeouts)

## Timeouts and verification

| Setting | Default | Scope |
| --- | --- | --- |
| `DB_CONNECT_TIMEOUT_SECONDS` | 3 s | Psycopg connection attempt |
| `DB_POOL_TIMEOUT_SECONDS` | 5 s | Connection pool wait |
| `DB_STATEMENT_TIMEOUT_MS` | 3,000 ms | Runtime statement, with zero disabling the limit |
| `MIGRATION_STATEMENT_TIMEOUT_MS` | 120,000 ms | Development migration statement |
| `TEST_STATEMENT_TIMEOUT_MS` | 30,000 ms | Integration tests and guarded test migrations |

These are separate limits rather than a request-wide deadline. Pytest provides
unit and real PostgreSQL integration checks. Ruff covers lint and formatting,
and mypy uses strict checking. [Testing and quality commands](../../README.md#testing-and-quality-checks)


## Credential-safe database diagnostics

During Milestone 3, PostgreSQL refused a test connection and pytest's long
traceback displayed Psycopg's connection string and keyword arguments, including
the test password. Psycopg can also put connection input in an exception message
when parsing invalid connection strings. The same driver path handles the
development database. JWT signing keys are separate from database settings, and
the API sanitizes signing and database configuration failures at startup.

SQLAlchemy hides bound values. Connection, migration and provisioning boundaries
replace raw database exceptions with messages that identify the failed operation.
The API returns generic database errors and pytest reports unavailable integration
databases without printing a driver traceback. WasteWise suppresses raw SQLAlchemy
engine and pool logs for its engine and the Psycopg loggers used by the driver.

Use the service health, port, selected database and role, privileges, and migration
revision to diagnose failures. Keep real credentials out of command arguments and
shared output. Debuggers, traceback capture with local variables, process and
container environment inspection, shell transcripts, APM and PostgreSQL statement
or audit logging are outside these controls. In particular, provisioning issues
password-bearing role DDL. Review server and proxy logging before provisioning,
restrict access to those logs, and use synthetic credentials when collecting
driver-level traces.

## Windows loopback and PostgreSQL test runtime

On the local Windows/WSL setup, localhost resolved to ::1 before 127.0.0.1,
while Compose published PostgreSQL on IPv4 loopback. The IPv6 socket probe
timed out and the IPv4 probe connected promptly. The same PostgreSQL 17.12
server and guarded identity checks succeeded in both modes. Fresh database
connections took about 2.08 to 2.42 seconds with localhost and 0.02 to 0.04 seconds
with the IPv4 override during the Phase A investigation. This affects elapsed
test time on that environment.

For this local endpoint only, PowerShell can set a process-local override
before running the suite:

```powershell
$env:PGHOSTADDR = '127.0.0.1'
uv run --locked pytest
Remove-Item Env:PGHOSTADDR
```

The application has no hardcoded address override. Use the configured
endpoint for remote databases and continue to use the existing guarded test
database, role, privilege and isolation checks.

During Milestone 6.2 Phase A the local port was unavailable. During implementation Docker Desktop reported the existing PostgreSQL container healthy, while the Ubuntu distribution did not expose the Docker CLI. The process-local IPv4 override reached both databases. Before migration, both reported revision 0006 and the guarded identity, ownership, privilege and development CONNECT checks passed. No container or network configuration was changed.
