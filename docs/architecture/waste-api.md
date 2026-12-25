# Waste recording and history

S is /api/v1/organizations/{org_id}/stores/{store_id}. Waste records are
operator reports of quantities actually discarded or removed as waste.

| Endpoint | Permission | Result |
| --- | --- | --- |
| POST S/waste-records | store.waste.record | 201 new record, 200 identical retry, both with Location |
| GET S/waste-records | store.waste.read | Paginated historical records |
| GET S/waste-records/{waste_record_id} | store.waste.read | One historical record |

## Record a disposal

Send exactly one case-sensitive Idempotency-Key with 1 to 128 ASCII letters,
digits, periods, underscores, tildes or hyphens. The streamed body limit is
16 KiB. Send batch_id, positive decimal-string quantity (three fractional
places at most), reason, and optional notes. Each, pack and box require whole
quantities. Weight and volume can use fractional quantities.

New deductions require an active organization, store, listing, product and
category. Available and quarantined batches with enough physical stock can be
deducted. The operation deducts only the selected batch, including when a
different lot has enough stock. Partial deductions preserve status. Complete
deductions close the batch and append a sequenced zero_balance event. A closed
batch is terminal. Opening quantities and cost snapshots remain intact.

| Reason | Validation |
| --- | --- |
| expired | The batch must have an expiry date earlier than the store-local event date. |
| spoiled | Observed spoilage. Notes optional. |
| damaged | Observed damage. Notes optional. |
| quality_issue | Observed quality issue. Explanatory notes required. |
| other | Another observed disposal reason. Explanatory notes required. |

Supplied notes are trimmed, nonblank and limited to 2,000 characters.
The expiry date itself is valid through that entire local day. Spoilage,
damage and quality issues can occur before expiry or on undated stock.
Expiry and quarantine describe inventory conditions. A waste record reports
actual disposal. Stock adjustments record count corrections. Reasons reflect operator observations and can leave the underlying
cause unresolved.

The database clock provides wasted_at after the listing and batch locks.
The store's IANA timezone determines the local event date for the expired
reason, including when a lock wait crosses midnight. Waste, its WASTE
movement, and any closure event share the same instant. This records the
operational report time, which can differ from the physical disposal time.
The date-only policy provides no food-safety guarantee.

## Ledger and acquisition cost

The same transaction writes a waste record, a linked negative WASTE movement,
the cached batch balance and any closure event. Each movement matches the
exact batch, negative quantity, actor and instant. Reconciliation includes
the new deltas and remains read-only. See [ADR-023](../decisions/023-waste-recording.md).

Waste cost is quantity times historical unit acquisition cost. The service
copies cost and provenance from the locked batch and currency from its
historical receipt. The response calculates waste cost with exact arithmetic
and rounds once to four decimal places, half up. Acquisition currency is
preserved. Estimated acquisition costs produce estimated waste costs. The
measure represents direct inventory acquisition cost. Total business loss,
lost sales revenue and lost gross profit are separate concepts.

## Replay and history

The key is scoped to organization, store, actor and the waste operation.
The versioned fingerprint normalizes the exact batch UUID, three-place
quantity, reason and notes. Omitted and null optional notes are equivalent.
Identical retries require current authentication, permission and active
store scope, then return the original record and movement even after later
deductions, expiry, batch closure or listing retirement. A failed transaction
leaves no completed key. Distinct actors or keys can duplicate a physical
disposal while enough recorded stock remains. Keys have no automatic expiry.

Responses contain id, organization_id, store_id, store_product_id, batch_id,
recorded_by, quantity, reason, notes, unit_acquisition_cost,
acquisition_currency_code, acquisition_cost_origin, waste_cost, wasted_at,
created_at and movement_id. The list defaults to limit 20 and caps at 100.
Use offset pagination with wasted_at descending and ascending UUID tie
breaks. The order parameter also accepts asc. Filters are product_id,
store_product_id, batch_id, reason, recorded_by, acquisition_currency_code,
and explicit-offset [wasted_from, wasted_to) bounds. Rows, totals and
movement references use one statement. Retired-store history requires
include_inactive_store=true, org.manage and store.waste.read.

Expected conflicts include insufficient_physical_stock, batch_closed,
invalid_waste_expiry_reason, inactive_inventory_resource and
idempotency_conflict. Validation returns 422, oversized streams return 413,
and invisible scopes return 404. The common error handler sanitizes database
failures. A missing movement on a selected historical record produces a
generic 500. Records are immutable through the application. Reversals
and historical imports remain outside this workflow.

## Projection and analytics

The [waste projection API](waste-projection-api.md) estimates expiry outcomes
from a listing's current inventory and recorded-sales forecast. Confirmed waste
is the operator-recorded disposal and actual inventory movement described here.

Expiry alone is insufficient evidence of a positive waste label. Waste
records represent operator-reported disposal outcomes. A missing record
can reflect an incomplete outcome, particularly while a batch stays in
inventory, and cannot establish zero future waste. Keep historical imports
distinct from live deductions and retain the estimated acquisition cost
provenance in future analytical data. Features must be available at the
prediction instant. Later disposal outcomes belong in labels and must
stay out of earlier features.

Store and organization reports use confirmed waste records for counts, acquisition costs and trends. See the [operational analytics waste definitions](analytics-metrics.md#waste).
