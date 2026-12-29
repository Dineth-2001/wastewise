# Supplier and procurement API

Milestone 4.2 manages suppliers, supplier-product terms, and internal store purchase orders. All endpoints use bearer authentication and the /api/v1 prefix. Paths determine tenant and store scope. The [authentication architecture](authentication.md#exact-permission-grants) defines the existing role grants.

## Endpoints

O denotes /organizations/{org_id}. S denotes O/stores/{store_id}.

| Scope and path | Methods | Permission |
| --- | --- | --- |
| O/suppliers and O/suppliers/{supplier_id} | GET list or detail, POST create, PATCH detail, POST detail/deactivate | org.suppliers.read for reads, org.suppliers.write for writes |
| O/suppliers/{supplier_id}/products and its /{supplier_product_id} detail | GET list or detail, POST assign, PATCH detail, POST detail/deactivate or detail/reactivate | org.suppliers.read for reads, org.suppliers.write for writes |
| S/procurement/suppliers and S/procurement/suppliers/{supplier_id}/products | GET eligible suppliers or eligible product listings | store.procurement.write |
| S/purchase-orders and S/purchase-orders/{order_id} | GET list or detail, POST create draft, PATCH draft | store.procurement.read for reads, store.procurement.write for writes |
| S/purchase-orders/{order_id}/items and its /{item_id} detail | POST add, PATCH update, DELETE remove | store.procurement.write |
| S/purchase-orders/{order_id}/submit or /cancel | POST lifecycle action | store.procurement.write |
| S/purchase-orders/{order_id}/receive | POST receive a delivery against a submitted order. [Inventory API](inventory-api.md) | store.inventory.receive |

Successful reads, updates, submissions, cancellations and relationship reactivations return 200. Create and assignment return 201 with a location that resolves to a readable resource. Item creation points to the parent order. Deactivation and draft item removal return an empty 204.

Store managers can use procurement at their assigned stores. The owning organization administrator inherits the existing store grants. Inventory staff can read orders but cannot change them or use the selection lookup. The selection lookup exposes supplier UUID and name, and eligible listing and product UUIDs, supplier-product UUID, SKU, name, canonical unit, current cost, lead time, minimum and increment. It excludes supplier contacts and listings outside the authorized store. A supplier is selectable only if it has at least one eligible listing in the store.

## Requests and responses

| Resource | Create fields | PATCH fields |
| --- | --- | --- |
| Supplier | Required name. Nullable optional email, phone, address. | name, email, phone, address |
| Supplier product | product_id, unit_cost, lead_time_days, minimum_order_quantity, order_multiple | unit_cost, lead_time_days, minimum_order_quantity, order_multiple |
| Purchase order | supplier_id and optional nullable expected_delivery_date | expected_delivery_date |
| Purchase order item | store_product_id, ordered_quantity and optional expected_unit_cost | ordered_quantity and accept_unit_cost |

PATCH requires at least one allowed field. An omitted value retains its stored value, while explicit null clears an optional contact or delivery date. Ownership, supplier and listing relationships, order status and numbers are controlled by the service. Supplier contacts are available through the organization supplier endpoints. Supplier-product responses distinguish the stored is_active flag from effective is_eligible. Order summaries include identity, scope, creator, status, number, currency, event and expected-delivery dates, item count and aggregate total. Item responses include relationship IDs, captured quantity and cost, and the three ordering-term snapshots.

Lists follow the [catalogue pagination conventions](catalogue-api.md#pagination-and-search). They support limit and offset, order, an allowlisted sort, and literal case-insensitive q search up to 200 characters. Repeated scalar parameters return 422. Supplier search matches names. Supplier products and eligible products search product names and SKUs. Orders search order numbers and filter by status, supplier_id, delivery_from, and delivery_to. Orders default to created_at descending and also support order_number, ordered_at, and expected_delivery_date sorting. UUIDs break ties. Page rows and totals come from the same authorized relation.

Order detail accepts limit (default 20, maximum 100) and offset on the nested items page. One statement retrieves the header, item count, exact aggregate total, item page, and each listed item's received_quantity and outstanding_quantity. Items are ordered by created_at and UUID. Received quantities derive from immutable batch quantities. Opening stock is separately sourced and contributes no order progress or procurement activity. The monetary total always covers every item. A page beyond the end has empty items and the complete count and total.

## Orders and prices

Submit moves a draft to ordered and validates all purchasing parents, quantities, delivery date and current terms. Retrying submit on ordered or cancel on cancelled returns the same state and timestamps after current authorization. Draft or ordered status allows cancellation only when there are no scoped receipts, checked under the order lock. Receiving takes the order-header lock before UUID-ordered listing locks to coordinate candidate stock with sales. Receiving moves ordered or partially received orders to partially received or received according to outstanding quantities. Only draft items can be removed. Submission records the order internally. [Receiving API](inventory-api.md)

An order number is PO- followed by the uppercase hexadecimal UUID. It is unique per store and avoids a counter or numbering contention. These identifiers are longer than sequential business numbers. Currency is captured from the organization at draft creation. Delivery dates accept strict YYYY-MM-DD, remain optional, and use the store's IANA timezone. A supplied date must be on or after the store-local date when written and submitted. Submission obtains one database clock instant after the relevant row locks for both the date check and ordered_at. Lead time never rewrites the selected date.

Item creation captures current supplier unit cost. An optional expected_unit_cost provides an optimistic quote check. Quantity-only PATCH retains the captured cost. To accept the latest price, send accept_unit_cost matching the current quote. Stale quotes or quantities outside current terms return 409. Submission checks the existing captured price without repricing. It atomically snapshots the current minimum, increment, and lead time with the ordered state. Future supplier-price or term changes leave submitted records intact.

Money and quantities use decimal strings, with four and three fractional digits respectively on output. Procurement uses canonical product units. Each, pack and box require whole quantities, minimums and increments. Weight and volume units accept fractional values within database scale. The chosen quantity must meet the minimum and be an exact multiple of the increment measured from zero. For minimum 1.100 and increment 0.250, the first valid order is 1.250.

The total sums exact products of ordered quantity and unit cost, then rounds once to four places. PostgreSQL numeric rounding matches ROUND_HALF_UP for these nonnegative amounts. The derived total can exceed unit-cost precision and excludes taxes, shipping and other fees.

## Lifecycle and history

An active supplier name is unique case-insensitively within its organization. Reusing an archived name creates a new UUID and preserves the original references. A supplier cannot retire while ordered or partially received orders remain. Drafts remain inspectable and cancellable after its retirement. Supplier administrators can explicitly inspect or deactivate retained supplier products after parent retirement, using all or inactive status on lists or include_inactive on detail. Default listings expose effective active terms. Supplier-product reactivation requires active parents and preserves its UUID. Supplier reactivation is deferred.

Supplier-product deactivation blocks new purchases and draft submission. Receiving honors the frozen submitted lines after the originating supplier-product relationship retires. Draft item removal and draft cancellation remain available when their purchasing references become ineligible. Deactivation preserves related flags. The catalogue guards keep open store and product orders reachable. [Catalogue lifecycle](catalogue-api.md#lifecycle-and-effective-availability)

Purchase-order reads on inactive stores require include_inactive_store=true and both org.manage and store.procurement.read. This path exposes received and cancelled orders only. Other inactive-store descendants continue to follow catalogue authorization.

## Errors and transactions

The [replenishment endpoint](replenishment-api.md) uses store-authorized
submitted order progress and current quote visibility to recommend an
operational quantity. A manager can use that quantity in ordinary draft
creation, subject to the workflow's current quote and eligibility checks.

Errors use detail.code and detail.message. Missing and invisible resources return the same 404. Visible scopes denied by permission return 403. Recognized state, quote, and uniqueness conflicts return 409. Input validation returns 422. Recognized transient database errors return 503 and unexpected failures return generic 500. Expected integrity errors are translated after rollback by SQLSTATE and named constraint. SQL and connection diagnostics remain private.

Services own commits and rollbacks. [Procurement locking](../decisions/019-procurement-locking.md) explains how order writes coordinate with catalogue and supplier retirement. The [database schema](database-schema.md#procurement-tables) documents storage and constraints.
