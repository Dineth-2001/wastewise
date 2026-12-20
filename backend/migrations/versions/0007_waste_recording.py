"""Add waste records and their exact inventory movements.

Revision ID: 0007
Revises: 0006
"""

import psycopg
from alembic import op
from sqlalchemy.exc import DBAPIError

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = (
    """
    CREATE TABLE waste_records (
        organization_id UUID NOT NULL,
        store_id UUID NOT NULL,
        store_product_id UUID NOT NULL,
        batch_id UUID NOT NULL,
        recorded_by UUID NOT NULL,
        quantity NUMERIC NOT NULL,
        reason VARCHAR(24) NOT NULL,
        notes TEXT,
        unit_acquisition_cost NUMERIC NOT NULL,
        acquisition_currency_code CHAR(3) NOT NULL,
        acquisition_cost_origin VARCHAR(24) NOT NULL,
        wasted_at TIMESTAMP WITH TIME ZONE NOT NULL,
        idempotency_key VARCHAR(128) COLLATE "C" NOT NULL,
        request_fingerprint BYTEA NOT NULL,
        fingerprint_version SMALLINT NOT NULL,
        ledger_delta NUMERIC(14, 3) GENERATED ALWAYS AS (-quantity) STORED NOT NULL,
        id UUID DEFAULT gen_random_uuid() NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
        CONSTRAINT pk_waste_records PRIMARY KEY (id),
        CONSTRAINT fk_waste_records_batch FOREIGN KEY(organization_id, store_id, store_product_id,
        batch_id) REFERENCES inventory_batches (organization_id, store_id, store_product_id, id) ON
        DELETE RESTRICT ON UPDATE RESTRICT,
        CONSTRAINT uq_waste_records_idempotency UNIQUE (organization_id, store_id, recorded_by,
        idempotency_key),
        CONSTRAINT uq_waste_records_movement UNIQUE (organization_id, store_id, batch_id, id,
        ledger_delta, recorded_by, wasted_at),
        CONSTRAINT ck_waste_records_quantity CHECK (quantity > 0 AND quantity <= 99999999999.999 AND
        scale(quantity) <= 3),
        CONSTRAINT ck_waste_records_cost CHECK (unit_acquisition_cost >= 0 AND unit_acquisition_cost
        <= 9999999999.9999 AND scale(unit_acquisition_cost) <= 4),
        CONSTRAINT ck_waste_records_currency CHECK (acquisition_currency_code COLLATE "C" ~
        '^[A-Z]{3}$'),
        CONSTRAINT ck_waste_records_cost_origin CHECK (acquisition_cost_origin IN ('purchase_order',
        'documented', 'estimated')),
        CONSTRAINT ck_waste_records_reason CHECK (reason IN ('expired', 'spoiled', 'damaged',
        'quality_issue', 'other')),
        CONSTRAINT ck_waste_records_notes CHECK (notes IS NULL OR (notes = btrim(notes) AND
        length(notes) BETWEEN 1 AND 2000)),
        CONSTRAINT ck_waste_records_required_notes CHECK (reason NOT IN ('quality_issue', 'other')
        OR notes IS NOT NULL),
        CONSTRAINT ck_waste_records_timestamps CHECK (isfinite(wasted_at) AND isfinite(created_at)),
        CONSTRAINT ck_waste_records_key CHECK (idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'),
        CONSTRAINT ck_waste_records_fingerprint CHECK (octet_length(request_fingerprint) = 32 AND
        fingerprint_version > 0),
        CONSTRAINT fk_waste_records_actor FOREIGN KEY(recorded_by) REFERENCES users (id) ON DELETE
        RESTRICT ON UPDATE RESTRICT
    )
    """,
    """
    CREATE INDEX ix_waste_records_actor ON waste_records (recorded_by)
    """,
    """
    CREATE INDEX ix_waste_records_batch_time ON waste_records (organization_id, store_id, batch_id,
        wasted_at DESC, id)
    """,
    """
    CREATE INDEX ix_waste_records_listing_time ON waste_records (organization_id, store_id,
        store_product_id, wasted_at DESC, id)
    """,
    """
    CREATE INDEX ix_waste_records_scope_time ON waste_records (organization_id, store_id, wasted_at
        DESC, id)
    """,
    """
    ALTER TABLE inventory_movements ADD COLUMN waste_record_id uuid,
        DROP CONSTRAINT ck_inventory_movements_delta,
        DROP CONSTRAINT ck_inventory_movements_adjustment_fields
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT fk_inventory_movements_waste_record FOREIGN
        KEY(organization_id, store_id, batch_id, waste_record_id, quantity_delta, performed_by,
        occurred_at) REFERENCES waste_records (organization_id, store_id, batch_id, id,
        ledger_delta, recorded_by, wasted_at) ON DELETE RESTRICT ON UPDATE RESTRICT
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_waste_record CHECK
        ((movement_type = 'WASTE' AND waste_record_id IS NOT NULL AND organization_id IS NOT NULL
        AND store_id IS NOT NULL AND batch_id IS NOT NULL AND quantity_delta IS NOT NULL AND
        performed_by IS NOT NULL AND occurred_at IS NOT NULL AND sale_allocation_id IS NULL AND
        notes IS NULL) OR (movement_type <> 'WASTE' AND waste_record_id IS NULL))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_delta CHECK
        (quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric AND
        ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) OR (movement_type IN
        ('ADJUSTMENT_OUT', 'SALE', 'WASTE') AND quantity_delta < 0)))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_adjustment_fields CHECK
        ((movement_type IN ('RECEIVE', 'SALE', 'WASTE') AND reason IS NULL AND quantity_before IS
        NULL AND quantity_after IS NULL AND status_after IS NULL AND idempotency_key IS NULL AND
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
    CREATE UNIQUE INDEX uq_inventory_movements_waste_record ON inventory_movements (waste_record_id)
        WHERE waste_record_id IS NOT NULL
    """,
)

DOWNGRADE = (
    """
    DROP INDEX uq_inventory_movements_waste_record
    """,
    """
    ALTER TABLE inventory_movements DROP CONSTRAINT fk_inventory_movements_waste_record,
        DROP CONSTRAINT ck_inventory_movements_waste_record,
        DROP CONSTRAINT ck_inventory_movements_delta,
        DROP CONSTRAINT ck_inventory_movements_adjustment_fields, DROP COLUMN waste_record_id
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_delta CHECK
            (quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric AND
            ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) OR
        (movement_type IN
            ('ADJUSTMENT_OUT', 'SALE') AND quantity_delta < 0)))
    """,
    """
    ALTER TABLE inventory_movements ADD CONSTRAINT ck_inventory_movements_adjustment_fields CHECK
            ((movement_type IN ('RECEIVE', 'SALE') AND reason IS NULL AND quantity_before IS NULL
        AND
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
    DROP TABLE waste_records
    """,
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    # Waste writers insert the record before the movement. Take locks in that order.
    op.execute("LOCK TABLE waste_records, inventory_movements IN ACCESS EXCLUSIVE MODE")
    try:
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM waste_records)
                    OR EXISTS (SELECT 1 FROM inventory_movements
                               WHERE movement_type = 'WASTE' OR waste_record_id IS NOT NULL)
                THEN
                    RAISE EXCEPTION 'Incompatible waste history'
                        USING CONSTRAINT = 'waste_0006_representability';
                END IF;
            END
            $$
        """)
    except DBAPIError as error:
        if (
            isinstance(error.orig, psycopg.Error)
            and error.orig.sqlstate == "P0001"
            and error.orig.diag.constraint_name == "waste_0006_representability"
        ):
            raise RuntimeError("Waste history cannot be represented by revision 0006") from None
        raise
    for statement in DOWNGRADE:
        op.execute(statement)
