# Inventory API

The API records purchase-order deliveries and opening stock, supports batch corrections and status changes, and exposes history and operational reports. All operations use the existing bearer authorization and versioned store scope. S below means /api/v1/organizations/{org_id}/stores/{store_id}. [Permission matrix](authentication.md#exact-permission-grants)

| Endpoint | Permission | Success |
| --- | --- | --- |
| POST S/purchase-orders/{order_id}/receive | store.inventory.receive | 201 for a new receipt, 200 for an identical replay. Both return the receipt and its Location. |
| GET S/inventory/receipts | store.inventory.read | 200 with receipt headers, currency and complete batch counts |
| GET S/inventory/receipts/{receipt_id} | store.inventory.read | 200 with a receipt header, complete batch count and paged batches from one statement |
| GET S/inventory/batches | store.inventory.read | 200 with batch records |
| GET S/inventory/batches/{batch_id} | store.inventory.read | 200 with one batch record |
| GET S/inventory/movements | store.inventory.read | 200 with ledger entries |

Inventory staff can receive under their existing grant. Receiving checks the active organization and store and resolves order items, catalogue products, categories and listings within that scope. Inventory reception neither reprices items nor consults current supplier terms. Submitted lines can be received after the supplier-product relationship is retired.

Inventory reads in active stores retain historical rows even when zero-stock listings, products or categories have been retired. On a retired store, include_inactive_store=true is an inventory-history opt-in and requires org.manage as well as store.inventory.read. That read permission provides no authorization for receiving, replay, or other inactive-store descendants.

## Receive request and result

Send one Idempotency-Key header and a JSON object. Optional delivery_reference is limited to 100 characters and optional notes to 2,000. Text is trimmed and must be nonblank when provided. The body can include up to 50 distinct order item groups in items. Each group has purchase_order_item_id and 1–20 batches. Each batch has a required batch_number of at most 100 characters, a required decimal-string quantity, and optional manufactured_date and expiry_date. A receipt can contain at most 100 batches in total. A receive-only body reader returns 413 for more than 256 KiB, including streamed requests. Extra fields and repeated order item IDs return 422.

The result includes receipt ID, tenant and store IDs, order and supplier IDs, actor, received_at, delivery reference, notes, currency, historical order_status_after, batch count, and all accepted batches. Each accepted batch includes its own UUID, scope and source IDs, original quantity, unit cost, lot number, and dates. Repeated lot numbers produce separate rows, including identical batch entries in one request. The POST result excludes the mutable balance, current expiry and current order status so a replay preserves the original result after subsequent deliveries.

A receipt can add stock to an ordered or partially received order. Across all receipts, the immutable initial quantities determine received and outstanding quantities per purchase order item. Individual receipt quantities can be smaller than supplier minimums or increments. Receipt quantities cannot exceed what remains on any line. When every order item is complete the order becomes received. Other successful deliveries leave it partially received. Cancellation checks actual scoped receipts under the order lock and fails if any exist.

Quantities use decimal strings and serialize to three fractional digits. Each, pack and box quantities must be whole per batch. Weight and volume allow fractional units within scale. Unit cost comes from the submitted item's frozen cost and serializes to four places. The order's currency snapshot applies to the whole receipt. Processing is internal to WasteWise.

## Idempotency

The key must be a single case-sensitive value with 1–128 ASCII characters from letters, digits, period, underscore, tilde and hyphen. The receipt stores it within the organization, store, receiving user and receiving operation. A new session for that user can replay the key after passing current authorization. Two different employees can independently record the same physical delivery. Delivery references remain descriptive.

Fingerprint version 1 hashes an unambiguous JSON array containing the receiving operation, order UUID, optional receipt fields, sorted item UUID groups and sorted batch records. The fields use normalized decimal strings, ISO dates and trimmed text. Omitted and explicit null optional fields are equivalent. Repeated batch entries remain present in the canonical representation. The persisted version selects the canonicalization algorithm for existing receipts. An unknown version fails safely.

After authorization and the scoped order lock, look up the key before applying new-receipt state and date rules. An identical key and fingerprint return the original receipt and batch identities, dates and result with 200, even after order completion. A different request under that key returns 409. Receipt, key, batches, movements and status changes commit together. A failed transaction leaves no completed key. Key and fingerprint stay with the receipt and are excluded from responses.

## Inventory reads and expiry

Lists return items, total, limit and offset. The default limit is 20 and the maximum is 100. Sorts have an ascending UUID tie-breaker. The same authorized filter relation supplies page rows and totals, even when the offset is beyond the result set. q is literal, case-insensitive and limited to 200 characters. Repeated scalar parameters return 422.

| Collection | Filters and search | Sorts |
| --- | --- | --- |
| Receipts | purchase_order_id, received_from, received_to, q on reference or order number | received_at descending by default |
| Batches | product_id, store_product_id, receipt_id, purchase_order_id, status, received_from, received_to, expiry_from, expiry_to, q on lot number | received_at descending by default, expiry_date, batch_number |
| Movements | batch_id, product_id, receipt_id, purchase_order_id, movement_type, occurred_from, occurred_to, q on lot number | occurred_at descending by default |

Timestamp bounds require an explicit offset and use inclusive from and exclusive to. Expiry bounds are inclusive dates. Receipt detail accepts limit and offset for its batch page. Batches expose stored status, current_quantity, updated_at and derived is_expired. Movements expose batch ID, type, quantity delta, actor, notes and event timestamps.

Dates use strict YYYY-MM-DD. Perishables require an actual expiry date. Manufacture cannot follow the store-local receipt date. Expiry cannot precede manufacture or the store-local receipt date. The expiry date itself is valid through the end of that local calendar day. Each read response uses one reference instant for expiry classification. Expiry does not change physical stock, batch status or ledger rows. This date-only business policy is not a food-safety guarantee.

## Opening stock

POST S/inventory/opening-stock requires store.inventory.adjust and one Idempotency-Key.
It returns 201 for new stock and 200 for an identical replay, with the receipt and its
Location. Send required notes, optional delivery_reference, and items grouped by distinct
store_product_id. Each batch takes batch_number, positive decimal-string quantity, explicit
decimal-string unit_cost, cost_origin (documented or estimated), and optional manufactured_date
and expiry_date. Explicit zero cost is accepted. Documented is a user-declared classification
without independent documentary verification. The organization currency is snapshotted.
The same limits as purchase receiving apply, including 256 KiB, 50 groups, at most 20 batches
per group and 100 total. Organization, store, listing, product and category must be active.
Count-based units require whole quantities and perishables require an actual expiry date.
Manufacture cannot follow the local recording date and expiry cannot precede manufacture.
Opening stock can already be expired, retains its true dates, and cannot be sold while expired.

The receipt and batches have source_type=opening_stock, null procurement fields, and a
RECEIVE movement for every batch. Batch histories expose acquisition_cost_origin.
Purchase-order receipt history has source_type=purchase_order. The purchase-order receive
response and its fingerprint remain compatible. Source-specific receipt idempotency scopes
include organization, store and actor. Different keys or actors can independently duplicate
the same physical stock. Opening stock is excluded from order progress and procurement
activity. Future demand or replenishment models must exclude it from those inputs.

## Adjustments and status history

POST S/inventory/batches/{batch_id}/adjustments requires store.inventory.adjust and one
Idempotency-Key. Send signed decimal-string quantity_delta, decimal-string
expected_current_quantity, reason and notes. Reasons are stock_count_correction,
data_entry_error, unexplained_discrepancy and other. Zero and nonfinite deltas and fractional
count-unit deltas are rejected. Adjustment movements use ADJUSTMENT_IN or ADJUSTMENT_OUT.
The result includes before and after quantities, movement, reason, actor, time and resulting
status. New requests return 201 and identical retries return 200. The historical result
survives later changes, closure and listing retirement with current access to the active store.

The locked batch balance must equal the expected quantity, or the API returns 409.
Intervening operations that restore the same quantity satisfy this guard (the ABA limitation).
The result must fit the supported nonnegative balance range. Corrections can affect quarantined
or expired stock under active parents without changing quarantine or expiry classification.
At zero, the batch closes permanently and a zero_balance status event records the transition.
Verified later discoveries use opening stock under a new batch identity. Known disposal belongs
to the dedicated waste workflow planned in Milestone 6.

POST S/inventory/batches/{batch_id}/quarantine and /release require store.inventory.adjust,
one Idempotency-Key and notes. Quarantine accepts quality_hold, safety_hold, inventory_review
and other, including for expired positive stock. Release accepts hold_resolved and rejects a
transition on expired stock. Success returns 200 with batch_id, resulting_status, changed and
the original event when present. Already being in the requested positive-stock state is a
successful no-op. Changed and unchanged results are durable. After an opposite transition or
closure an identical authorized retry returns the original result. Scope includes organization,
store, actor and operation, so quarantine and release can independently use the same key.
Conflicting use within one operation returns 409. These records have no automatic expiration.
Adjustments and lifecycle operations have a streamed 16 KiB body limit. Sales
write linked SALE movements, available in movement history and reconciliation.
If a sale depletes a batch it closes with a zero_balance event. Lifecycle retries
keep their original results after sales. [Sales API](sales-api.md)

GET S/inventory/batches/{batch_id}/status-history requires store.inventory.read. List events
newest first by per-batch sequence using limit and offset. Events record status, reason, notes,
actor and timestamps. There is no initial event. Quantity-free status transitions do not add
ledger movements. Retired-store access requires include_inactive_store=true plus org.manage.
The ordinary receipt, batch and movement histories retain their existing permissions and
accept source_type filtering on their lists.

## Operational reports

GET S/inventory/summary and GET S/inventory/expiring require store.inventory.read. They return
one reference_at instant, local_date and window_days, with default 7 and allowed 0 through 90.
Both require an active store. Pagination defaults to 20 and caps at 100. Each response uses a
single statement for rows, totals and classifications.

Summary returns one row per listing, including operational zero-stock listings and anomalous
inactive catalogue listings with positive stock. Filter by product_id or store_product_id,
search product name or SKU with q and sort by product_name, sku or earliest_sellable_expiry_date.
Physical quantity counts all positive balances. Sellable requires positive, available,
unexpired stock and an active organization, store, listing, product and category. Expired and
quarantined quantities can overlap. Near-expiry is the sellable quantity due from today through
the inclusive window end. Active batch count includes positive available and quarantined
batches. Earliest sellable expiry omits undated batches. Quantities retain the listing unit.
Valuations are grouped by snapshotted receipt currency and cover physical, sellable and expired
stock. Each is calculated as the exact sum of balance times historical acquisition cost and
rounded once to four decimal places, half up. Zero-stock listings return no currency groups.
There is no currency conversion or use of a selling price.

Expiry lists positive balances in view=window (today through the inclusive window end),
view=expired, or view=non_expiring. Filter by product_id, store_product_id or status
(available or quarantined). Each row includes classification, sellability, signed
days_until_expiry (null when undated), quantity and acquisition value in its receipt currency.
Order is expiry ascending with nulls last, then receipt instant and UUID ascending.
Expiry leaves balances and status untouched. Acquisition value measures cost.
The date-only rule provides no food-safety guarantee.

GET S/inventory/reconciliation requires store.inventory.adjust and an active store. Filter by
batch_id or store_product_id and pass after_batch_id to continue. Each page inspects at most
limit batches (default 20, max 100), ordered by UUID. Return scanned_count, next_after_batch_id
and items with the cached and ledger quantities, cached minus ledger difference, opening count,
and issues. Issues include balance_mismatch, missing_opening, opening_quantity_mismatch and
invalid_lifecycle for inconsistent zero/closed state. mismatch_only may return an empty page
with a continuation. The bound is on candidate batches, and their associated movement rows
can be numerous. Reconciliation detects ledger invariant violations and never changes data.

The reusable FEFO query uses the same sellable eligibility with an explicit store-local date.
It orders by expiry ascending with nulls last, receipt instant and UUID. It provides read-only
selection for future work.

For a forecast-based expiry scenario over one listing's current batches, see
the [waste projection API](waste-projection-api.md). Its simulated expiry
quantities are separate from the current physical balances shown here.

## Boundaries and errors

Positive physical stock blocks retiring a store, listing, product or category even when expired or quarantined. Confirmed disposal uses the waste-recording API and writes linked WASTE movements. Expiry remains a derived condition. Partial-order closure, returns and receipt reversals are deferred. [Waste API](waste-api.md)

The sanitized error envelope exposes a code and message. Over-receiving, invalid order state and idempotency conflicts use 409; invalid values use 422. Missing and invisible scopes have the same 404. Recognized transient database errors return 503; unexpected failures return a generic 500. [Database constraints](database-schema.md#inventory-tables) · [Receiving transaction decision](../decisions/020-inventory-receiving.md)

Waste movement history supports movement_type=WASTE and returns waste_record_id. The linked movement participates in ledger reconciliation. [Waste API](waste-api.md)

Store-wide current inventory valuation and stock indicators are available in the [analytics overview](analytics-api.md#inventory-and-consistency). The listing, expiry and reconciliation contracts above remain available.

Expiry-aware markdowns use sellable batch balances and historical acquisition costs. [Discount recommendation](discount-recommendation-api.md)
