from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def session() -> MagicMock:
    return MagicMock(spec=Session)


@pytest.fixture
def client(session: MagicMock) -> Iterator[TestClient]:
    settings = Settings(database_url=SecretStr("postgresql+psycopg://test:test@localhost/test"))
    app = create_app(settings)

    def override_session() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client


def test_liveness_does_not_query_database(client: TestClient, session: MagicMock) -> None:
    session.execute.side_effect = OperationalError("SELECT 1", {}, Exception("offline"))
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    session.execute.assert_not_called()


def test_readiness_queries_database(client: TestClient, session: MagicMock) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    session.execute.assert_called_once()
    assert str(session.execute.call_args.args[0]) == "SELECT 1"
    session.execute.return_value.scalar_one.assert_called_once()


def test_readiness_returns_503_without_database_details(
    client: TestClient, session: MagicMock
) -> None:
    session.execute.side_effect = OperationalError(
        "SELECT 1", {}, Exception("private connection details")
    )
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
