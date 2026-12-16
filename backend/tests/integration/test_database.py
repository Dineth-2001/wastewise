import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url

from app.core.config import ROOT, Settings
from app.db.test_safety import DatabaseTestSettings, verify_test_connection

pytestmark = pytest.mark.integration


def test_migrations_use_verified_connection(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    with test_engine.begin() as connection:
        verify_test_connection(connection, database_configuration, Settings())
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes["connection"] = connection
        config.attributes["test_configuration"] = database_configuration
        command.upgrade(config, "head")
        command.current(config)
        assert (
            connection.execute(
                text("SELECT setting::int FROM pg_settings WHERE name = 'statement_timeout'")
            ).scalar_one()
            == database_configuration.test_statement_timeout_ms
        )


def test_schema_operations_are_transactional_and_isolated(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    with test_engine.connect() as connection:
        verify_test_connection(connection, database_configuration, Settings())
        connection.execute(text("CREATE TEMPORARY TABLE isolation_probe (id integer)"))
        connection.execute(text("INSERT INTO isolation_probe VALUES (1)"))
        assert connection.execute(text("SELECT count(*) FROM isolation_probe")).scalar_one() == 1
        # Roll back only this session's temporary DDL/DML. No application tables are cleaned.
        connection.rollback()
        assert (
            connection.execute(text("SELECT to_regclass('pg_temp.isolation_probe')")).scalar_one()
            is None
        )


def test_development_login_is_denied(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    dev = make_url(Settings().database_url.get_secret_value())
    target = database_configuration.validated_url(Settings())
    with pytest.raises(psycopg.OperationalError, match="permission denied for database") as denied:
        with psycopg.connect(
            host=dev.host,
            port=dev.port or 5432,
            dbname=dev.database,
            user=target.username,
            password=target.password,
            connect_timeout=3,
        ):
            pytest.fail("Test role connected to development database")
    # libpq can aggregate startup errors across IPv4/IPv6 and omit SQLSTATE.
    # Require the server's privilege diagnostic rather than accepting an auth/network failure.
    assert "CONNECT privilege" in str(denied.value)
