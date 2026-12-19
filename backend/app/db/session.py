from typing import Any

from sqlalchemy import Dialect, Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from app.core.config import Settings
from app.db.diagnostics import safe_database_diagnostics, suppress_raw_database_logs


def _connect(
    dialect: Dialect, record: ConnectionPoolEntry, args: list[Any], params: dict[str, Any]
) -> Any:
    with safe_database_diagnostics(
        "PostgreSQL connection failed. Check service availability, network and credentials."
    ):
        return dialect.connect(*args, **params)


def build_engine(settings: Settings, *, migration: bool = False) -> Engine:
    statement_timeout = (
        settings.migration_statement_timeout_ms if migration else settings.db_statement_timeout_ms
    )
    suppress_raw_database_logs()
    engine = create_engine(
        settings.database_url.get_secret_value(),
        logging_name="wastewise",
        pool_logging_name="wastewise",
        pool_pre_ping=True,
        isolation_level="READ COMMITTED",
        hide_parameters=True,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_seconds,
            "options": f"-c statement_timeout={statement_timeout}",
        },
    )

    event.listen(engine, "do_connect", _connect)
    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
