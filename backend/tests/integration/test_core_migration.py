import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Connection, Engine, func, inspect, select, text
from sqlalchemy.orm import Session

from app.core.config import ROOT, Settings
from app.db.base import Base
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from tests.integration.test_core_schema import catalog_for

pytestmark = pytest.mark.integration

PROCUREMENT = {"suppliers", "supplier_products", "purchase_orders", "purchase_order_items"}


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
            expected_tables = tables if revision == "0003" else tables - PROCUREMENT
            if revision == "0001":
                expected_tables -= auth_tables
            assert expected_tables <= set(inspector.get_table_names())
            assert MigrationContext.configure(connection).get_current_revision() == revision
            if revision == "0003":
                command.check(config)
            if revision == "0001":
                assert auth_tables.isdisjoint(inspector.get_table_names())
            if revision in {"0001", "0002"}:
                assert PROCUREMENT.isdisjoint(inspector.get_table_names())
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
        assert_revision(connection, "0003")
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


def test_procurement_migration_round_trip(
    test_engine: Engine,
    database_configuration: DatabaseTestSettings,
) -> None:
    with test_engine.begin() as connection:
        verify_test_connection(connection, database_configuration, Settings())
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes.update(connection=connection, test_configuration=database_configuration)
        command.upgrade(config, "0003")
        for name in sorted(PROCUREMENT):
            connection.execute(text(f'LOCK TABLE "{name}" IN ACCESS EXCLUSIVE MODE'))
            assert (
                connection.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0
            )
        command.downgrade(config, "0002")
        assert MigrationContext.configure(connection).get_current_revision() == "0002"
        with Session(connection, join_transaction_mode="create_savepoint") as db:
            catalogue = catalog_for(db)
            listing_id, org_id, user_id = (
                catalogue.listing.id,
                catalogue.organization.id,
                catalogue.user.id,
            )
            db.commit()
        session_id = connection.execute(
            text(
                "INSERT INTO auth_sessions(user_id, expires_at) "
                "VALUES (:user, now() + interval '1 day') RETURNING id"
            ),
            {"user": user_id},
        ).scalar_one()
        token_id = connection.execute(
            text(
                "INSERT INTO refresh_tokens(session_id, token_hash, expires_at) "
                "VALUES (:sid, decode(repeat('a0', 32), 'hex'), now() + interval '1 day') "
                "RETURNING id"
            ),
            {"sid": session_id},
        ).scalar_one()

        def assert_data() -> None:
            for name, row_id in (
                ("organizations", org_id),
                ("users", user_id),
                ("store_products", listing_id),
                ("auth_sessions", session_id),
                ("refresh_tokens", token_id),
            ):
                row = Base.metadata.tables[name]
                assert connection.scalar(select(row.c.id).where(row.c.id == row_id)) == row_id

        def assert_schema(installed: bool) -> None:
            inspector = inspect(connection)
            actual = set(inspector.get_table_names()) - {"alembic_version"}
            assert actual == set(Base.metadata.tables) - (set() if installed else PROCUREMENT)
            names = {key["name"] for key in inspector.get_unique_constraints("store_products")}
            assert ("uq_store_products_procurement_scope" in names) is installed
            if installed:
                for name in PROCUREMENT:
                    model = Base.metadata.tables[name]
                    assert {
                        x["name"]
                        for x in inspector.get_indexes(name)
                        if not x.get("duplicates_constraint")
                    } == {i.name for i in model.indexes}
                    assert {x["name"] for x in inspector.get_check_constraints(name)} == {
                        str(c.name) for c in model.constraints if isinstance(c, CheckConstraint)
                    }
                    expected_fks = {
                        (
                            str(fk.name),
                            tuple(fk.column_keys),
                            tuple(e.column.name for e in fk.elements),
                        )
                        for fk in model.foreign_key_constraints
                    }
                    assert {
                        (
                            str(fk["name"]),
                            tuple(fk["constrained_columns"]),
                            tuple(fk["referred_columns"] or ()),
                        )
                        for fk in inspector.get_foreign_keys(name)
                    } == expected_fks
                command.check(config)

        assert_schema(False)
        command.upgrade(config, "0003")
        assert_schema(True)
        assert_data()
        command.downgrade(config, "0002")
        assert_schema(False)
        assert_data()
        command.upgrade(config, "0003")
        assert_schema(True)
        assert_data()
        connection.rollback()
