# Sales recording and history

S is /api/v1/organizations/{org_id}/stores/{store_id}. Sales record live stock
deductions through transactional FEFO. Sales histories are immutable through
application services.

| Endpoint | Permission | Result |
| --- | --- | --- |
| POST S/sales | store.sales.record, plus store.catalog.write for below-list prices | 201 new sale, 200 identical retry, both with a Location and full detail |
| GET S/sales | store.sales.read | Paginated sale summaries |
| GET S/sales/{sale_id} | store.sales.read | Complete sale detail |

## Recording a sale

Send exactly one Idempotency-Key using 1 to 128 ASCII letters, digits, periods,
underscores, tildes or hyphens. The streamed body limit is 64 KiB. A body
contains optional external_reference (trimmed, nonblank when supplied, up to 100
characters) and 1 to 50 items with distinct store_product_id values. Each item
requires positive decimal-string quantity and decimal-string expected_list_price.
Optional unit_selling_price defaults to expected_list_price. Count units require
whole quantities. Weight and volume support three fractional places. Prices
support four fractional places.

New sales require active organization, store, listing, product and category.
The locked listing supplies the list price. A stale expected price returns 409
stale_list_price. Selling price must be between zero and list price. A below-list
price requires store.catalog.write in addition to store.sales.record. This is
the initial manual-discount policy. No discount-specific permission is assigned.
Ordinary recording includes selling at the list price of a zero-price listing.
The organization supplies the selling currency.

The authenticated actor records the sale at the final database clock instant.
This recorded instant defines the store-local business date, even when commit
follows midnight. The transaction number is SAL- plus the 32 uppercase
hexadecimal digits of the sale's UUID. External references are descriptive and
searchable and do not independently prevent duplicate physical sales.

## FEFO, locking and failures

Sale allocation draws from positive, available, non-expired balances in
operational catalogue scope. FEFO orders by expiry date ascending with nulls
last, receipt timestamp ascending, then batch UUID. Listing locks stabilize
the candidate set before selection. Selected batch rows lock in UUID order.
The whole sale fails if any item cannot be fulfilled. The allocation cap is
200 for the whole sale, with no partial fulfilment at the limit. Candidate
prefix reads are bounded. When the allocation limit is reached, an aggregate
eligibility query distinguishes fragmentation from insufficient sellable stock.

The sale commits its items, allocations, negative SALE movements, balances
and zero-balance closure events together. Closure is terminal and does not
create a lifecycle request. Midnight during a lock wait causes a bounded
replan under a savepoint that releases candidate batch locks while retaining
listing locks. See [sales and transactional FEFO](../decisions/022-sales-fefo.md).

Expected conflicts include insufficient_sellable_stock, sale_allocation_limit,
stale_list_price, inactive_inventory_resource, inventory_business_date_changed,
invalid_inventory_state and idempotency_conflict. Malformed requests and invalid
selling prices return 422. Oversize bodies return 413. Hidden scopes return
404 and inadequate grants in a visible scope return 403. Unexpected and transient
database errors produce sanitized 500 and 503 responses respectively.

## Idempotency and history

Keys are scoped to organization, store, actor and the sales operation. The
persisted version selects the canonical fingerprint algorithm. The fingerprint
normalizes text and decimal values, sorts items by listing identity, and
treats omitted or null actual price the same as supplying the expected list
price. It includes the expected price and excludes prices read from current
catalogue state and server-generated data. Separate keys or actors can record
the same physical sale. There is no automatic key expiration.

An identical retry returns historical prices and allocations before applying
current price, catalogue or eligibility checks. The caller still needs an
active scoped store, current recording permission, and discount permission if
the original sale was discounted. Subsequent stock deductions, expiry, closure
and listing retirement do not change the returned record.

History uses default limit 20, maximum 100 and offset pagination, with default
sold_at descending and ascending UUID tie-breaker. Filters include exact
transaction_number, literal q on transaction number/reference, recorded_by,
store_product_id, product_id and the timestamp range [sold_from, sold_to).
Timestamp bounds require an offset. Product and listing filters select sales
containing a matching item, and totals always represent the complete sale.
The page, count and financial amounts share one database statement.

A summary returns id, organization_id, store_id, recorded_by, transaction_number,
external_reference, currency_code, sold_at, created_at, item_count and financial
totals. Detail adds items ordered by listing UUID and allocations ordered by
their recorded sequence. The response includes historical unit prices and
cost, currency and provenance on every allocation. Write limits also bound
detail size. Listing retirement preserves history. Retired-store history
requires include_inactive_store=true, org.manage and store.sales.read, like
other administrative history paths.

## Financial interpretation

Revenue and list-price value sum quantity times the corresponding historical
unit selling or list price. Discount is unrounded list-price value minus
unrounded revenue. COGS sums allocated quantity times historical batch cost,
grouped by historical receipt currency. Gross profit subtracts unrounded COGS
from unrounded revenue when every cost currency matches the selling currency.
Gross profit margin is unrounded gross profit divided by unrounded revenue
times 100. Currency incompatibility gives null gross profit and margin.
Compatible zero-revenue sales retain gross profit with a null margin.

The API returns decimal strings to four places for monetary totals and
margin, rounded once at the final boundary, half up. Estimated acquisition
costs can produce estimated profitability. Gross profit excludes taxes,
payment fees, operating expenses and other unmodelled costs. Currency
conversion is outside this workflow.

Waste deductions take the same listing lock before locking a batch. A sale sees waste committed before it obtains that listing lock and recomputes eligibility from the resulting balance. [Waste API](waste-api.md)

Period sales totals and store-local daily buckets reuse historical item and allocation values. See the [operational analytics sales definitions](analytics-metrics.md#sales).

A manager can apply an advisory listing markdown using the authorized applied-price workflow. [Discount recommendation](discount-recommendation-api.md)
