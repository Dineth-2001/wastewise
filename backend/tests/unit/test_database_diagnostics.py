import getpass
import logging
import sys
import traceback
from collections.abc import Callable
from unittest.mock import Mock

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from app.core.config import ROOT, Settings
from app.db.diagnostics import ConfigurationError, DatabaseDiagnosticError
from app.db.session import build_engine
from app.main import create_app
from scripts import bootstrap_admin, provision_test_database

PASSWORD = "synthetic-db-password"
DEV_URL = f"postgresql+psycopg://example:{PASSWORD}@db.invalid/wastewise"
TEST_URL = f"postgresql+psycopg://wastewise_test:{PASSWORD}@db.invalid/wastewise_test"


@pytest.fixture
def failed_connect(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> Callable[..., None]:
    # Restore logger flags after each test.
    for name in ("psycopg", "sqlalchemy.pool.impl.QueuePool.wastewise"):
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "disabled", False)
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("DATABASE_URL", DEV_URL)
    monkeypatch.setenv("TEST_DATABASE_URL", TEST_URL)
    monkeypatch.setenv("TEST_DATABASE_NAME", "wastewise_test")
    monkeypatch.setenv("TEST_DATABASE_ROLE", "wastewise_test")

    def refuse(*args: object, **kwargs: object) -> None:
        failure = psycopg.OperationalError(f"Connection refused: {DEV_URL} {TEST_URL}")
        logging.getLogger("psycopg").debug("driver error: %s", failure)
        raise failure

    monkeypatch.setattr(psycopg, "connect", refuse)
    return refuse


def assert_no_credentials(output: str) -> None:
    for value in (PASSWORD, DEV_URL, TEST_URL):
        assert value not in output


def test_engine_connection_error_has_no_raw_exception(
    failed_connect: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    engine = build_engine(Settings())
    try:
        with pytest.raises(DatabaseDiagnosticError, match="PostgreSQL connection failed") as error:
            engine.connect()
        assert error.value.__suppress_context__
        assert engine.hide_parameters
        assert_no_credentials("".join(traceback.format_exception(error.value)) + caplog.text)
    finally:
        engine.dispose()


def test_api_connection_error_is_sanitized(
    failed_connect: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(create_app()) as client:
        ready = client.get("/health/ready")
        login = client.post(
            "/api/v1/auth/login", json={"email": "test@example.test", "password": "synthetic"}
        )
    assert ready.status_code == login.status_code == 503
    assert_no_credentials(ready.text + login.text + caplog.text)


@pytest.mark.parametrize("guarded", [False, True])
def test_alembic_connection_error_is_sanitized(
    guarded: bool,
    failed_connect: Callable[..., None],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    config = Config(str(ROOT / "backend/alembic.ini"))
    if guarded:
        config.cmd_opts = Mock(x=["test=true"])
    with pytest.raises(DatabaseDiagnosticError, match="PostgreSQL migration failed") as error:
        command.current(config)
    assert error.value.__suppress_context__
    assert_no_credentials("".join(traceback.format_exception(error.value)) + caplog.text)


def test_provisioning_connection_error_is_sanitized(
    failed_connect: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(DatabaseDiagnosticError, match="Test provisioning failed") as error:
        provision_test_database.provision(write_env=False)
    assert error.value.__suppress_context__
    assert_no_credentials("".join(traceback.format_exception(error.value)) + caplog.text)


def test_provisioning_server_error_is_sanitized(
    failed_connect: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    connection.execute.side_effect = psycopg.ProgrammingError(f"SQL detail includes {PASSWORD}")
    monkeypatch.setattr(psycopg, "connect", Mock(return_value=connection))
    with pytest.raises(DatabaseDiagnosticError) as error:
        provision_test_database.provision(write_env=False)
    assert_no_credentials("".join(traceback.format_exception(error.value)) + caplog.text)


def test_error_parameter_hiding_does_not_hide_driver_message() -> None:
    failure = OperationalError(
        "SELECT 1", {"password": "hidden"}, Exception(PASSWORD), hide_parameters=True
    )
    assert PASSWORD in str(failure)
    assert "'password': 'hidden'" not in str(failure)


def test_invalid_startup_settings_hide_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"malformed/{PASSWORD}")
    with pytest.raises(ConfigurationError, match="Invalid database settings") as error:
        create_app()
    assert_no_credentials("".join(traceback.format_exception(error.value)))

    signing_input = "invalid-synthetic-signing-key"
    monkeypatch.setenv("JWT_SECRET", signing_input)
    with pytest.raises(ConfigurationError, match="Invalid authentication settings") as error:
        with TestClient(create_app(Settings(database_url=SecretStr(DEV_URL)))):
            pytest.fail("Invalid signing settings permitted startup")
    assert signing_input not in "".join(traceback.format_exception(error.value))
    assert error.value.__suppress_context__


def test_bootstrap_cli_suppresses_database_failure(
    failed_connect: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(sys, "stdin", Mock(isatty=Mock(return_value=True)))
    monkeypatch.setattr(getpass, "getpass", Mock(return_value="synthetic passphrase"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "bootstrap_admin",
            "--organization",
            "Demo",
            "--business-type",
            "other",
            "--currency",
            "USD",
            "--name",
            "Operator",
            "--email",
            "demo@example.test",
        ],
    )
    with pytest.raises(SystemExit, match="Bootstrap refused") as error:
        bootstrap_admin.main()
    assert_no_credentials("".join(traceback.format_exception(error.value)) + caplog.text)
