from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.config import ROOT
from app.db.test_safety import DatabaseTestSettings
from app.models import (
    Category,
    Organization,
    OrganizationMembership,
    Product,
    Store,
    StoreMembership,
    StoreProduct,
    User,
)

pytestmark = pytest.mark.integration


@dataclass
class Catalog:
    organization: Organization
    store: Store
    user: User
    category: Category
    product: Product
    listing: StoreProduct


def store_for(organization: Organization) -> Store:
    return Store(organization_id=organization.id, name="Central", code="CENTRAL", timezone="UTC")


def product_for(organization: Organization, category: Category) -> Product:
    return Product(
        organization_id=organization.id,
        category_id=category.id,
        sku="MILK",
        name="Milk",
        is_perishable=True,
        default_shelf_life_days=5,
        unit_of_measure="l",
    )


def listing_for(organization: Organization, store: Store, product: Product) -> StoreProduct:
    return StoreProduct(
        organization_id=organization.id,
        store_id=store.id,
        product_id=product.id,
        selling_price=Decimal("4.1250"),
        reorder_point=Decimal("3.125"),
        safety_stock=Decimal("2"),
        max_stock=Decimal("8"),
    )


def catalog_for(session: Session) -> Catalog:
    organization = Organization(name="Market", business_type="supermarket", currency_code="LKR")
    user = User(
        full_name="Test User", email=f"{uuid4()}@example.test", password_hash="test-placeholder"
    )
    session.add_all([organization, user])
    session.flush()
    store = store_for(organization)
    category = Category(organization_id=organization.id, name="Dairy")
    session.add_all([store, category])
    session.flush()
    product = product_for(organization, category)
    session.add(product)
    session.flush()
    listing = listing_for(organization, store, product)
    session.add_all(
        [
            listing,
            OrganizationMembership(organization_id=organization.id, user_id=user.id, role="member"),
        ]
    )
    session.flush()
    session.add(
        StoreMembership(
            organization_id=organization.id,
            store_id=store.id,
            user_id=user.id,
            role="inventory_staff",
        )
    )
    session.flush()
    return Catalog(organization, store, user, category, product, listing)


@pytest.fixture
def session(test_engine: Engine, database_configuration: DatabaseTestSettings) -> Iterator[Session]:
    with test_engine.connect() as connection, connection.begin() as transaction:
        config = Config(str(ROOT / "backend/alembic.ini"))
        config.attributes.update(connection=connection, test_configuration=database_configuration)
        command.upgrade(config, "head")
        with Session(bind=connection) as session:
            yield session
        transaction.rollback()


def test_valid_catalog_and_memberships(session: Session) -> None:
    first, second = catalog_for(session), catalog_for(session)
    assert first.store.code == second.store.code
    assert first.product.sku == second.product.sku
    session.refresh(first.listing)
    assert first.listing.selling_price == Decimal("4.1250")
    assert first.listing.reorder_point == Decimal("3.125")
    assert first.listing.created_at.utcoffset() is not None
    member = session.get(OrganizationMembership, (first.organization.id, first.user.id))
    store_member = session.get(StoreMembership, (first.store.id, first.user.id))
    assert member is not None and member.role == "member"
    assert store_member is not None and store_member.role == "inventory_staff"
    first.category.is_active = False
    session.flush()
    assert first.product.category_id == first.category.id


@pytest.mark.parametrize(
    "duplicate",
    [
        "store",
        "product",
        "email",
        "organization_membership",
        "store_membership",
        "listing",
        "category",
    ],
)
def test_duplicates_are_rejected(session: Session, duplicate: str) -> None:
    row = catalog_for(session)
    records = {
        "store": store_for(row.organization),
        "product": product_for(row.organization, row.category),
        "email": User(
            full_name="Duplicate", email=row.user.email, password_hash="test-placeholder"
        ),
        "organization_membership": OrganizationMembership(
            organization_id=row.organization.id,
            user_id=row.user.id,
            role="analyst",
        ),
        "store_membership": StoreMembership(
            organization_id=row.organization.id,
            store_id=row.store.id,
            user_id=row.user.id,
            role="analyst",
        ),
        "listing": listing_for(row.organization, row.store, row.product),
        "category": Category(organization_id=row.organization.id, name=row.category.name),
    }
    session.expunge_all()
    with pytest.raises(IntegrityError) as failure, session.begin_nested():
        session.add(records[duplicate])
        session.flush()
    assert getattr(failure.value.orig, "sqlstate", None) == "23505"
    assert (
        session.scalar(select(func.count()).select_from(User).where(User.email == row.user.email))
        == 1
    )


@pytest.mark.parametrize(
    "case",
    [
        "missing_organization",
        "category",
        "store_product",
        "product_store",
        "membership",
        "membership_store",
    ],
)
def test_invalid_relationships(session: Session, case: str) -> None:
    first, second = catalog_for(session), catalog_for(session)
    product = product_for(first.organization, second.category)
    product.sku = "CROSS-TENANT"
    records = {
        "missing_organization": Store(organization_id=uuid4(), name="X", code="X", timezone="UTC"),
        "category": product,
        "store_product": listing_for(first.organization, first.store, second.product),
        "product_store": listing_for(first.organization, second.store, first.product),
        "membership": StoreMembership(
            organization_id=first.organization.id,
            store_id=first.store.id,
            user_id=second.user.id,
            role="analyst",
        ),
        "membership_store": StoreMembership(
            organization_id=first.organization.id,
            store_id=second.store.id,
            user_id=first.user.id,
            role="analyst",
        ),
    }
    with pytest.raises(IntegrityError) as failure, session.begin_nested():
        session.add(records[case])
        session.flush()
    assert getattr(failure.value.orig, "sqlstate", None) == "23503"


@pytest.mark.parametrize(
    ("record", "field", "value"),
    [
        ("organization", "business_type", "unapproved"),
        ("organization", "currency_code", "usd"),
        ("store", "code", "central"),
        ("store", "code", " CENTRAL"),
        ("store", "code", "CENTRAL\t"),
        ("user", "email", "Upper@example.test"),
        ("user", "email", "space @example.test"),
        ("product", "sku", "milk"),
        ("product", "sku", "MILK "),
        ("product", "unit_of_measure", "liters"),
        ("product", "default_shelf_life_days", 0),
        ("product", "default_shelf_life_days", -1),
        ("listing", "selling_price", Decimal("-0.001")),
        ("listing", "reorder_point", Decimal("-1")),
        ("listing", "safety_stock", Decimal("-1")),
        ("listing", "max_stock", Decimal("-1")),
        ("listing", "max_stock", Decimal("2")),
        ("listing", "safety_stock", Decimal("9")),
        *[
            ("listing", column, Decimal(value))
            for column in ("selling_price", "reorder_point", "safety_stock", "max_stock")
            for value in ("NaN", "Infinity", "-Infinity")
        ],
    ],
)
def test_check_constraints(session: Session, record: str, field: str, value: object) -> None:
    row = catalog_for(session)
    with pytest.raises(DBAPIError) as failure, session.begin_nested():
        setattr(getattr(row, record), field, value)
        session.flush()
    # PostgreSQL rejects infinity at NUMERIC precision coercion before the CHECK.
    assert getattr(failure.value.orig, "sqlstate", None) in {"23514", "22003"}


def test_scope_specific_roles_and_required_fields(session: Session) -> None:
    row = catalog_for(session)
    statements = [
        (
            update(OrganizationMembership)
            .where(OrganizationMembership.user_id == row.user.id)
            .values(role="inventory_staff"),
            "23514",
        ),
        (
            update(StoreMembership)
            .where(StoreMembership.user_id == row.user.id)
            .values(role="organization_admin"),
            "23514",
        ),
        (update(Product).where(Product.id == row.product.id).values(name=None), "23502"),
        (
            update(StoreProduct)
            .where(StoreProduct.id == row.listing.id)
            .values(organization_id=None),
            "23502",
        ),
    ]
    for statement, sqlstate in statements:
        with pytest.raises(IntegrityError) as failure, session.begin_nested():
            session.execute(statement)
        assert getattr(failure.value.orig, "sqlstate", None) == sqlstate


def test_referenced_rows_cannot_be_deleted_or_moved(session: Session) -> None:
    row, other = catalog_for(session), catalog_for(session)
    statements = [
        delete(Organization).where(Organization.id == row.organization.id),
        delete(Store).where(Store.id == row.store.id),
        delete(User).where(User.id == row.user.id),
        delete(Category).where(Category.id == row.category.id),
        delete(Product).where(Product.id == row.product.id),
        delete(OrganizationMembership).where(OrganizationMembership.user_id == row.user.id),
        update(Store)
        .where(Store.id == row.store.id)
        .values(organization_id=other.organization.id, code="MOVED"),
    ]
    for statement in statements:
        with pytest.raises(IntegrityError) as failure, session.begin_nested():
            session.execute(statement)
        assert getattr(failure.value.orig, "sqlstate", None) == "23503"


def test_transaction_rollback_leaves_no_catalog_rows(
    test_engine: Engine, database_configuration: DatabaseTestSettings
) -> None:
    config = Config(str(ROOT / "backend/alembic.ini"))
    config.attributes["test_configuration"] = database_configuration
    with test_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with Session(test_engine) as session:
        organization_id = catalog_for(session).organization.id
        assert session.get(Organization, organization_id) is not None
        session.rollback()
    with Session(test_engine) as fresh:
        assert fresh.get(Organization, organization_id) is None
