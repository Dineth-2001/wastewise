"""Add transactional sales and allocation-linked movements.

Revision ID: 0006
Revises: 0005
"""

import psycopg
from alembic import op
from sqlalchemy.exc import DBAPIError

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = (
    """
    ALTER TABLE inventory_batches ADD CONSTRAINT uq_inventory_batches_sale_scope UNIQUE
        (organization_id, store_id, store_product_id, id)
    """,
    """
    CREATE TABLE sales (
        recorded_by UUID NOT NULL,
        transaction_number VARCHAR(36) NOT NULL,
        external_reference VARCHAR(100),
        currency_code CHAR(3) NOT NULL,
        sold_at TIMESTAMP WITH TIME ZONE NOT NULL,
        idempotency_key VARCHAR(128) COLLATE "C" NOT NULL,
        request_fingerprint BYTEA NOT NULL,
        fingerprint_version SMALLINT NOT NULL,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_sales PRIMARY KEY (id),
        CONSTRAINT uq_sales_scope UNIQUE (organization_id, store_id, id),
        CONSTRAINT uq_sales_number UNIQUE (organization_id, store_id, transaction_number),
        CONSTRAINT uq_sales_idempotency UNIQUE (organization_id, store_id, recorded_by,
        idempotency_key),
        CONSTRAINT fk_sales_store FOREIGN KEY(organization_id, store_id) REFERENCES stores
        (organization_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT ck_sales_number CHECK (transaction_number = 'SAL-' || upper(replace(id::text,
        '-', ''))),
        CONSTRAINT ck_sales_reference CHECK (external_reference IS NULL OR (external_reference =
        btrim(external_reference) AND external_reference <> '')),
        CONSTRAINT ck_sales_currency CHECK (currency_code COLLATE "C" ~ '^[A-Z]{3}$'),
        CONSTRAINT ck_sales_timestamps CHECK (isfinite(sold_at) AND isfinite(created_at)),
        CONSTRAINT ck_sales_key CHECK (idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'),
        CONSTRAINT ck_sales_fingerprint CHECK (octet_length(request_fingerprint) = 32 AND
        fingerprint_version > 0),
        CONSTRAINT fk_sales_actor FOREIGN KEY(recorded_by) REFERENCES users (id) ON DELETE RESTRICT
        ON UPDATE RESTRICT
    )
    """,
    """
    CREATE INDEX ix_sales_actor ON sales (recorded_by)
    """,
    """
    CREATE INDEX ix_sales_scope_actor_sold ON sales (organization_id, store_id, recorded_by, sold_at
        DESC, id)
    """,
    """
    CREATE INDEX ix_sales_scope_sold ON sales (organization_id, store_id, sold_at DESC, id)
    """,
    """
    CREATE TABLE sale_items (
        sale_id UUID NOT NULL,
        store_product_id UUID NOT NULL,
        quantity NUMERIC NOT NULL,
        unit_list_price NUMERIC NOT NULL,
        unit_selling_price NUMERIC NOT NULL,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_sale_items PRIMARY KEY (id),
        CONSTRAINT uq_sale_items_scope UNIQUE (organization_id, store_id, store_product_id, id),
        CONSTRAINT uq_sale_items_listing UNIQUE (sale_id, store_product_id),
        CONSTRAINT fk_sale_items_sale FOREIGN KEY(organization_id, store_id, sale_id) REFERENCES
        sales (organization_id, store_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT fk_sale_items_listing FOREIGN KEY(organization_id, store_id, store_product_id)
        REFERENCES store_products (organization_id, store_id, id) ON DELETE RESTRICT ON UPDATE
        RESTRICT,
        CONSTRAINT ck_sale_items_quantity CHECK (quantity > 0 AND quantity <= 99999999999.999 AND
        scale(quantity) <= 3),
        CONSTRAINT ck_sale_items_list_price CHECK (unit_list_price >= 0 AND unit_list_price <=
        9999999999.9999 AND scale(unit_list_price) <= 4),
        CONSTRAINT ck_sale_items_selling_price CHECK (unit_selling_price >= 0 AND unit_selling_price
        <= 9999999999.9999 AND scale(unit_selling_price) <= 4 AND unit_selling_price <=
        unit_list_price)
    )
    """,
    """
    CREATE INDEX ix_sale_items_listing_sales ON sale_items (organization_id, store_id,
        store_product_id, sale_id)
    """,
    """
    CREATE TABLE sale_allocations (
        sale_item_id UUID NOT NULL,
        store_product_id UUID NOT NULL,
        batch_id UUID NOT NULL,
        allocation_sequence SMALLINT NOT NULL,
        quantity NUMERIC NOT NULL,
        ledger_delta NUMERIC(14, 3) GENERATED ALWAYS AS (-quantity) STORED NOT NULL,
        unit_acquisition_cost NUMERIC NOT NULL,
        acquisition_currency_code CHAR(3) NOT NULL,
        acquisition_cost_origin VARCHAR(24) NOT NULL,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_sale_allocations PRIMARY KEY (id),
        CONSTRAINT uq_sale_allocations_item_batch UNIQUE (sale_item_id, batch_id),
        CONSTRAINT uq_sale_allocations_sequence UNIQUE (sale_item_id, allocation_sequence),
        CONSTRAINT uq_sale_allocations_movement UNIQUE (organization_id, store_id, batch_id, id,
        ledger_delta),
        CONSTRAINT fk_sale_allocations_item FOREIGN KEY(organization_id, store_id, store_product_id,
        sale_item_id) REFERENCES sale_items (organization_id, store_id, store_product_id, id) ON
        DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT fk_sale_allocations_batch FOREIGN KEY(organization_id, store_id,
        store_product_id, batch_id) REFERENCES inventory_batches (organization_id, store_id,
        store_product_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT ck_sale_allocations_quantity CHECK (quantity > 0 AND quantity <= 99999999999.999
        AND scale(quantity) <= 3),
        CONSTRAINT ck_sale_allocations_sequence CHECK (allocation_sequence BETWEEN 1 AND 200),
        CONSTRAINT ck_sale_allocations_cost CHECK (unit_acquisition_cost >= 0 AND
        unit_acquisition_cost <= 9999999999.9999 AND scale(unit_acquisition_cost) <= 4),
        CONSTRAINT ck_sale_allocations_currency CHECK (acquisition_currency_code COLLATE "C" ~
        '^[A-Z]{3}$'),
        CONSTRAINT ck_sale_allocations_cost_origin CHECK (acquisition_cost_origin IN
        ('purchase_order', 'documented', 'estimated'))
    )
    """,
    """
    CREATE INDEX ix_sale_allocations_batch ON sale_allocations (organization_id, store_id,
        store_product_id, batch_id)
    """,
    """
    ALTER TABLE inventory_movements ADD COLUMN sale_allocation_id uuid,
        DROP CONSTRAINT ck_inventory_movements_delta,
        DROP CONSTRAINT ck_inventory_movements_adjustment_fields
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT fk_inventory_movements_sale_allocation FOREIGN
        KEY(organization_id, store_id, batch_id, sale_allocation_id, quantity_delta) REFERENCES
        sale_allocations (organization_id, store_id, batch_id, id, ledger_delta) ON DELETE RESTRICT
        ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_sale_allocation CHECK
        ((movement_type = 'SALE' AND sale_allocation_id IS NOT NULL) OR (movement_type <> 'SALE' AND
        sale_allocation_id IS NULL))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_delta CHECK
        (quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric AND
        ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) OR (movement_type IN
        ('ADJUSTMENT_OUT', 'SALE') AND quantity_delta < 0)))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_adjustment_fields CHECK
        ((movement_type IN ('RECEIVE', 'SALE') AND reason IS NULL AND quantity_before IS NULL AND
        quantity_after IS NULL AND status_after IS NULL AND idempotency_key IS NULL AND
        request_fingerprint IS NULL AND fingerprint_version IS NULL) OR (movement_type IN
        ('ADJUSTMENT_IN', 'ADJUSTMENT_OUT') AND reason IS NOT NULL AND reason IN
        ('stock_count_correction', 'data_entry_error', 'unexplained_discrepancy', 'other') AND
        quantity_before IS NOT NULL AND quantity_before >= 0 AND quantity_before <
        'Infinity'::numeric AND quantity_after IS NOT NULL AND quantity_after >= 0 AND
        quantity_after < 'Infinity'::numeric AND quantity_after = quantity_before + quantity_delta
        AND status_after IS NOT NULL AND ((status_after = 'closed' AND quantity_after = 0) OR
        (status_after IN ('available', 'quarantined') AND quantity_after > 0)) AND notes IS NOT NULL
        AND idempotency_key IS NOT NULL AND idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$' AND
        request_fingerprint IS NOT NULL AND fingerprint_version IS NOT NULL AND
        octet_length(request_fingerprint) = 32 AND fingerprint_version > 0))
    """,
    """
    CREATE UNIQUE INDEX uq_inventory_movements_sale_allocation ON inventory_movements
        (sale_allocation_id) WHERE sale_allocation_id IS NOT NULL
    """,
)

DOWNGRADE = (
    """
    DROP INDEX uq_inventory_movements_sale_allocation
    """,
    """
    ALTER TABLE inventory_movements DROP CONSTRAINT fk_inventory_movements_sale_allocation,
        DROP CONSTRAINT ck_inventory_movements_sale_allocation,
        DROP CONSTRAINT ck_inventory_movements_delta,
        DROP CONSTRAINT ck_inventory_movements_adjustment_fields, DROP COLUMN sale_allocation_id
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_delta CHECK
            (quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric AND
            ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) OR
        (movement_type =
            'ADJUSTMENT_OUT' AND quantity_delta < 0)))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_adjustment_fields CHECK
            ((movement_type = 'RECEIVE' AND reason IS NULL AND quantity_before IS NULL AND
            quantity_after IS NULL AND status_after IS NULL AND idempotency_key IS NULL AND
            request_fingerprint IS NULL AND fingerprint_version IS NULL) OR (movement_type IN
            ('ADJUSTMENT_IN', 'ADJUSTMENT_OUT') AND reason IS NOT NULL AND reason IN
            ('stock_count_correction', 'data_entry_error', 'unexplained_discrepancy', 'other') AND
            quantity_before IS NOT NULL AND quantity_before >= 0 AND quantity_before <
            'Infinity'::numeric AND quantity_after IS NOT NULL AND quantity_after >= 0 AND
            quantity_after < 'Infinity'::numeric AND quantity_after = quantity_before +
        quantity_delta
            AND status_after IS NOT NULL AND ((status_after = 'closed' AND quantity_after = 0) OR
            (status_after IN ('available', 'quarantined') AND quantity_after > 0)) AND notes IS NOT
        NULL
            AND idempotency_key IS NOT NULL AND idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$' AND
            request_fingerprint IS NOT NULL AND fingerprint_version IS NOT NULL AND
            octet_length(request_fingerprint) = 32 AND fingerprint_version > 0))
    """,
    """
    DROP TABLE sale_allocations
    """,
    """
    DROP TABLE sale_items
    """,
    """
    DROP TABLE sales
    """,
    """
    ALTER TABLE inventory_batches DROP CONSTRAINT uq_inventory_batches_sale_scope
    """,
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("""
        LOCK TABLE inventory_batches, inventory_movements, sales, sale_items, sale_allocations
        IN ACCESS EXCLUSIVE MODE
    """)
    try:
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM sales)
                    OR EXISTS (SELECT 1 FROM sale_items)
                    OR EXISTS (SELECT 1 FROM sale_allocations)
                    OR EXISTS (SELECT 1 FROM inventory_movements WHERE movement_type = 'SALE')
                THEN
                    RAISE EXCEPTION 'Incompatible sales history'
                        USING CONSTRAINT = 'sales_0005_representability';
                END IF;
            END
            $$
        """)
    except DBAPIError as error:
        if (
            isinstance(error.orig, psycopg.Error)
            and error.orig.sqlstate == "P0001"
            and error.orig.diag.constraint_name == "sales_0005_representability"
        ):
            raise RuntimeError("Sales history cannot be represented by revision 0005") from None
        raise
    for statement in DOWNGRADE:
        op.execute(statement)
