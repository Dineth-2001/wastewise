from unittest.mock import patch

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.db.session import build_engine


def test_engine_uses_separate_configurable_timeouts() -> None:
    settings = Settings(
        database_url=SecretStr("postgresql+psycopg://dummy:dummy@localhost/dummy"),
        db_connect_timeout_seconds=7,
        db_pool_timeout_seconds=9,
        db_statement_timeout_ms=5000,
        migration_statement_timeout_ms=180000,
    )
    with (
        patch("app.db.session.create_engine") as create,
        patch("app.db.session.event.listen"),
    ):
        build_engine(settings)
        assert create.call_args.kwargs["pool_timeout"] == 9
        assert create.call_args.kwargs["isolation_level"] == "READ COMMITTED"
        assert create.call_args.kwargs["connect_args"] == {
            "connect_timeout": 7,
            "options": "-c statement_timeout=5000",
        }
        build_engine(settings, migration=True)
        assert create.call_args.kwargs["connect_args"]["options"] == "-c statement_timeout=180000"


@pytest.mark.parametrize(
    "field",
    [
        "db_connect_timeout_seconds",
        "db_pool_timeout_seconds",
        "db_statement_timeout_ms",
        "migration_statement_timeout_ms",
    ],
)
def test_negative_timeouts_are_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {"database_url": "postgresql+psycopg://dummy:dummy@localhost/dummy", field: -1}
        )
