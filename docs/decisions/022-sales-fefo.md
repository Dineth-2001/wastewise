# ADR-022 — Sales recording and transactional FEFO

## Decision

Record sales and historical item prices in sales and sale_items. Allocate to
exact scoped batches in sale_allocations, storing batch acquisition cost,
receipt currency and cost provenance. A generated negative ledger delta is
part of the restrictive movement-to-allocation foreign key. Every allocation
has one negative SALE movement through transactional service enforcement.
Amounts use exact aggregates and currency-separated acquisition costs.
Use a guarded quoted list price and the existing store.catalog.write grant
for below-list transactions. See the [sales API](../architecture/sales-api.md).

## Coordination

Acquire user and session FOR UPDATE, organization and applicable memberships
FOR SHARE, then participating store-product listings FOR NO KEY UPDATE in
ascending UUID order. Acquire selected batch rows FOR UPDATE in ascending
UUID order and refresh ORM state. Procurement receiving acquires its order
header lock before listing locks. Opening stock, adjustments, quarantine,
release, and sales also take listing locks. No participant takes order or
supplier locks after a listing lock. The listing mode is compatible with
implicit FK key-share locks. Catalogue retirement retains its exclusive
organization lock. Future waste recording must acquire listing locks before
batch locks.

A sale selects its FEFO candidates only after all its listing locks are
held. The engine explicitly uses PostgreSQL READ COMMITTED so each candidate
statement sees fresh committed state after lock waits. A cooperating writer that commits before the relevant listing lock is
reflected in the fresh candidate query. A writer arriving later waits for
the sale transaction. This guarantee covers participating application writes.
Privileged direct SQL that bypasses the protocol is outside it. Independent
listings can progress for different users, and same-user or same-listing
writes serialize.

Candidates are ordered by expiry ascending with nulls last, received_at and
UUID. The batch UUID lock order is independent of allocation sequence.
If local date changes after batch waits, roll back the candidate savepoint,
expire ORM state and replan once. Listing locks remain held. A second date
change rejects the complete sale. All allocations must be eligible at the
final recorded database instant, which determines the business date.
Status events record zero-balance closure in the sale transaction.

## Migration and operational boundaries

Revision 0006 adds three tables for a total of 22 and extends the existing
movement table. Earlier revisions and existing movements retain their data.
Downgrade takes table locks and rejects any retained sales or SALE movements
before making schema changes. Compatible inventory history can round-trip.

Receipt and adjustment semantics, lifecycle replay, and physical-stock
retirement guards retain their existing behavior. Live recording deducts
stock. Future historical demand imports require separate semantics.

Waste recording now participates in the listing-before-batch protocol. Committed waste changes the available balance in a later sale's candidate set. [Waste recording](023-waste-recording.md)
