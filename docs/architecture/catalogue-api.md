# Organization and catalogue API

Milestone 4.1 exposes tenant-scoped management under /api/v1. Authenticate with an access token issued by the existing authentication API. The [authentication architecture](authentication.md#exact-permission-grants) is authoritative for the role grants. The [database schema](database-schema.md) remains the reference for persistent fields and constraints.

## Endpoints

In the table, O is /organizations/{org_id} and S is O/stores/{store_id}. All GETs and PATCHes return 200. Creates return 201 with the resource and a Location header containing its API path. Deactivations return 204 with an empty body.

| Resource | Collection | Detail | Lifecycle |
| --- | --- | --- | --- |
| Organizations | GET /organizations with org.read per row | GET O with org.read. PATCH O with org.manage. | Initial provisioning uses the existing operator CLI. |
| Stores | GET O/stores with org.read plus store.read per row. POST O/stores with org.manage. | GET S with store.read. PATCH S with store.manage. | POST S/deactivate with org.manage. |
| Categories | GET O/categories with org.catalog.read. POST O/categories with org.catalog.write. | GET and PATCH O/categories/{category_id} with org.catalog.read and org.catalog.write respectively. | POST detail path + /deactivate with org.catalog.write. |
| Products | GET O/products with org.catalog.read. POST O/products with org.catalog.write. | GET and PATCH O/products/{product_id} with org.catalog.read and org.catalog.write respectively. | POST detail path + /deactivate with org.catalog.write. |
| Store products | GET S/products with store.catalog.read. POST S/products with store.catalog.write. | GET and PATCH S/products/{store_product_id} with store.catalog.read and store.catalog.write respectively. | POST detail path + /deactivate or /reactivate with store.catalog.write. Reactivation returns 200 with the existing listing. |

An organization administrator inherits store permissions within their organization. Other callers need a store grant for the individual store. Users with organization membership and no store grants get an empty ordinary store list. Organization membership still permits shared catalogue reads under the existing grants.

## Request and response fields

Responses expose id, is_active, created_at, and updated_at, plus the resource's public fields below. UUIDs are JSON strings and timestamps are ISO 8601 strings with timezone information.

| Resource | Required on create | Optional nullable on create | PATCH fields | Additional response fields |
| --- | --- | --- | --- | --- |
| Organization | — | — | name, business_type | name, business_type, currency_code |
| Store | name, code, timezone | address | name, address | organization_id and all create fields |
| Category | name | description | name, description | organization_id and all create fields |
| Product | category_id, sku, name, unit_of_measure, is_perishable | barcode, description, default_shelf_life_days | category_id, name, barcode, description, default_shelf_life_days | organization_id and all create fields |
| Store product | product_id, selling_price, reorder_point, safety_stock | max_stock | selling_price, reorder_point, safety_stock, max_stock | organization_id, store_id and all create fields |

PATCH requires at least one field. Omitted fields retain their values. Explicit null clears fields listed as nullable. Extra fields, null for required fields, and updates to immutable fields return 422. Paths determine resource ownership. Store-product assignment uses product_id, and operations on an existing listing use store_product_id. A conflict on an already assigned product uses the existing uniqueness rule for both active and inactive rows.

Store codes and SKUs are trimmed and uppercased. Names are trimmed, and category name uniqueness is case-sensitive within the organization. Store codes and timezones, organization currency, and product SKUs, units, and perishability are immutable through these APIs. Product category references must target an active category in the same organization. A supplied shelf life must be a positive integer. The schemas follow the existing business-type and unit allowlists.

Timezones use IANA keys such as Asia/Colombo and UTC. Windows obtains timezone data from the existing Psycopg lock dependency. Linux hosts, WSL installations and CI runners need system zoneinfo data available to Python. The API's Python slim Bookworm base image installs the Debian timezone package. A store validation test checks representative keys on any runner that executes the suite. [Python base image recipe](https://raw.githubusercontent.com/docker-library/python/master/3.12/slim-bookworm/Dockerfile)

Price and quantity inputs are decimal strings such as "12.3400" and "1.250". The API rejects JSON numbers, exponent notation, negatives, non-finite values, and values that exceed the database precision or scale. Price responses use four fractional digits. Quantity responses use three. Monetary values use the organization's currency and quantities use the product's canonical unit. Threshold validation uses the combined stored and submitted values. If present, max_stock must be at least both reorder_point and safety_stock.

## Pagination and search

Lists accept limit (default 20, maximum 100), offset (default 0), sort, order (asc or desc, default asc), and q. The q value must contain 1–200 characters and at least one nonblank character. It performs a case-insensitive substring search. Percent, underscore, and backslash are treated literally. Invalid filters, unsupported sorts, and repeated scalar query parameters return 422.

| Collection | Default sort | Allowed sorts | q fields | Other filters |
| --- | --- | --- | --- | --- |
| Organizations | name | name, created_at | name | business_type |
| Stores | name | name, code, created_at | name, code | status |
| Categories | name | name, created_at | name | status |
| Products | name | name, sku, created_at | name, SKU, barcode | status, category_id, unit_of_measure, is_perishable |
| Store products | sku | sku, selling_price, created_at | linked product name, SKU, barcode | status, product_id |

List responses contain items, total, limit, and offset. The matching UUID is an ascending tie-breaker for every sort. A single statement derives items and total from the same tenant-scoped, authorized and filtered relation. An offset beyond the final result still returns the matching total. Separate page requests can observe intervening writes.

## Lifecycle and effective availability

Active-only lists are the default. The status filter accepts active, inactive, and all. On detail routes for stores, categories, products, and listings, include_inactive=true opts into inspecting inactive rows. Store inspection and non-default store status filters require org.manage. Inspection covers the store record and grants no access to descendants of an inactive store. Inactive organizations are hidden.

Categories, products, and listings can be inspected within the applicable active parent scopes using the read permissions in the table. Active store-product availability requires the organization, store, category, product and listing to all be active. An active database flag on a descendant can therefore describe a row that is unavailable for operations.

- Active products block category deactivation.
- Active listings in active stores block product deactivation. Listings under inactive stores do not block it.
- Store deactivation preserves listing identities, configuration, grants and the stored active flags.
- Listing deactivation preserves the row and its identity. Reactivation restores the same ID, requires active parents, and returns the existing resource if it is already active.
- Repeated deactivation succeeds only within the action's authorized scope. Category, product and store reactivation are deferred. Future store reactivation must validate retained listings before restoring access and must keep listings for inactive products or categories unavailable.

Procurement adds retirement checks. Stores with draft, ordered or partially
received orders cannot be deactivated. Listings and products with ordered or
partially received items cannot be deactivated. Draft items can retain an
ineligible listing and remain removable. Supplier-product relationships alone
do not block product deactivation. [Procurement lifecycle](procurement-api.md#lifecycle-and-history)

Positive physical inventory blocks store, listing, product and category
deactivation regardless of expiry, batch status or intervening catalogue
flags. This remains true after the final receipt completes the purchase order.
Retired-store inventory history has its own read-only opt-in.
[Inventory lifecycle](inventory-api.md#boundaries-and-errors)

## Error responses

API errors use a detail object with code and message. An invalid session returns 401. A visible scope with insufficient permission returns 403. Missing and invisible resources return the same 404. Recognized lifecycle and uniqueness conflicts return 409. Invalid inputs and invalid merged thresholds return 422. Recognized connection, pool, or transient database failures return 503. Unexpected database failures, including unknown integrity constraints, and unexpected internal failures return a generic 500. Responses omit the original inputs, exceptions, SQL, and database diagnostics.

Opening stock and corrections participate in the shared organization lock. Positive physical
stock blocks retirement even when expired or quarantined. A correction to zero can remove
this blocker, and outstanding purchase orders are checked independently. Inventory reporting
requires an active store, with explicit administrative history access after retirement.
[Inventory operations](inventory-api.md)

Sales use the same organization lock and participate in the listing-before-batch
protocol. A sale or confirmed waste deduction to zero can remove the physical-stock retirement blocker. Outstanding procurement remains an independent guard. Historical
sale detail retains its price and cost snapshots when the listing retires.
[Sales and FEFO](../decisions/022-sales-fefo.md)

## Persistence and concurrency

Scoped repositories use bound SQLAlchemy expressions. Resource queries include the path organization, and store-listing queries also include the path store. Scope and authorization checks use active account, session, organization and, where applicable, store state. The service is responsible for committing or rolling back the request transaction. Expected PostgreSQL integrity errors are translated by SQLSTATE and constraint name after rollback.

[ADR-018](../decisions/018-catalogue-write-serialization.md) specifies the row locks, order, and scope of catalogue writes. The readiness endpoint continues to cover connectivity only. A production deployment still needs migration compatibility verification.
