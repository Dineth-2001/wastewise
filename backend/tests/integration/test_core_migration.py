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

        def assert_revision(connection: Connection, revision: str) -> None:
            inspector = inspect(connection)
            auth_tables = {"auth_sessions", "refresh_tokens"}
            expected_tables = tables if revision == "0002" else tables - auth_tables
            assert expected_tables <= set(inspector.get_table_names())
            assert MigrationContext.configure(connection).get_current_revision() == revision
            if revision == "0002":
                command.check(config)
            else:
                assert auth_tables.isdisjoint(inspector.get_table_names())
            # Alembic autogenerate does not compare CHECK constraints.
            for name in expected_tables:
                expected = {
                    str(constraint.name)
                    for constraint in Base.metadata.tables[name].constraints
                    if isinstance(constraint, CheckConstraint)
                }
                assert {
                    check["name"] for check in inspector.get_check_constraints(name)
                } == expected

        command.upgrade(config, "head")
        assert_revision(connection, "0002")
        for name in sorted(tables):
            # Hold the lock through the downgrade so the preflight cannot race with inserts.
            connection.execute(text(f'LOCK TABLE "{name}" IN ACCESS EXCLUSIVE MODE'))
            assert (
                connection.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0
            )
        command.downgrade(config, "0001")
        assert_revision(connection, "0001")
        sentinel = connection.begin_nested()
        org_id = connection.scalar(
            text(
                "INSERT INTO organizations(name,business_type,currency_code) "
                "VALUES ('Migration sentinel','other','USD') RETURNING id"
            )
        )
        command.upgrade(config, "0002")
        assert_revision(connection, "0002")
        command.downgrade(config, "0001")
        assert (
            connection.scalar(text("SELECT name FROM organizations WHERE id=:id"), {"id": org_id})
            == "Migration sentinel"
        )
        command.upgrade(config, "0002")
        assert_revision(connection, "0002")
        sentinel.rollback()
        command.downgrade(config, "base")
        assert not tables.intersection(inspect(connection).get_table_names())
        assert MigrationContext.configure(connection).get_current_revision() is None
        command.upgrade(config, "0001")
        assert_revision(connection, "0001")
        transaction.rollback()
