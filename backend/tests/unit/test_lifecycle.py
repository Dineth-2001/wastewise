from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app


def test_session_cleanup_and_engine_disposal() -> None:
    settings = Settings(database_url=SecretStr("postgresql+psycopg://test:test@localhost/test"))
    engine = MagicMock()
    session = MagicMock()
    session_context = MagicMock()
    session_context.__enter__.return_value = session
    factory = MagicMock(return_value=session_context)
    with (
        patch("app.main.build_engine", return_value=engine),
        patch("app.main.build_session_factory", return_value=factory),
    ):
        with TestClient(create_app(settings)) as client:
            assert client.get("/health/ready").status_code == 200
            session_context.__exit__.assert_called_once()
            engine.dispose.assert_not_called()
        engine.dispose.assert_called_once()
