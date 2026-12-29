# Implemented database schema

Milestone 2 implements eight PostgreSQL tables in Alembic revision `0001`.
Revision `0002` adds two authentication tables. Revision `0003` adds four
procurement tables and a supporting store-product key. Revision `0004` adds
receipts, inventory batches, movements and the supporting order-item key.
Revision 0005 extends the inventory tables and adds status-event and lifecycle-request
tables, bringing the total to 19 application tables. Revision 0006 adds sales tables and SALE ledger links for 22 application tables. Revision 0007 adds waste_records and WASTE ledger links for 23 application tables. Operational analytics reads these tables.
[Planned database work](WasteWise_AI_Project_Plan_Updated.md#7-database-design)

All columns are required unless marked nullable. All IDs and foreign-key
columns are PostgreSQL `UUID`. Single-column `id` primary keys default to
`gen_random_uuid()`. All eight foundation tables have `created_at` and `updated_at` as
`TIMESTAMPTZ NOT NULL DEFAULT now()`. SQLAlchemy supplies `updated_at` on its
generated updates. Direct SQL and bulk data operations must maintain it explicitly
where necessary. There are no database triggers. Every `is_active` defaults to
`true`. The ORM maps numeric values to Python `Decimal`.

| Table | Columns other than timestamps | Primary key | Unique constraints |
| --- | --- | --- | --- |
| `organizations` | `id UUID`, `name VARCHAR(200)`, `business_type VARCHAR(50)`, `currency_code CHAR(3)`, `is_active BOOLEAN` | `id` | — |
| `stores` | `id UUID`, `organization_id UUID`, `name VARCHAR(200)`, `code VARCHAR(30)`, nullable `address TEXT`, `timezone VARCHAR(100)`, `is_active BOOLEAN` | `id` | `(organization_id, code)`, `(organization_id, id)` |
| `users` | `id UUID`, `full_name VARCHAR(200)`, `email VARCHAR(255)`, `password_hash VARCHAR(255)`, `is_active BOOLEAN` | `id` | `email` |
| `organization_memberships` | `organization_id UUID`, `user_id UUID`, `role VARCHAR(30)` | `(organization_id, user_id)` | — |
| `store_memberships` | `store_id UUID`, `user_id UUID`, `organization_id UUID`, `role VARCHAR(30)` | `(store_id, user_id)` | — |
| `categories` | `id UUID`, `organization_id UUID`, `name VARCHAR(150)`, nullable `description TEXT`, `is_active BOOLEAN` | `id` | `(organization_id, name)`, `(organization_id, id)` |
| `products` | `id UUID`, `organization_id UUID`, `category_id UUID`, `sku VARCHAR(50)`, nullable `barcode VARCHAR(64)`, `name VARCHAR(200)`, nullable `description TEXT`, `unit_of_measure VARCHAR(30)`, `is_perishable BOOLEAN`, nullable `default_shelf_life_days INTEGER`, `is_active BOOLEAN` | `id` | `(organization_id, sku)`, `(organization_id, id)` |
| `store_products` | `id UUID`, `store_id UUID`, `product_id UUID`, `organization_id UUID`, `selling_price NUMERIC(14,4)`, `reorder_point NUMERIC(14,3)`, `safety_stock NUMERIC(14,3)`, nullable `max_stock NUMERIC(14,3)`, `is_active BOOLEAN` | `id` | `(store_id, product_id)` |

## Relationships

Each foreign key uses `ON DELETE RESTRICT` and `ON UPDATE RESTRICT`.
The additional organization IDs on store memberships and listings let PostgreSQL
enforce tenant consistency even when a writer uses direct SQL. Composite unique
keys on stores, categories and products support these references.

| Child | Foreign key columns | Parent key |
| --- | --- | --- |
| `stores`, `categories`, `products`, `organization_memberships` | `organization_id` | `organizations(id)` |
| `organization_memberships` | `user_id` | `users(id)` |
| `products` | `(organization_id, category_id)` | `categories(organization_id, id)` |
| `store_memberships`, `store_products` | `(organization_id, store_id)` | `stores(organization_id, id)` |
| `store_memberships` | `(organization_id, user_id)` | `organization_memberships(organization_id, user_id)` |
| `store_products` | `(organization_id, product_id)` | `products(organization_id, id)` |

Every child references exactly one parent per foreign key. Each parent may
have zero or more children. The diagram shows the actual foreign key edges.

```mermaid
erDiagram
    organizations ||--o{ stores : owns
    organizations ||--o{ categories : defines
    organizations ||--o{ products : owns
    organizations ||--o{ organization_memberships : grants
    users ||--o{ organization_memberships : holds
    categories ||--o{ products : groups
    stores ||--o{ store_memberships : grants
    organization_memberships ||--o{ store_memberships : permits
    stores ||--o{ store_products : lists
    products ||--o{ store_products : listed_as
```

## Checks and normalization

Constraint names use the prefix `ck_<table>_`. The table lists their suffixes.

| Table | Named checks and rules |
| --- | --- |
| `organizations` | `name_nonblank` rejects blank names. `business_type` allows `supermarket`, `grocery_store`, `bakery`, `restaurant`, or `other`. `currency_code` requires three uppercase ASCII letters. |
| `stores` | `name_nonblank` and `timezone_nonblank` reject blank values. `code_canonical` requires a nonempty, trimmed uppercase code. |
| `users` | `full_name_nonblank` and `password_hash_nonblank` reject blank values. `email_canonical` requires `lower(btrim(email))`, a nonempty address and no whitespace. The canonical address is globally unique. |
| `organization_memberships` | `role` allows `organization_admin`, `member`, or `analyst`. The application grants `member` `org.read` and `org.catalog.read`. Organization membership alone grants no individual store access. The [permission matrix](authentication.md#exact-permission-grants) defines all grants and the organization administrator override. |
| `store_memberships` | `role` allows `store_manager`, `inventory_staff`, or `analyst`. A user needs membership in the store's organization. |
| `categories` | `name_nonblank` rejects blank names. Names are unique per organization with exact matching. |
| `products` | `name_nonblank` rejects blank names. `sku_canonical` requires a nonempty, trimmed uppercase SKU. `unit_of_measure` allows `each`, `kg`, `g`, `l`, `ml`, `pack`, or `box`. `positive_shelf_life` requires positive days when a default is supplied. |
| `store_products` | `selling_price`, `reorder_point`, `safety_stock` and `max_stock` require finite, nonnegative values when present. `max_stock_thresholds` requires the maximum, when set, to be at least both other thresholds. |

Future API writers must trim and uppercase store codes and SKUs and trim and
lowercase email before storing it. The database rejects noncanonical inputs.
Full email syntax, IANA time zone names and ISO currency membership require
validation beyond these checks. The four numeric checks exclude NaN and
infinities, with PostgreSQL's fixed precision also rejecting infinities.

Each product defines one canonical inventory unit. Future inventory, purchase,
sale and waste quantities must use that unit or explicitly convert to it.
Packaging conversion and whole-unit enforcement belong to those workflows.
Prices are per canonical unit in the organization's currency.

- `reorder_point` is the stock level at which replenishment should be considered.
- `safety_stock` is the reserve for uncertainty in demand or supply.
- `max_stock` is an optional upper stocking target.

The relationship between reorder point and safety stock, and other optimization
rules, will be decided with the inventory policies.

## Indexes

Primary and unique keys create their own B-tree indexes. Additional B-tree indexes
cover these referencing sides and lookups.

| Index | Columns | Purpose |
| --- | --- | --- |
| `ix_organization_memberships_user_id` | `user_id` | Find a user's organizations and check user references |
| `ix_store_memberships_organization_user` | `organization_id, user_id` | Find and check store memberships for an organization membership |
| `ix_store_memberships_user_id` | `user_id` | Find a user's stores across organizations |
| `ix_products_organization_category` | `organization_id, category_id` | Category lookups and FK checks |
| `ix_store_products_organization_product` | `organization_id, product_id` | Find an organization's listings for a product and check its FK |

The store membership PK and listing unique index both lead with `store_id`.
Because store IDs are globally unique, queries and FK checks for a specific store
can use those indexes and filter on the organization ID. Organization-level
store queries can start from `stores`, which has organization-leading indexes.
Separate `(organization_id, store_id)` indexes on memberships and listings would
duplicate these access paths for the current workload.

## Deactivation and access

Retire master data by setting `is_active=false`. This preserves keys, historical
references and uniqueness. Deactivation leaves child rows and flags in place.
Future services must check relevant active flags and scope queries to the user's
organization and store permissions. Composite FKs enforce relationship integrity
independently of authorization.

Memberships represent current grants. Revoke any dependent store memberships
before removing the organization membership. Historical role auditing remains planned. The current [permission matrix](authentication.md#exact-permission-grants) applies to active scopes. Future transaction tables must add restrictive
references where needed. An unreferenced master row can still be deleted via SQL.

The initial migration downgrade removes the eight tables. The guarded integration
test checks they are empty under a lock and verifies the round trip in a
transaction against `wastewise_test`.

## Authentication tables

Revision `0002` extends the foundation. Both primary keys are UUIDs defaulting to gen_random_uuid(). All timestamps below are TIMESTAMPTZ. Required columns have NOT NULL constraints.

| Table | Required columns | Nullable columns |
| --- | --- | --- |
| auth_sessions | id UUID PK, user_id UUID FK to users.id, created_at and last_used_at default now(), expires_at | revoked_at, revocation_reason VARCHAR(32) |
| refresh_tokens | id UUID PK, session_id UUID FK to auth_sessions.id, token_hash BYTEA, created_at default now(), expires_at | used_at, revoked_at, replaced_by_id UUID |

Named checks `ck_auth_sessions_lifetime`, `ck_auth_sessions_revocation_time`, `ck_auth_sessions_revocation_pair` and `ck_auth_sessions_reason` require created_at <= last_used_at < expires_at, revoked_at >= created_at when present, a paired revocation time and reason, and an allowed reason value. Revocation time and reason must be set together. Allowed reasons are logout, logout_all, refresh_reuse and user_disabled. The `ix_auth_sessions_user_id_pair` and `ix_auth_sessions_expires_at` indexes support per-user revocation and expiry scans.

Named checks `ck_refresh_tokens_digest_size`, `ck_refresh_tokens_lifetime`, `ck_refresh_tokens_used_time`, `ck_refresh_tokens_revocation_time` and `ck_refresh_tokens_replacement` require a 32-byte digest, expires_at > created_at, created_at <= used_at < expires_at and revoked_at >= created_at when applicable. used_at and replaced_by_id must be set together and self-replacement is forbidden. Unique constraints `uq_refresh_tokens_token_hash`, `uq_refresh_tokens_replaced_by_id` and `uq_refresh_tokens_session_id_pair` cover token_hash, replaced_by_id and (session_id, id). The partial unique index `uq_refresh_tokens_outstanding` on session_id where used_at and revoked_at are both null permits one outstanding generation. The `fk_refresh_tokens_successor` composite FK (session_id, replaced_by_id) references refresh_tokens(session_id, id). Its deferred check allows consumption before successor insertion in one transaction. It uses ON DELETE NO ACTION and ON UPDATE RESTRICT. The `fk_refresh_tokens_session_id_auth_sessions` and `fk_auth_sessions_user_id_users` parent FKs restrict deletion and updates. The service assigns the parent deadline to each refresh token.

```mermaid
erDiagram
    users ||--o{ auth_sessions : owns
    auth_sessions ||--o{ refresh_tokens : issues
    refresh_tokens o|--o| refresh_tokens : replaces
```

See [session and token lifecycle](authentication.md#credentials-and-session-lifecycle) for revocation and retention.

## Procurement tables

Revision `0003` adds the tables below. Each uses `id UUID PRIMARY KEY DEFAULT
gen_random_uuid()` and `created_at` and `updated_at` as `TIMESTAMPTZ NOT NULL
DEFAULT now()`. ORM updates maintain `updated_at`. All fields below are required
unless marked nullable. All IDs are UUID.

| Table | Additional columns |
| --- | --- |
| `suppliers` | organization_id, name VARCHAR(200), nullable email VARCHAR(255), nullable phone VARCHAR(50), nullable address TEXT, is_active BOOLEAN DEFAULT true |
| `supplier_products` | organization_id, supplier_id, product_id, unit_cost NUMERIC(14,4), lead_time_days INTEGER, minimum_order_quantity and order_multiple NUMERIC(14,3), is_active BOOLEAN DEFAULT true |
| `purchase_orders` | organization_id, store_id, supplier_id, created_by, order_number VARCHAR(35), status VARCHAR(24) DEFAULT 'draft', currency_code CHAR(3), nullable ordered_at and cancelled_at TIMESTAMPTZ, nullable expected_delivery_date DATE |
| `purchase_order_items` | organization_id, store_id, supplier_id, product_id, purchase_order_id, store_product_id, ordered_quantity NUMERIC(14,3), unit_cost NUMERIC(14,4), nullable minimum_order_quantity_snapshot and order_multiple_snapshot NUMERIC(14,3), nullable lead_time_days_snapshot INTEGER |

All listed foreign keys restrict both parent updates and deletes.

| Name | Child table and columns | Parent table and columns |
| --- | --- | --- |
| fk_suppliers_org | suppliers (organization_id) | organizations (id) |
| fk_supplier_products_supplier | supplier_products (organization_id, supplier_id) | suppliers (organization_id, id) |
| fk_supplier_products_product | supplier_products (organization_id, product_id) | products (organization_id, id) |
| fk_purchase_orders_store | purchase_orders (organization_id, store_id) | stores (organization_id, id) |
| fk_purchase_orders_supplier | purchase_orders (organization_id, supplier_id) | suppliers (organization_id, id) |
| fk_purchase_orders_creator | purchase_orders (created_by) | users (id) |
| fk_purchase_order_items_order | purchase_order_items (organization_id, store_id, supplier_id, purchase_order_id) | purchase_orders (organization_id, store_id, supplier_id, id) |
| fk_purchase_order_items_listing | purchase_order_items (organization_id, store_id, product_id, store_product_id) | store_products (organization_id, store_id, product_id, id) |
| fk_purchase_order_items_supplier_product | purchase_order_items (organization_id, supplier_id, product_id) | supplier_products (organization_id, supplier_id, product_id) |

| Unique key or index | Columns or expression |
| --- | --- |
| uq_suppliers_org_id | suppliers (organization_id, id) |
| uq_suppliers_active_name | suppliers (organization_id, lower(name)) WHERE is_active |
| uq_supplier_products_relationship | supplier_products (organization_id, supplier_id, product_id) |
| uq_purchase_orders_scope_id | purchase_orders (organization_id, store_id, supplier_id, id) |
| uq_purchase_orders_store_number | purchase_orders (store_id, order_number) |
| uq_purchase_order_items_product | purchase_order_items (purchase_order_id, product_id) |
| uq_store_products_procurement_scope | store_products (organization_id, store_id, product_id, id) |

Additional non-unique indexes support foreign-key lookups and scoped queries.

| Index | Columns |
| --- | --- |
| ix_supplier_products_org_product | organization_id, product_id |
| ix_purchase_orders_creator | created_by |
| ix_purchase_orders_store_created | organization_id, store_id, created_at, id |
| ix_purchase_orders_store_status | organization_id, store_id, status, created_at, id |
| ix_purchase_orders_supplier_status | organization_id, supplier_id, status |
| ix_purchase_order_items_listing | organization_id, store_id, store_product_id |
| ix_purchase_order_items_org_product | organization_id, product_id, purchase_order_id |
| ix_purchase_order_items_supplier_product | organization_id, supplier_id, product_id |

The check names use `ck_<table>_<suffix>`.

| Table | Suffixes and rules |
| --- | --- |
| suppliers | name requires a trimmed, nonempty name. |
| supplier_products | unit_cost permits finite nonnegative costs, lead_time requires a nonnegative integer, and min_qty and multiple require finite positive values. |
| purchase_orders | number requires PO- plus 32 uppercase hexadecimal characters. currency requires three uppercase ASCII letters. status allows draft, ordered, partially_received, received, or cancelled. state_times requires both event timestamps null for draft, only ordered_at for ordered and receipt states, and cancelled_at for cancelled. Non-null event timestamps must be finite and on or after creation. Cancellation must be on or after ordering when both are present. delivery_date permits null or a finite date. |
| purchase_order_items | qty and cost require finite positive quantities and finite nonnegative costs. terms requires either three null snapshots or three present valid snapshots. When present, the lead time is nonnegative, minimum and multiple are finite and positive, and ordered quantity meets both terms. |

The service enforces active-state eligibility, store-local dates, whole-unit terms
where applicable, and complete snapshots on every submitted item in the
submission transaction. Totals derive from order items. Receiving derives progress
from procurement batches and preserves historical order costs. [Procurement API](procurement-api.md)

## Inventory tables

All three tables have `id UUID PRIMARY KEY DEFAULT gen_random_uuid()` and
`created_at TIMESTAMPTZ NOT NULL DEFAULT now()`. The following table describes the original revision 0004 columns. All ID columns below are UUID.
All columns are required unless marked nullable.

| Table | Additional columns |
| --- | --- |
| inventory_receipts | organization_id, store_id, purchase_order_id, supplier_id, received_by, received_at TIMESTAMPTZ, nullable delivery_reference VARCHAR(100), nullable notes TEXT, order_status_after VARCHAR(24), idempotency_key VARCHAR(128) COLLATE "C", request_fingerprint BYTEA, fingerprint_version SMALLINT DEFAULT 1 |
| inventory_batches | organization_id, store_id, store_product_id, purchase_order_id, purchase_order_item_id, receipt_id, batch_number VARCHAR(100), initial_quantity and current_quantity NUMERIC(14,3), unit_cost NUMERIC(14,4), nullable manufactured_date and expiry_date DATE, received_at TIMESTAMPTZ, status VARCHAR(24) DEFAULT 'available', updated_at TIMESTAMPTZ DEFAULT now() |
| inventory_movements | organization_id, store_id, batch_id, movement_type VARCHAR(24), quantity_delta NUMERIC(14,3), performed_by, nullable notes TEXT, occurred_at TIMESTAMPTZ |

All relationship constraints use ON DELETE RESTRICT and ON UPDATE RESTRICT.

| Name | Child columns | Parent key |
| --- | --- | --- |
| fk_inventory_receipts_order | inventory_receipts (organization_id, store_id, supplier_id, purchase_order_id) | purchase_orders (organization_id, store_id, supplier_id, id) |
| fk_inventory_receipts_actor | inventory_receipts (received_by) | users (id) |
| fk_inventory_batches_receipt | inventory_batches (organization_id, store_id, purchase_order_id, receipt_id) | inventory_receipts (organization_id, store_id, purchase_order_id, id) |
| fk_inventory_batches_order_item | inventory_batches (organization_id, store_id, purchase_order_id, store_product_id, purchase_order_item_id) | purchase_order_items (organization_id, store_id, purchase_order_id, store_product_id, id) |
| fk_inventory_movements_batch | inventory_movements (organization_id, store_id, batch_id) | inventory_batches (organization_id, store_id, id) |
| fk_inventory_movements_actor | inventory_movements (performed_by) | users (id) |

| Unique key or index | Columns or predicate |
| --- | --- |
| uq_inventory_receipts_scope | inventory_receipts (organization_id, store_id, purchase_order_id, id) |
| uq_inventory_receipts_idempotency | inventory_receipts (organization_id, store_id, received_by, idempotency_key) |
| uq_inventory_batches_scope | inventory_batches (organization_id, store_id, id) |
| uq_inventory_movements_receive_batch | inventory_movements (batch_id) WHERE movement_type = 'RECEIVE' |
| uq_purchase_order_items_receiving_scope | purchase_order_items (organization_id, store_id, purchase_order_id, store_product_id, id), added in 0004 |

Check names follow `ck_<table>_<suffix>`.

| Table | Check suffixes and rules |
| --- | --- |
| inventory_receipts | received_at requires a finite timestamp. order_status_after accepts partially_received or received. idempotency_key requires 1–128 allowed ASCII characters. fingerprint requires 32 bytes and a positive version. reference and notes allow null or trimmed, nonblank text and bound notes to 2,000 characters. |
| inventory_batches | number requires a trimmed, nonblank lot. initial_qty, current_qty and cost require finite positive initial quantity, finite nonnegative physical balance and finite nonnegative unit cost. dates allows null or finite dates and requires expiry on or after manufacture when both exist. received_at requires a finite timestamp. status permits available, quarantined or closed. closed_empty requires zero stock for closed batches. |
| inventory_movements | type accepts RECEIVE, delta requires a finite positive quantity, occurred_at requires a finite timestamp, and notes allows null or trimmed text of 1–2,000 characters. |

| Non-unique index | Columns |
| --- | --- |
| ix_inventory_receipts_scope_received | organization_id, store_id, received_at, id |
| ix_inventory_receipts_scope_order | organization_id, store_id, purchase_order_id, received_at, id |
| ix_inventory_receipts_actor | received_by |
| ix_inventory_batches_scope_received | organization_id, store_id, received_at, id |
| ix_inventory_batches_scope_receipt | organization_id, store_id, receipt_id, received_at, id |
| ix_inventory_batches_scope_order_item | organization_id, store_id, purchase_order_id, purchase_order_item_id, store_product_id |
| ix_inventory_batches_scope_expiry | organization_id, store_id, expiry_date, id |
| ix_inventory_batches_positive_stock | organization_id, store_id, store_product_id WHERE current_quantity > 0 |
| ix_inventory_movements_scope_batch | organization_id, store_id, batch_id, occurred_at, id |
| ix_inventory_movements_scope_time | organization_id, store_id, occurred_at, id |
| ix_inventory_movements_actor | performed_by |

The service enforces exactly one opening movement per batch, equality of initial
quantity and opening delta, an append-only ledger, the cached-balance invariant,
and atomic order progress derived from original batch quantities. Current
quantity has no upper bound tied to initial quantity. Receiving applies
perishable expiry and store-local calendar checks transactionally. Opening stock
requires a separate source design and may require a future schema migration.
[Inventory API](inventory-api.md) · [Receiving ADR](../decisions/020-inventory-receiving.md)


## Operational inventory additions in revision 0005

- **Receipts** add required source_type and currency_code. Source checks require
  non-null order, supplier and receipt outcome for purchase_order. Opening stock
  requires those fields to be null and requires notes. The restrictive order FK
  also matches currency and the mandatory scoped store FK applies to either source.
  Key uniqueness includes organization, store, actor, source and idempotency key.
- **Batches** add required source_type and acquisition_cost_origin. Opening stock
  accepts documented or estimated provenance, while procurement requires purchase_order.
  A mandatory source-scoped receipt FK and mandatory scoped listing FK coexist with
  order-specific receipt and order-item FKs. The source check requires both order IDs
  for procurement and null for opening stock. The FEFO partial index covers organization,
  store, listing, expiry, receipt time and ID for positive available batches.
- **Movements** support positive RECEIVE and ADJUSTMENT_IN and negative ADJUSTMENT_OUT.
  Adjustment rows require reason, notes, before/after balances, resulting status and
  versioned fingerprint fields. A named check enforces before plus delta equals after,
  with nonnegative finite balances and a closed status precisely at zero. These
  adjustment-only fields are null for RECEIVE. A partial unique index enforces
  adjustment idempotency per organization, store, actor and key.
- **inventory_batch_status_events** stores UUID, organization, store, batch, sequence
  BIGINT, previous_status, new_status, reason, optional notes, performed_by, occurred_at
  and created_at. Scoped batch and actor FKs restrict removal. Scope plus sequence is
  unique. Named checks constrain the transition/reason pair and finite occurrence time.
- **inventory_batch_lifecycle_requests** stores UUID, organization, store, batch, actor,
  operation, idempotency key, digest, version, resulting_status, event_previous_status,
  optional status_event_id and creation timestamp. Required scoped batch and actor FKs
  restrict changes. The idempotency unique key adds operation to organization, store,
  actor and key. A named result check restricts each operation to its status pair.
  The optional event link matches the scoped batch, actor and status pair by composite
  FK. A unique event link prevents associating one event with multiple requests.
  The event_previous_status column identifies the transition associated with the
  operation when an event exists. Changed is derived from event presence. No-op
  outcomes have a null link and describe no transition.

Downgrading to 0004 requires representable inventory data under table locks.
Opening-stock rows, adjustment movements, batch status events and lifecycle request
records, including successful no-ops, cause the downgrade to fail atomically.
[Inventory operations ADR](../decisions/021-inventory-operations.md)

## Sales and allocations in revision 0006

Revision 0006 adds three tables for a total of 22 application tables. Every
new table has UUID id, organization_id, store_id and a timezone-aware
created_at. Required additional fields follow unless stated otherwise.

| Table | Additional fields | Named keys and scope |
| --- | --- | --- |
| sales | recorded_by UUID, transaction_number VARCHAR(36), nullable external_reference VARCHAR(100), currency_code CHAR(3), sold_at TIMESTAMPTZ, idempotency_key VARCHAR(128) COLLATE "C", request_fingerprint BYTEA, fingerprint_version SMALLINT | uq_sales_scope (organization, store, id). uq_sales_number (organization, store, number). uq_sales_idempotency (organization, store, actor, key). restrictive scoped store and actor FKs |
| sale_items | sale_id UUID, store_product_id UUID, quantity NUMERIC, unit_list_price NUMERIC, unit_selling_price NUMERIC | uq_sale_items_scope (organization, store, listing, id). uq_sale_items_listing (sale, listing). restrictive scoped sale and listing FKs |
| sale_allocations | sale_item_id UUID, store_product_id UUID, batch_id UUID, allocation_sequence SMALLINT, quantity NUMERIC, generated ledger_delta NUMERIC(14,3), unit_acquisition_cost NUMERIC, acquisition_currency_code CHAR(3), acquisition_cost_origin VARCHAR(24) | uq_sale_allocations_item_batch (item, batch). uq_sale_allocations_sequence (item, sequence). uq_sale_allocations_movement (organization, store, batch, id, ledger_delta). restrictive sale-item and batch FKs each include organization, store and listing |

Sales checks constrain transaction number to the sale UUID, the optional
external reference to trimmed nonblank text, currencies to three uppercase
letters, dates and timestamps to finite values where applicable, and the
key/fingerprint format. Item checks require positive quantities and
nonnegative prices with selling price at most the list price. Allocation
checks constrain sequence to 1 to 200, positive quantity, and acquisition cost,
currency and provenance. The new input amounts use unrestricted NUMERIC
plus explicit scale and bounded range checks equivalent to quantity
NUMERIC(14,3) and money NUMERIC(14,4). Fixed-scale columns elsewhere can
round direct SQL input before evaluating constraints. New amount checks
instead reject excessive scale. The inventory batch has a supporting
uq_inventory_batches_sale_scope (organization, store, listing, id).

The nullable inventory_movements.sale_allocation_id is required exactly
when movement_type is SALE. The movement must be strictly negative and
carry no adjustment-specific metadata. The restrictive composite FK
matches (organization, store, batch, sale_allocation_id, quantity_delta)
against the allocation key with ledger_delta = -quantity. The conditional
unique index on sale_allocation_id permits at most one movement per
allocation. Services require one movement per allocation and exact item
fulfilment, and snapshot unit cost, provenance and historical receipt currency
from the locked batch and its receipt. Movement and cached balance changes
are atomic, including batch closure events. The index for positive available
FEFO batches is reused. Sales add scoped time and actor/time indexes, an
actor FK index, and scoped listing-to-sale and batch-to-allocation indexes.

Downgrade locks inventory and sales tables and rejects any sales history
before schema changes. See [ADR-022](../decisions/022-sales-fefo.md).

## Waste recording in revision 0007

waste_records has a generated UUID id, UUID organization_id, store_id,
store_product_id, batch_id and recorded_by, NUMERIC quantity and
unit_acquisition_cost, VARCHAR(24) reason and acquisition_cost_origin,
nullable TEXT notes, CHAR(3) acquisition_currency_code, TIMESTAMPTZ
wasted_at and created_at, case-sensitive VARCHAR(128) idempotency_key,
BYTEA request_fingerprint, SMALLINT fingerprint_version and stored generated
NUMERIC(14,3) ledger_delta = -quantity. All fields other than notes are
required. The scoped batch FK reuses uq_inventory_batches_sale_scope.
The restrictive actor FK preserves the actor independently of memberships.

Named checks cover positive quantity (up to 99999999999.999 with at most
three decimal places), nonnegative cost (up to 9999999999.9999 with at
most four places), finite timestamps, currency code, provenance, reason,
notes, key format and fingerprint. The new amount checks reject excess
scale at input. An out-of-range generated delta can fail its numeric type before the
range check runs. Valid quantities fit the movement type exactly. Notes for quality_issue and other
must be present and all supplied notes must be trimmed, nonblank and at
most 2,000 characters. Scope, actor and key are unique for waste idempotency.

inventory_movements.waste_record_id is present exactly for WASTE. WASTE
has a finite negative delta, no sale allocation reference, and null
adjustment metadata and notes. A restrictive composite FK matches the
organization, store, batch, waste id, quantity_delta, performed_by and
occurred_at to the corresponding waste key, including ledger_delta,
recorded_by and wasted_at. All seven components are required for WASTE.
A partial unique index limits the waste link to one movement. The service
ensures the movement exists and commits it with the balance and closure.
History uses scoped time, batch/time and listing/time indexes plus an
actor FK index. Waste cost is derived from immutable snapshots.

Downgrade rejects any waste history after taking exclusive locks on the
waste and movement tables and restores the 0006 movement checks only
for compatible data. [ADR-023](../decisions/023-waste-recording.md)
