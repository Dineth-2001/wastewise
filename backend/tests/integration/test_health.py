import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.core.config import Settings
from app.db.test_safety import DatabaseTestSettings
from app.main import create_app


@pytest.mark.integration
def test_readiness_with_postgresql(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    app = create_app(database_configuration.application_settings(Settings()))
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
