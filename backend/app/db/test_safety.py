"""Fail-closed configuration and live identity checks for database test tooling."""

from typing import Literal
from urllib.parse import unquote

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection, text
from sqlalchemy.engine import URL, make_url

from app.core.config import ROOT, Settings


class UnsafeTestDatabase(ValueError):
    pass


class DatabaseTestSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    test_database_url: SecretStr = Field(min_length=1)
    test_database_name: Literal["wastewise_test"]
    test_database_role: Literal["wastewise_test"]
    test_statement_timeout_ms: int = Field(default=30000, ge=1)

    def validated_url(self, development: Settings) -> URL:
        try:
            url = make_url(self.test_database_url.get_secret_value())
            dev = make_url(development.database_url.get_secret_value())
        except Exception:
            raise UnsafeTestDatabase("Invalid database URL; details suppressed") from None
        # Compare database names independently of hosts, aliases, credentials and encoding.
        name = unquote(url.database or "")
        if (
            url.drivername != "postgresql+psycopg"
            or name != self.test_database_name
            or name.casefold() == unquote(dev.database or "").casefold()
            or url.username != self.test_database_role
            or url.query
        ):
            raise UnsafeTestDatabase("Test URL must target the approved test database and role")
        return url

    def application_settings(self, development: Settings) -> Settings:
        self.validated_url(development)
        return development.model_copy(
            update={
                "database_url": self.test_database_url,
                "db_statement_timeout_ms": self.test_statement_timeout_ms,
            }
        )


def verify_test_connection(
    connection: Connection, configuration: DatabaseTestSettings, development: Settings
) -> None:
    configuration.validated_url(development)
    row = (
        connection.execute(
            text(
                "SELECT current_database() AS database, current_user AS role, "
                "session_user AS login, r.rolsuper, r.rolcreatedb, r.rolcreaterole, "
                "r.rolreplication, r.rolbypassrls, "
                "pg_get_userbyid(d.datdba) AS owner, "
                "EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid) AS memberships "
                "FROM pg_roles r JOIN pg_database d ON d.datname = current_database() "
                "WHERE r.rolname = current_user"
            )
        )
        .mappings()
        .one()
    )
    dev_name = unquote(make_url(development.database_url.get_secret_value()).database or "")
    access = connection.execute(
        text("SELECT has_database_privilege(current_user, :database, 'CONNECT')"),
        {"database": dev_name},
    ).scalar_one()
    if (
        row["database"] != configuration.test_database_name
        or row["role"] != configuration.test_database_role
        or row["login"] != configuration.test_database_role
        or row["owner"] != configuration.test_database_role
        or any(
            row[key]
            for key in (
                "rolsuper",
                "rolcreatedb",
                "rolcreaterole",
                "rolreplication",
                "rolbypassrls",
                "memberships",
            )
        )
        or access
    ):
        raise UnsafeTestDatabase(
            "Connected database identity or privileges failed isolation checks"
        )
