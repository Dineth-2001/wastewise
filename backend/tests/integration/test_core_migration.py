from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Connection, Engine, MetaData, func, inspect, select, text
from sqlalchemy.orm import Session

from app.core.config import ROOT, Settings
from app.db.base import Base
from app.db.test_safety import DatabaseTestSettings, verify_test_connection
from app.models import AuthSession, PurchaseOrder, PurchaseOrderItem, Supplier, SupplierProduct
from tests.integration.test_core_schema import catalog_for

pytestmark = pytest.mark.integration

PROCUREMENT = {"suppliers", "supplier_products", "purchase_orders", "purchase_order_items"}
INVENTORY = {"inventory_receipts", "inventory_batches", "inventory_movements"}
OPERATIONS = {"inventory_batch_status_events", "inventory_batch_lifecycle_requests"}
SALES = {"sales", "sale_items", "sale_allocations"}
WASTE = {"waste_records"}
RECEIVING_KEY = "uq_purchase_order_items_receiving_scope"


def lock_empty(connection: Connection, names: set[str]) -> None:
    for name in sorted(names):
        connection.execute(text(f'LOCK TABLE "{name}" IN ACCESS EXCLUSIVE MODE'))
        assert connection.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0


def compare_revision_0003(connection: Connection) -> None:
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        if table.name not in INVENTORY | OPERATIONS | SALES | WASTE:
            table.to_metadata(metadata)
    for table_name, constraint_name in (
        ("purchase_order_items", RECEIVING_KEY),
        ("purchase_orders", "uq_purchase_orders_receipt_currency"),
        ("store_products", "uq_store_products_inventory_scope"),
    ):
        table = metadata.tables[table_name]
        constraint = next(value for value in table.constraints if value.name == constraint_name)
        table.constraints.remove(constraint)
    assert (
        compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}), metadata
        )
        == []
    )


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
            expected_tables = (
                tables if revision == "0007" else tables - INVENTORY - OPERATIONS - SALES - WASTE
            )
            if revision in {"0001", "0002"}:
                expected_tables -= PROCUREMENT
            if revision == "0001":
                expected_tables -= auth_tables
            assert expected_tables <= set(inspector.get_table_names())
            assert MigrationContext.configure(connection).get_current_revision() == revision
            if revision == "0007":
                command.check(config)
            else:
                assert INVENTORY.isdisjoint(inspector.get_table_names())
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
        assert_revision(connection, "0007")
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
        command.upgrade(config, "head")
        lock_empty(connection, INVENTORY)
        command.downgrade(config, "0003")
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
            assert actual == set(Base.metadata.tables) - INVENTORY - OPERATIONS - SALES - WASTE - (
                set() if installed else PROCUREMENT
            )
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
                compare_revision_0003(connection)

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


def test_inventory_migration_round_trip(
    test_engine: Engine,
    database_configuration: DatabaseTestSettings,
) -> None:
    with test_engine.begin() as connection:
        verify_test_connection(connection, database_configuration, Settings())
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes.update(connection=connection, test_configuration=database_configuration)
        command.upgrade(config, "head")
        lock_empty(connection, INVENTORY)
        command.downgrade(config, "0003")
        with Session(connection, join_transaction_mode="create_savepoint") as db:
            catalog = catalog_for(db)
            supplier = Supplier(organization_id=catalog.organization.id, name="Inventory sentinel")
            session = AuthSession(
                user_id=catalog.user.id,
                expires_at=datetime(2099, 1, 1, tzinfo=UTC),
            )
            db.add_all([supplier, session])
            db.flush()
            terms = SupplierProduct(
                organization_id=catalog.organization.id,
                supplier_id=supplier.id,
                product_id=catalog.product.id,
                unit_cost=Decimal("12.3456"),
                order_multiple=Decimal("1"),
                minimum_order_quantity=Decimal("1"),
                lead_time_days=2,
            )
            order = PurchaseOrder(
                organization_id=catalog.organization.id,
                store_id=catalog.store.id,
                supplier_id=supplier.id,
                created_by=catalog.user.id,
                status="ordered",
                order_number=f"PO-{uuid4().hex.upper()}",
                currency_code="LKR",
                ordered_at=datetime(2098, 1, 1, tzinfo=UTC),
            )
            db.add_all([terms, order])
            db.flush()
            item = PurchaseOrderItem(
                organization_id=order.organization_id,
                store_id=order.store_id,
                supplier_id=supplier.id,
                product_id=catalog.product.id,
                store_product_id=catalog.listing.id,
                purchase_order_id=order.id,
                ordered_quantity=Decimal("2"),
                unit_cost=terms.unit_cost,
                minimum_order_quantity_snapshot=Decimal("1"),
                order_multiple_snapshot=Decimal("1"),
                lead_time_days_snapshot=2,
            )
            db.add(item)
            db.flush()
            sentinels = {
                "organizations": catalog.organization.id,
                "auth_sessions": session.id,
                "store_products": catalog.listing.id,
                "purchase_orders": order.id,
                "purchase_order_items": item.id,
            }
            db.commit()

        def verify(installed: bool) -> None:
            inspector = inspect(connection)
            actual = set(inspector.get_table_names()) - {"alembic_version"}
            assert actual == set(Base.metadata.tables) - OPERATIONS - SALES - WASTE - (
                set() if installed else INVENTORY
            )
            assert MigrationContext.configure(connection).get_current_revision() == (
                "0004" if installed else "0003"
            )
            support = {
                key["name"] for key in inspector.get_unique_constraints("purchase_order_items")
            }
            assert (RECEIVING_KEY in support) is installed
            for name, row_id in sentinels.items():
                table = Base.metadata.tables[name]
                assert connection.scalar(select(table.c.id).where(table.c.id == row_id)) == row_id
            item_table = Base.metadata.tables["purchase_order_items"]
            assert connection.scalar(
                select(item_table.c.unit_cost).where(
                    item_table.c.id == sentinels["purchase_order_items"],
                )
            ) == Decimal("12.3456")
            if installed:
                for name in INVENTORY:
                    model = Base.metadata.tables[name]
                    indexes = {i.name for i in model.indexes} - {
                        "ix_inventory_batches_fefo",
                        "uq_inventory_movements_adjustment_key",
                        "uq_inventory_movements_sale_allocation",
                        "uq_inventory_movements_waste_record",
                    }
                    assert {
                        index["name"]
                        for index in inspector.get_indexes(name)
                        if not index.get("duplicates_constraint")
                    } == indexes
                    checks = {
                        str(c.name) for c in model.constraints if isinstance(c, CheckConstraint)
                    }
                    checks -= {
                        "ck_inventory_receipts_source",
                        "ck_inventory_receipts_currency",
                        "ck_inventory_batches_source",
                        "ck_inventory_movements_adjustment_fields",
                        "ck_inventory_movements_sale_allocation",
                        "ck_inventory_movements_waste_record",
                    }
                    checks |= {
                        "inventory_receipts": {"ck_inventory_receipts_order_status_after"},
                        "inventory_batches": set(),
                        "inventory_movements": {"ck_inventory_movements_type"},
                    }[name]
                    assert {
                        check["name"] for check in inspector.get_check_constraints(name)
                    } == checks
                    expected_fks = {
                        (
                            str(fk.name),
                            tuple(fk.column_keys),
                            tuple(e.column.name for e in fk.elements),
                            fk.ondelete,
                            fk.onupdate,
                        )
                        for fk in model.foreign_key_constraints
                        if fk.name
                        not in {
                            "fk_inventory_receipts_store",
                            "fk_inventory_batches_listing",
                            "fk_inventory_batches_source_receipt",
                            "fk_inventory_receipts_order",
                            "fk_inventory_movements_sale_allocation",
                            "fk_inventory_movements_waste_record",
                        }
                    }
                    if name == "inventory_receipts":
                        expected_fks.add(
                            (
                                "fk_inventory_receipts_order",
                                ("organization_id", "store_id", "supplier_id", "purchase_order_id"),
                                ("organization_id", "store_id", "supplier_id", "id"),
                                "RESTRICT",
                                "RESTRICT",
                            )
                        )
                    assert {
                        (
                            str(fk["name"]),
                            tuple(fk["constrained_columns"]),
                            tuple(fk["referred_columns"] or ()),
                            fk["options"].get("ondelete"),
                            fk["options"].get("onupdate"),
                        )
                        for fk in inspector.get_foreign_keys(name)
                    } == expected_fks
            else:
                compare_revision_0003(connection)

        verify(False)
        command.upgrade(config, "0004")
        verify(True)
        command.downgrade(config, "0003")
        verify(False)
        command.upgrade(config, "0004")
        verify(True)
        connection.rollback()
