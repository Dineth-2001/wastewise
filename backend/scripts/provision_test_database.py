"""Provision only the approved test database; never drop databases or change owners."""

import argparse
import os
import secrets
from typing import Any

import psycopg
from dotenv import dotenv_values, set_key
from psycopg import sql
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import ROOT, Settings
from app.db.diagnostics import (
    safe_configuration,
    safe_database_diagnostics,
    suppress_raw_database_logs,
)

TEST_NAME = "wastewise_test"


@safe_database_diagnostics(
    "Test provisioning failed. Check PostgreSQL connectivity and administrator privileges."
)
def provision(*, write_env: bool) -> None:
    suppress_raw_database_logs()
    with safe_configuration("Invalid provisioning settings. Check DATABASE_URL and timeouts."):
        settings = Settings()
    dev = make_url(settings.database_url.get_secret_value())
    if not dev.database or dev.database == TEST_NAME:
        raise ValueError("Development database must be distinct from the approved test database")
    values = {**dotenv_values(ROOT / ".env"), **os.environ}
    configured = values.get("TEST_DATABASE_URL")
    password = values.get("TEST_DATABASE_PASSWORD")
    if configured:
        try:
            existing_url = make_url(configured)
        except (ValueError, ArgumentError):
            existing_url = None
        if (
            existing_url is None
            or existing_url.database != TEST_NAME
            or existing_url.username != TEST_NAME
        ):
            raise ValueError("Existing test URL does not name the approved database and role")
        password = password or existing_url.password
    if not password:
        if not write_env:
            raise ValueError(
                "Set TEST_DATABASE_PASSWORD or use --write-env to save a generated secret"
            )
        password = secrets.token_urlsafe(32)
    arguments: dict[str, Any] = {
        "host": dev.host,
        "port": dev.port or 5432,
        "dbname": dev.database,
        "user": dev.username,
        "password": dev.password,
        "connect_timeout": settings.db_connect_timeout_seconds,
    }
    with psycopg.connect(**arguments, autocommit=True) as connection:
        role = connection.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
            "EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid) "
            "FROM pg_roles r WHERE rolname = %s",
            (TEST_NAME,),
        ).fetchone()
        if role and any(role):
            raise ValueError("Existing test role has elevated privileges; refusing to modify it")
        database = connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (TEST_NAME,)
        ).fetchone()
        if database and database[0] != TEST_NAME:
            raise ValueError(
                "Existing test database has a different owner; refusing ownership changes"
            )
        if connection.execute(
            "SELECT 1 FROM pg_stat_activity WHERE usename = %s AND datname <> %s",
            (TEST_NAME, TEST_NAME),
        ).fetchone():
            raise ValueError(
                "Existing test role has sessions outside the test database; stop them first"
            )
        if not role:
            connection.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS NOINHERIT PASSWORD {}"
                ).format(sql.Identifier(TEST_NAME), sql.Literal(password))
            )
        else:
            # Dedicated test credentials only; development credentials are never changed.
            connection.execute(
                sql.SQL("ALTER ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
                    sql.Identifier(TEST_NAME), sql.Literal(password)
                )
            )
        if not database:
            connection.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(TEST_NAME), sql.Identifier(TEST_NAME)
                )
            )
        # PostgreSQL has no per-role DENY: revoke inherited PUBLIC connectivity.
        # Explicit grants and development ownership remain untouched.
        connection.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
                sql.Identifier(dev.database)
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(TEST_NAME))
        )
        allowed = connection.execute(
            "SELECT has_database_privilege(%s, %s, 'CONNECT')", (TEST_NAME, dev.database)
        ).fetchone()
        if allowed and allowed[0]:
            raise ValueError("Test role has an explicit development grant; refusing to proceed")
    arguments["dbname"] = TEST_NAME
    with psycopg.connect(**arguments, autocommit=True) as connection:
        connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        connection.execute(
            sql.SQL("GRANT ALL ON SCHEMA public TO {}").format(sql.Identifier(TEST_NAME))
        )
    test_url = dev.set(username=TEST_NAME, password=password, database=TEST_NAME, query={})
    if write_env:
        for name, value in {
            "TEST_DATABASE_URL": test_url.render_as_string(hide_password=False),
            "TEST_DATABASE_NAME": TEST_NAME,
            "TEST_DATABASE_ROLE": TEST_NAME,
        }.items():
            set_key(str(ROOT / ".env"), name, value)
    print("Provisioned wastewise_test with restricted role; development ownership/data unchanged.")
    print(
        "PUBLIC connectivity to the development database is revoked; explicit grants are preserved."
    )
    if write_env:
        print("Test configuration saved to ignored root .env; no credentials printed.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-env", action="store_true")
    args = parser.parse_args()
    try:
        provision(write_env=args.write_env)
    except Exception:
        raise SystemExit(
            "Provisioning failed; details suppressed to protect credentials. "
            "Check admin access, existing test ownership/privileges and configuration."
        ) from None


if __name__ == "__main__":
    main()
