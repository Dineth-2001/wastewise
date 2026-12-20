# ADR-021 ? Inventory operations and durable batch transitions

## Decision

Revision 0005 supports purchase-order and opening-stock receipts. Every batch has
mandatory scoped receipt and listing references. Source checks preserve procurement
order and item integrity through their existing composite references. Receipts
snapshot currency and batches retain cost provenance. Opening stock enters
physical inventory using RECEIVE and stays outside procurement and demand history.

Adjustments append signed movements and update the cached batch balance in the
same transaction. The expected balance is checked under the batch lock. An intervening
change that restores the same balance is undetected. The adjustment movement stores
its before and after balances, resulting status and actor-scoped idempotency record
for historical replay. Zero balance closes the batch permanently.

Quarantine and release keep physical quantities intact. Real transitions append an
event sequenced under the batch lock. A separate immutable lifecycle request row
stores both changed and unchanged outcomes, scoped to the actor, store and operation.
A restrictive composite event reference checks scope, actor and transition.
The event link determines changed and uniquely belongs to one request. There is
no automatic idempotency cleanup. Closure uses the same event history with no
lifecycle request. Receipt and opening movement establish initial state.

## Locking and reads

Services retain FOR UPDATE on user and session, then FOR SHARE on the active
organization and applicable grants. Adjustment and lifecycle operations next
lock the scoped batch FOR UPDATE and refresh it after waiting. Opening stock
uses new batches and no supplier or order locks. Implicit foreign-key key-share
locks protect references. Catalogue retirement retains its exclusive organization
lock. Different actors can write independent batches concurrently, and one actor's
writes serialize. See [catalogue writes](018-catalogue-write-serialization.md),
[procurement locking](019-procurement-locking.md) and [receiving](020-inventory-receiving.md).

Reports and FEFO share store-local eligibility. Currency-separated valuation uses
historical acquisition cost and exact numeric aggregates. Reconciliation reads
bounded batches and their movements and makes no repairs. Retired-store access
remains an explicit administrative history path.

## Migration and trade-offs

There are 19 application tables. Migration backfills only source, currency and
cost provenance for procurement receipts. The guarded downgrade locks inventory
tables and rejects opening stock, adjustments, status events and lifecycle request
records, including no-ops. Compatible procurement history can round-trip. Ledger,
event and lifecycle record immutability is enforced through application services.
See the [inventory API](../architecture/inventory-api.md) and
[database schema](../architecture/database-schema.md).

Opening stock, adjustments, quarantine and release now take scoped listing locks before writing batches. Future waste must use the same listing-before-batch protocol. See [ADR-022](022-sales-fefo.md).

Waste closure uses the same sequenced zero_balance event under the batch lock. Historical adjustment and lifecycle results remain replayable. [Waste recording](023-waste-recording.md)
