"""Add receipt sources and operational inventory records.

Revision ID: 0005
Revises: 0004
"""

import psycopg
from alembic import op
from sqlalchemy.exc import DBAPIError

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UPGRADE = (
    """
    ALTER TABLE inventory_receipts
        ADD COLUMN source_type varchar(24),
        ADD COLUMN currency_code char(3)
    """,
    """
    UPDATE inventory_receipts r SET source_type = 'purchase_order', currency_code = p.currency_code
    FROM purchase_orders p WHERE (p.organization_id, p.store_id, p.supplier_id, p.id) =
        (r.organization_id, r.store_id, r.supplier_id, r.purchase_order_id)
    """,
    """
    ALTER TABLE inventory_batches
        ADD COLUMN source_type varchar(24),
        ADD COLUMN acquisition_cost_origin varchar(24)
    """,
    """
    UPDATE inventory_batches
    SET source_type = 'purchase_order', acquisition_cost_origin = 'purchase_order'
    """,
    """
    ALTER TABLE inventory_receipts
        ALTER COLUMN source_type SET NOT NULL,
        ALTER COLUMN currency_code SET NOT NULL,
        ALTER COLUMN purchase_order_id DROP NOT NULL,
        ALTER COLUMN supplier_id DROP NOT NULL,
        ALTER COLUMN order_status_after DROP NOT NULL,
        DROP CONSTRAINT fk_inventory_receipts_order,
        DROP CONSTRAINT ck_inventory_receipts_order_status_after,
        DROP CONSTRAINT uq_inventory_receipts_idempotency
    """,
    """
    ALTER TABLE inventory_batches
        ALTER COLUMN source_type SET NOT NULL,
        ALTER COLUMN acquisition_cost_origin SET NOT NULL,
        ALTER COLUMN purchase_order_id DROP NOT NULL,
        ALTER COLUMN purchase_order_item_id DROP NOT NULL
    """,
    """
    ALTER TABLE purchase_orders ADD CONSTRAINT uq_purchase_orders_receipt_currency UNIQUE
        (organization_id, store_id, supplier_id, id, currency_code)
    """,
    """
    ALTER TABLE store_products ADD CONSTRAINT uq_store_products_inventory_scope UNIQUE
        (organization_id, store_id, id)
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT uq_inventory_receipts_source_scope UNIQUE
        (organization_id, store_id, source_type, id)
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT uq_inventory_receipts_idempotency UNIQUE
        (organization_id, store_id, received_by, source_type, idempotency_key)
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT fk_inventory_receipts_store FOREIGN
        KEY(organization_id, store_id) REFERENCES stores (organization_id, id) ON DELETE RESTRICT ON
        UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT fk_inventory_receipts_order FOREIGN
        KEY(organization_id, store_id, supplier_id, purchase_order_id, currency_code) REFERENCES
        purchase_orders (organization_id, store_id, supplier_id, id, currency_code) ON DELETE
        RESTRICT ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT ck_inventory_receipts_source CHECK ((source_type =
        'purchase_order' AND purchase_order_id IS NOT NULL AND supplier_id IS NOT NULL AND
        order_status_after IS NOT NULL AND order_status_after IN ('partially_received', 'received'))
        OR (source_type = 'opening_stock' AND purchase_order_id IS NULL AND supplier_id IS NULL AND
        order_status_after IS NULL AND notes IS NOT NULL))
    """,
    """
    ALTER TABLE inventory_receipts ADD CONSTRAINT ck_inventory_receipts_currency CHECK
        (currency_code COLLATE "C" ~ '^[A-Z]{3}$')
    """,
    """
    ALTER TABLE inventory_batches ADD CONSTRAINT fk_inventory_batches_source_receipt FOREIGN
        KEY(organization_id, store_id, source_type, receipt_id) REFERENCES inventory_receipts
        (organization_id, store_id, source_type, id) ON DELETE RESTRICT ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_batches ADD CONSTRAINT fk_inventory_batches_listing FOREIGN
        KEY(organization_id, store_id, store_product_id) REFERENCES store_products (organization_id,
        store_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_batches ADD CONSTRAINT ck_inventory_batches_source CHECK ((source_type =
        'purchase_order' AND purchase_order_id IS NOT NULL AND purchase_order_item_id IS NOT NULL
        AND acquisition_cost_origin = 'purchase_order') OR (source_type = 'opening_stock' AND
        purchase_order_id IS NULL AND purchase_order_item_id IS NULL AND acquisition_cost_origin IN
        ('documented', 'estimated')))
    """,
    """
    CREATE INDEX ix_inventory_batches_fefo ON inventory_batches (organization_id, store_id,
        store_product_id, expiry_date, received_at, id) WHERE status = 'available' AND
        current_quantity > 0
    """,
    """
    ALTER TABLE inventory_movements
        ADD COLUMN reason varchar(32),
        ADD COLUMN quantity_before numeric(14,3),
        ADD COLUMN quantity_after numeric(14,3),
        ADD COLUMN status_after varchar(24),
        ADD COLUMN idempotency_key varchar(128) COLLATE "C",
        ADD COLUMN request_fingerprint bytea,
        ADD COLUMN fingerprint_version smallint,
        DROP CONSTRAINT ck_inventory_movements_type,
        DROP CONSTRAINT ck_inventory_movements_delta
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_delta CHECK
        (quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric AND
        ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) OR (movement_type =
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
        quantity_after < 'Infinity'::numeric AND quantity_after = quantity_before + quantity_delta
        AND status_after IS NOT NULL AND ((status_after = 'closed' AND quantity_after = 0) OR
        (status_after IN ('available', 'quarantined') AND quantity_after > 0)) AND notes IS NOT NULL
        AND idempotency_key IS NOT NULL AND idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$' AND
        request_fingerprint IS NOT NULL AND fingerprint_version IS NOT NULL AND
        octet_length(request_fingerprint) = 32 AND fingerprint_version > 0))
    """,
    """
    CREATE UNIQUE INDEX uq_inventory_movements_adjustment_key ON inventory_movements
        (organization_id, store_id, performed_by, idempotency_key) WHERE movement_type IN
        ('ADJUSTMENT_IN', 'ADJUSTMENT_OUT')
    """,
    """
    CREATE TABLE inventory_batch_status_events (
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        batch_id UUID NOT NULL,
        sequence BIGINT NOT NULL,
        previous_status VARCHAR(24) NOT NULL,
        new_status VARCHAR(24) NOT NULL,
        reason VARCHAR(32) NOT NULL,
        notes TEXT,
        performed_by UUID NOT NULL,
        occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_inventory_batch_status_events PRIMARY KEY (id),
        CONSTRAINT uq_inventory_status_events_sequence UNIQUE (organization_id, store_id, batch_id,
        sequence),
        CONSTRAINT uq_inventory_status_events_result UNIQUE (organization_id, store_id, batch_id,
        performed_by, previous_status, new_status, id),
        CONSTRAINT fk_inventory_status_events_batch FOREIGN KEY(organization_id, store_id, batch_id)
        REFERENCES inventory_batches (organization_id, store_id, id) ON DELETE RESTRICT ON UPDATE
        RESTRICT,
        CONSTRAINT ck_inventory_batch_status_events_sequence CHECK (sequence > 0),
        CONSTRAINT ck_inventory_batch_status_events_transition CHECK ((previous_status = 'available'
        AND new_status = 'quarantined' AND reason IN ('quality_hold', 'safety_hold',
        'inventory_review', 'other')) OR (previous_status = 'quarantined' AND new_status =
        'available' AND reason = 'hold_resolved') OR (previous_status IN ('available',
        'quarantined') AND new_status = 'closed' AND reason = 'zero_balance')),
        CONSTRAINT ck_inventory_batch_status_events_notes CHECK (notes IS NULL OR (notes =
        btrim(notes) AND length(notes) BETWEEN 1 AND 2000)),
        CONSTRAINT ck_inventory_batch_status_events_occurred_at CHECK (isfinite(occurred_at)),
        CONSTRAINT fk_inventory_status_events_actor FOREIGN KEY(performed_by) REFERENCES users (id)
        ON DELETE RESTRICT ON UPDATE RESTRICT
    )
    """,
    """
    CREATE INDEX ix_inventory_status_events_actor ON inventory_batch_status_events (performed_by)
    """,
    """
    CREATE TABLE inventory_batch_lifecycle_requests (
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        batch_id UUID NOT NULL,
        performed_by UUID NOT NULL,
        operation VARCHAR(24) NOT NULL,
        idempotency_key VARCHAR(128) COLLATE "C" NOT NULL,
        request_fingerprint BYTEA NOT NULL,
        fingerprint_version SMALLINT NOT NULL,
        resulting_status VARCHAR(24) NOT NULL,
        event_previous_status VARCHAR(24) NOT NULL,
        status_event_id UUID,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_inventory_batch_lifecycle_requests PRIMARY KEY (id),
        CONSTRAINT uq_inventory_lifecycle_requests_key UNIQUE (organization_id, store_id,
        performed_by, operation, idempotency_key),
        CONSTRAINT uq_inventory_lifecycle_requests_event UNIQUE (status_event_id),
        CONSTRAINT fk_inventory_lifecycle_requests_batch FOREIGN KEY(organization_id, store_id,
        batch_id) REFERENCES inventory_batches (organization_id, store_id, id) ON DELETE RESTRICT ON
        UPDATE RESTRICT,
        CONSTRAINT fk_inventory_lifecycle_requests_event FOREIGN KEY(organization_id, store_id,
        batch_id, performed_by, event_previous_status, resulting_status, status_event_id) REFERENCES
        inventory_batch_status_events (organization_id, store_id, batch_id, performed_by,
        previous_status, new_status, id) ON DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT ck_inventory_batch_lifecycle_requests_result CHECK ((operation = 'quarantine' AND
        resulting_status = 'quarantined' AND event_previous_status = 'available') OR (operation =
        'release' AND resulting_status = 'available' AND event_previous_status = 'quarantined')),
        CONSTRAINT ck_inventory_batch_lifecycle_requests_key CHECK (idempotency_key ~
        '^[A-Za-z0-9._~-]{1,128}$'),
        CONSTRAINT ck_inventory_batch_lifecycle_requests_fingerprint CHECK
        (octet_length(request_fingerprint) = 32 AND fingerprint_version > 0),
        CONSTRAINT fk_inventory_lifecycle_requests_actor FOREIGN KEY(performed_by) REFERENCES users
        (id) ON DELETE RESTRICT ON UPDATE RESTRICT
    )
    """,
    """
    CREATE INDEX ix_inventory_lifecycle_requests_actor ON inventory_batch_lifecycle_requests
        (performed_by)
    """,
    """
    CREATE INDEX ix_inventory_lifecycle_requests_batch ON inventory_batch_lifecycle_requests
        (organization_id, store_id, batch_id)
    """,
)

DOWNGRADE = (
    """
    DROP TABLE inventory_batch_lifecycle_requests
    """,
    """
    DROP TABLE inventory_batch_status_events
    """,
    """
    DROP INDEX uq_inventory_movements_adjustment_key
    """,
    """
    ALTER TABLE inventory_movements
        DROP CONSTRAINT ck_inventory_movements_adjustment_fields,
        DROP CONSTRAINT ck_inventory_movements_delta,
        DROP COLUMN reason, DROP COLUMN quantity_before, DROP COLUMN quantity_after,
        DROP COLUMN status_after, DROP COLUMN idempotency_key, DROP COLUMN request_fingerprint,
        DROP COLUMN fingerprint_version,
        ADD CONSTRAINT ck_inventory_movements_type CHECK (movement_type = 'RECEIVE'),
        ADD CONSTRAINT ck_inventory_movements_delta
            CHECK (quantity_delta > 0 AND quantity_delta < 'Infinity'::numeric)
    """,
    """
    DROP INDEX ix_inventory_batches_fefo
    """,
    """
    ALTER TABLE inventory_batches
        DROP CONSTRAINT fk_inventory_batches_source_receipt,
        DROP CONSTRAINT fk_inventory_batches_listing,
        DROP CONSTRAINT ck_inventory_batches_source,
        DROP COLUMN source_type, DROP COLUMN acquisition_cost_origin,
        ALTER COLUMN purchase_order_id SET NOT NULL,
        ALTER COLUMN purchase_order_item_id SET NOT NULL
    """,
    """
    ALTER TABLE inventory_receipts
        DROP CONSTRAINT fk_inventory_receipts_store,
        DROP CONSTRAINT fk_inventory_receipts_order,
        DROP CONSTRAINT ck_inventory_receipts_source,
        DROP CONSTRAINT ck_inventory_receipts_currency,
        DROP CONSTRAINT uq_inventory_receipts_source_scope,
        DROP CONSTRAINT uq_inventory_receipts_idempotency,
        DROP COLUMN source_type, DROP COLUMN currency_code,
        ALTER COLUMN order_status_after SET NOT NULL,
        ALTER COLUMN supplier_id SET NOT NULL,
        ALTER COLUMN purchase_order_id SET NOT NULL,
        ADD CONSTRAINT ck_inventory_receipts_order_status_after
            CHECK (order_status_after IN ('partially_received', 'received')),
        ADD CONSTRAINT uq_inventory_receipts_idempotency
            UNIQUE (organization_id, store_id, received_by, idempotency_key),
        ADD CONSTRAINT fk_inventory_receipts_order
            FOREIGN KEY (organization_id, store_id, supplier_id, purchase_order_id)
            REFERENCES purchase_orders (organization_id, store_id, supplier_id, id)
            ON DELETE RESTRICT ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE store_products DROP CONSTRAINT uq_store_products_inventory_scope
    """,
    """
    ALTER TABLE purchase_orders DROP CONSTRAINT uq_purchase_orders_receipt_currency
    """,
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    # Guard and DDL share one PostgreSQL transaction, including offline SQL execution.
    op.execute("""
        LOCK TABLE inventory_receipts, inventory_batches, inventory_movements,
            inventory_batch_status_events, inventory_batch_lifecycle_requests
        IN ACCESS EXCLUSIVE MODE
    """)
    try:
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM inventory_receipts WHERE source_type <> 'purchase_order')
                    OR EXISTS (SELECT 1 FROM inventory_batches
                               WHERE source_type <> 'purchase_order')
                    OR EXISTS (SELECT 1 FROM inventory_movements WHERE movement_type <> 'RECEIVE')
                    OR EXISTS (SELECT 1 FROM inventory_batch_status_events)
                    OR EXISTS (SELECT 1 FROM inventory_batch_lifecycle_requests)
                THEN
                    RAISE EXCEPTION 'Incompatible inventory history'
                        USING CONSTRAINT = 'inventory_0004_representability';
                END IF;
            END
            $$
        """)
    except DBAPIError as error:
        if (
            isinstance(error.orig, psycopg.Error)
            and error.orig.sqlstate == "P0001"
            and error.orig.diag.constraint_name == "inventory_0004_representability"
        ):
            raise RuntimeError("Inventory history cannot be represented by revision 0004") from None
        raise
    for statement in DOWNGRADE:
        op.execute(statement)
