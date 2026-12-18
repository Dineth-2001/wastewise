import secrets
from collections.abc import Iterator

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import build_engine
from app.db.test_safety import DatabaseTestSettings, verify_test_connection


@pytest.fixture(autouse=True)
def ephemeral_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", secrets.token_urlsafe(32))


@pytest.fixture(autouse=True)
def enforce_integration_configuration(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("integration") is not None:
        request.getfixturevalue("test_engine")


@pytest.fixture
def database_configuration() -> DatabaseTestSettings:
    try:
        return DatabaseTestSettings()
    except ValidationError:
        pytest.fail(
            "Integration configuration missing/invalid: explicitly configure TEST_DATABASE_URL, "
            "TEST_DATABASE_NAME=wastewise_test and TEST_DATABASE_ROLE=wastewise_test in root .env "
            "or process environment. No development fallback is permitted.",
            pytrace=False,
        )


@pytest.fixture
def test_engine(database_configuration: DatabaseTestSettings) -> Iterator[Engine]:
    development = Settings()
    engine = build_engine(database_configuration.application_settings(development))
    try:
        try:
            with engine.connect() as connection:
                verify_test_connection(connection, database_configuration, development)
        except SQLAlchemyError:
            connected = False
        else:
            connected = True
        if not connected:
            pytest.fail(
                "Integration PostgreSQL unavailable. Check Docker and TEST_DATABASE_URL "
                "without displaying its value.",
                pytrace=False,
            )
        yield engine
    finally:
        engine.dispose()
