import logging
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pydantic import ValidationError
from pydantic_settings import SettingsError
from sqlalchemy.exc import SQLAlchemyError


class DatabaseDiagnosticError(SQLAlchemyError):
    """A database failure safe to report to an operator."""


class ConfigurationError(RuntimeError):
    """A settings failure safe to report at a process entry point."""


@contextmanager
def safe_configuration(message: str) -> Iterator[None]:
    try:
        yield
    except (ValidationError, SettingsError):
        raise ConfigurationError(message) from None


@contextmanager
def safe_database_diagnostics(message: str) -> Iterator[None]:
    try:
        yield
    except (psycopg.Error, SQLAlchemyError):
        raise DatabaseDiagnosticError(message) from None


def suppress_raw_database_logs() -> None:
    # These loggers can emit driver/server messages, SQL text or returned rows.
    for name in (
        "psycopg",
        "psycopg.transaction",
        "psycopg.waiting",
        "sqlalchemy.engine.Engine.wastewise",
        "sqlalchemy.pool.impl.QueuePool.wastewise",
    ):
        logging.getLogger(name).disabled = True
