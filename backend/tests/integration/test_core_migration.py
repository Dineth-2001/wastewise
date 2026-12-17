import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Connection, Engine, func, inspect, select, text

from app.core.config import ROOT, Settings
from app.db.base import Base
from app.db.test_safety import DatabaseTestSettings, verify_test_connection

pytestmark = pytest.mark.integration


def test_initial_migration_round_trip(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    with test_engine.connect() as connection, connection.begin() as transaction:
        verify_test_connection(connection, database_configuration, Settings())
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes.update(connection=connection, test_configuration=database_configuration)
        tables = set(Base.metadata.tables)

        def assert_head(connection: Connection) -> None:
            inspector = inspect(connection)
            assert tables <= set(inspector.get_table_names())
            assert MigrationContext.configure(connection).get_current_revision() == "0001"
            command.check(config)
            # Alembic autogenerate does not compare CHECK constraints.
            for name in tables:
                expected = {
                    str(constraint.name)
                    for constraint in Base.metadata.tables[name].constraints
                    if isinstance(constraint, CheckConstraint)
                }
                assert {
                    check["name"] for check in inspector.get_check_constraints(name)
                } == expected

        command.upgrade(config, "head")
        assert_head(connection)
        for name in sorted(tables):
            # Hold the lock through the downgrade so the preflight cannot race with inserts.
            connection.execute(text(f'LOCK TABLE "{name}" IN ACCESS EXCLUSIVE MODE'))
            assert (
                connection.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0
            )
        command.downgrade(config, "base")
        assert not tables.intersection(inspect(connection).get_table_names())
        assert MigrationContext.configure(connection).get_current_revision() is None
        command.upgrade(config, "head")
        assert_head(connection)
        transaction.rollback()
