# Operational analytics API

All six routes are read-only. O is /api/v1/organizations/{org_id} and S is
O/stores/{store_id}. Reports use the operational data already in PostgreSQL.
[Metric definitions](analytics-metrics.md) · [ADR-024](../decisions/024-operational-analytics.md)

| GET route | Permission | Extra query parameters | Response |
| --- | --- | --- | --- |
| S/analytics/overview | store.analytics.read | window_days (default 7, 0–90) | sales, waste, inventory_snapshot |
| S/analytics/daily-sales | store.analytics.read | — | buckets with daily sales metrics |
| S/analytics/waste-trends | store.analytics.read | granularity (day by default, or week) | granularity and buckets with waste metrics |
| S/analytics/waste-by-product | store.analytics.read | acquisition_currency_code (required, three uppercase letters), limit (default 20, 1–100), offset (default 0, 0–10,000) | items, total, limit, offset |
| S/analytics/waste-by-reason | store.analytics.read | — | items with one row per reason |
| O/analytics/overview | org.analytics.read | include_inactive_stores (default false) | organization-wide sales and waste |

Store routes accept include_inactive_store (default false). Historical access
to a retired store requires that flag, org.manage, and store.analytics.read.
Its overview has inventory_snapshot null. Organization reports include active
stores regardless of the caller's individual store grants. Including retired
stores requires include_inactive_stores=true and org.manage. The organization
must be active for all routes. Organization responses contain no store IDs,
counts, selectors, or breakdowns. Store routes enforce the store grant or
owning organization administrator override. Inactive listings and products
remain represented in their historical transactions.

## Periods and responses

Supply both start_date and end_date in YYYY-MM-DD, or omit both for the last
30 completed days. The start is inclusive and the end is exclusive. Empty,
reversed, unsupported early and entirely future periods fail validation. The
latest permitted end date is tomorrow, which includes today's partial
activity. Results exclude timestamps later than the database reference instant.

| Report | Maximum calendar days |
| --- | --- |
| Daily sales, daily waste trends, organization overview | 92 |
| Weekly waste trends, store overview, waste by product or reason | 366 |

Store reports use the stored IANA timezone. PostgreSQL determines the reference
local date and event-date membership using the same timezone data. Indexed
timestamp bounds conservatively cover the local date interval before exact
membership is determined. The interval may contain short, long, repeated or
skipped local dates. Organization reports use UTC for every store. A UTC
organization total can differ from the sum of store-local reports with identical
calendar-date labels.

Responses include reference_at (an ISO 8601 instant) and period with start_date,
end_date, timezone and includes_partial_day. Trend buckets are chronological
and carry start_date, end_date and is_partial. Monday-start weeks are clipped
to the reporting period. Clipped buckets and buckets containing today are
partial. Daily and weekly series have at most 92 and 54 buckets respectively.
Empty buckets have zero recorded counts and empty currency and unit groups.
Undefined ratios are null.

Product ranking includes products with a waste record in the requested
acquisition currency, including zero-cost records. It sorts by raw selected-
currency cost descending and product UUID ascending. The page total counts
matching products before pagination and is returned on empty pages. Rows and
total share a snapshot. A later page request can observe changes.

Query fields are scalar and unknown or repeated fields return 422. Boolean
flags use true or false. Authentication failures return 401. Missing or hidden
scope returns 404, and visible scope without permission returns 403. Database
timeouts return a sanitized 503 and unexpected failures a sanitized 500.
Authenticated success and error responses use Cache-Control: no-store.

## Inventory and consistency

The store overview's inventory_snapshot describes the current database
snapshot, with its own reference_at, local_date and window_days. An event-period
end date cannot move that inventory snapshot into the past. For listing
valuation, batch expiry detail and reconciliation, use the
[existing inventory API](inventory-api.md#operational-reports).

Each report starts a PostgreSQL repeatable-read, read-only transaction before
the first authentication query. Signing and session expiry are evaluated at
the report reference instant. Authentication, grants, scope, sales, waste,
stock and page totals reflect the same snapshot. Revocations committed after
that snapshot can affect a subsequent request. The request session rolls
back and releases its connection on success or failure. Transaction settings
apply only to that report, and other routes retain READ COMMITTED.
