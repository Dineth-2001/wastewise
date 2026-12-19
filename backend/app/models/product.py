from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_categories_organization_name"),
        UniqueConstraint("organization_id", "id", name="uq_categories_organization_id_pair"),
        CheckConstraint("btrim(name) <> ''", name="name_nonblank"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("organization_id", "sku", name="uq_products_organization_sku"),
        UniqueConstraint("organization_id", "id", name="uq_products_organization_id_pair"),
        ForeignKeyConstraint(
            ["organization_id", "category_id"],
            ["categories.organization_id", "categories.id"],
            name="fk_products_organization_category",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("btrim(name) <> ''", name="name_nonblank"),
        CheckConstraint(
            "sku = upper(btrim(sku)) AND sku !~ '^[[:space:]]|[[:space:]]$' AND sku <> ''",
            name="sku_canonical",
        ),
        CheckConstraint(
            "unit_of_measure IN ('each', 'kg', 'g', 'l', 'ml', 'pack', 'box')",
            name="unit_of_measure",
        ),
        CheckConstraint("default_shelf_life_days > 0", name="positive_shelf_life"),
        Index("ix_products_organization_category", "organization_id", "category_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    category_id: Mapped[UUID]
    sku: Mapped[str] = mapped_column(String(50))
    barcode: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    unit_of_measure: Mapped[str] = mapped_column(String(30))
    is_perishable: Mapped[bool]
    default_shelf_life_days: Mapped[int | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class StoreProduct(Base):
    __tablename__ = "store_products"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "store_id", "id", name="uq_store_products_inventory_scope"
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "product_id",
            "id",
            name="uq_store_products_procurement_scope",
        ),
        UniqueConstraint("store_id", "product_id", name="uq_store_products_store_product"),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            name="fk_store_products_organization_store",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "product_id"],
            ["products.organization_id", "products.id"],
            name="fk_store_products_organization_product",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        # PostgreSQL sorts numeric NaN above Infinity, so this excludes both.
        CheckConstraint(
            "selling_price >= 0 AND selling_price < 'Infinity'::numeric", name="selling_price"
        ),
        CheckConstraint(
            "reorder_point >= 0 AND reorder_point < 'Infinity'::numeric", name="reorder_point"
        ),
        CheckConstraint(
            "safety_stock >= 0 AND safety_stock < 'Infinity'::numeric", name="safety_stock"
        ),
        CheckConstraint("max_stock >= 0 AND max_stock < 'Infinity'::numeric", name="max_stock"),
        CheckConstraint(
            "max_stock >= reorder_point AND max_stock >= safety_stock", name="max_stock_thresholds"
        ),
        Index("ix_store_products_organization_product", "organization_id", "product_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    store_id: Mapped[UUID]
    product_id: Mapped[UUID]
    organization_id: Mapped[UUID]
    selling_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    reorder_point: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    safety_stock: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    max_stock: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
