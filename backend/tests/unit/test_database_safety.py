from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr, ValidationError

from app.core.config import ROOT, Settings
from app.db.test_safety import (
    DatabaseTestSettings,
    UnsafeTestDatabase,
    verify_test_connection,
)

DEV = "postgresql+psycopg://admin:dummy@localhost/wastewise"
TEST = "postgresql+psycopg://wastewise_test:dummy@localhost/wastewise_test"


def test_alembic_under_pytest_rejects_unguarded_development_configuration() -> None:
    config = Config(str(ROOT / "backend/alembic.ini"))
    with pytest.raises(RuntimeError, match="requires guarded test configuration"):
        command.current(config)


def configuration(url: str = TEST) -> DatabaseTestSettings:
    return DatabaseTestSettings(
        test_database_url=SecretStr(url),
        test_database_name="wastewise_test",
        test_database_role="wastewise_test",
    )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://wastewise_test:dummy@127.0.0.1/wastewise",
        "postgresql+psycopg://wastewise_test:dummy@db:5432/wastewise",
        "postgresql+psycopg://wastewise_test:dummy@localhost/%77astewise",
        "postgresql+psycopg://wastewise_test:dummy@localhost/postgres",
        "postgresql+psycopg://admin:dummy@localhost/wastewise_test",
        TEST + "?dbname=wastewise",
        TEST + "?options=-crole=admin",
        "sqlite:///wastewise_test",
        "not a URL",
    ],
)
def test_rejects_unapproved_targets(url: str) -> None:
    with pytest.raises(UnsafeTestDatabase):
        configuration(url).validated_url(Settings(database_url=SecretStr(DEV)))


def test_rejects_development_database_even_if_approved_name_matches() -> None:
    with pytest.raises(UnsafeTestDatabase):
        configuration().validated_url(Settings(database_url=SecretStr(TEST)))


def test_missing_configuration_never_falls_back_to_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ["TEST_DATABASE_URL", "TEST_DATABASE_NAME", "TEST_DATABASE_ROLE"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", DEV)
    with pytest.raises(ValidationError):
        DatabaseTestSettings(_env_file=None)


def test_approved_name_must_be_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEST_DATABASE_NAME", raising=False)
    with pytest.raises(ValidationError):
        DatabaseTestSettings(
            _env_file=None, test_database_url=SecretStr(TEST), test_database_role="wastewise_test"
        )


def test_accepts_explicit_isolated_configuration() -> None:
    settings = configuration().application_settings(Settings(database_url=SecretStr(DEV)))
    assert settings.database_url.get_secret_value() == TEST
    assert settings.db_statement_timeout_ms == 30000


@pytest.mark.parametrize(
    "invalid",
    [
        {"database": "wastewise"},
        {"role": "admin"},
        {"login": "admin"},
        {"owner": "admin"},
        {"rolsuper": True},
        {"rolcreatedb": True},
        {"rolcreaterole": True},
        {"rolreplication": True},
        {"rolbypassrls": True},
        {"memberships": True},
        {"development_access": True},
    ],
)
def test_live_guard_rejects_identity_or_privilege_mismatch(invalid: dict[str, object]) -> None:
    row: dict[str, object] = {
        "database": "wastewise_test",
        "role": "wastewise_test",
        "login": "wastewise_test",
        "owner": "wastewise_test",
        "rolsuper": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolreplication": False,
        "rolbypassrls": False,
        "memberships": False,
    }
    row.update(invalid)
    identity = MagicMock()
    identity.mappings.return_value.one.return_value = row
    access = MagicMock()
    access.scalar_one.return_value = invalid.get("development_access", False)
    connection = MagicMock()
    connection.execute.side_effect = [identity, access]
    with pytest.raises(UnsafeTestDatabase):
        verify_test_connection(connection, configuration(), Settings(database_url=SecretStr(DEV)))


def test_live_guard_accepts_restricted_test_owner() -> None:
    connection = MagicMock()
    row = {
        "database": "wastewise_test",
        "role": "wastewise_test",
        "login": "wastewise_test",
        "owner": "wastewise_test",
        "rolsuper": False,
        "rolcreatedb": False,
        "rolcreaterole": False,
        "rolreplication": False,
        "rolbypassrls": False,
        "memberships": False,
    }
    identity = MagicMock()
    identity.mappings.return_value.one.return_value = row
    access = MagicMock()
    access.scalar_one.return_value = False
    connection.execute.side_effect = [identity, access]
    verify_test_connection(connection, configuration(), Settings(database_url=SecretStr(DEV)))
