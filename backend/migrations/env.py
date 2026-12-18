import os

from alembic import context

from app import models  # noqa: F401
from app.core.config import Settings
from app.db.base import Base
from app.db.diagnostics import safe_configuration, safe_database_diagnostics
from app.db.session import build_engine
from app.db.test_safety import DatabaseTestSettings, verify_test_connection

target_metadata = Base.metadata
test_mode = context.get_x_argument(as_dictionary=True).get("test") == "true"
if (
    os.environ.get("PYTEST_CURRENT_TEST")
    and not test_mode
    and context.config.attributes.get("test_configuration") is None
):
    raise RuntimeError("Alembic under Pytest requires guarded test configuration")


def run_migrations_offline() -> None:
    if test_mode or context.config.attributes.get("test_configuration") is not None:
        raise RuntimeError("Test migrations require a verified online connection")
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    supplied = context.config.attributes.get("connection")
    test_configuration = context.config.attributes.get("test_configuration")
    if test_mode and test_configuration is None:
        test_configuration = DatabaseTestSettings()
        development = Settings()
        engine = build_engine(test_configuration.application_settings(development))
        try:
            with engine.begin() as connection:
                verify_test_connection(connection, test_configuration, development)
                context.configure(
                    connection=connection, target_metadata=target_metadata, compare_type=True
                )
                with context.begin_transaction():
                    context.run_migrations()
        finally:
            engine.dispose()
        return
    if test_configuration is not None:
        if supplied is None:
            raise RuntimeError("Test migrations require an explicit test connection")
        verify_test_connection(supplied, test_configuration, Settings())
    if supplied is not None:
        context.configure(connection=supplied, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = build_engine(Settings(), migration=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=target_metadata, compare_type=True
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


with (
    safe_configuration("Invalid migration settings. Check the selected database configuration."),
    safe_database_diagnostics(
        "PostgreSQL migration failed. Check connectivity, privileges and the target revision."
    ),
):
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()
