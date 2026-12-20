# ADR-023 - Waste recording and transactional inventory deduction

## Decision

Record confirmed disposal for one exact batch. Use scoped batch and
historical actor references, structured reasons and historical acquisition
cost, currency and provenance. The database clock supplies the event
instant after lock waits and the store-local date governs the expired
reason. Expense comparisons use direct acquisition cost, rounded at the
response boundary. See the [waste API](../architecture/waste-api.md).

Revision 0007 adds waste_records, a stored generated ledger delta and a
restrictive composite movement FK that matches tenant, store, batch, record,
negative quantity, actor and event instant. A partial unique index limits
each record to one movement and the service creates exactly one. Waste
deductions, WASTE movements, the cached balance and terminal closure
events commit together. Waste-specific idempotency preserves immutable
results and uses the same active-store replay policy as inventory.

## Locking and migration

Reuse ADR-022. Lock the user and session FOR UPDATE, the active organization
and applicable memberships FOR SHARE, the exact listing FOR NO KEY UPDATE,
then the batch FOR UPDATE. The helper resolves the batch listing before
locking and refreshes the selected batch. New deductions require an active
catalogue. Replay looks up the historical key before new-write eligibility.
Same-user and same-listing writers serialize. Different users can progress
on independent listings. The guarantee covers cooperating application
writers. Privileged SQL can bypass the protocol.

Receiving retains its order-header lock before listing locks, and no waste
path takes supplier or order locks. The catalogue exclusive organization lock
coordinates retirement. A legitimate deduction to zero clears the physical
stock blocker when the other independent guards allow retirement.

Downgrade locks waste_records and inventory_movements in waste-write order
with ACCESS EXCLUSIVE before representability checks. Retained waste records
and waste-linked movements reject downgrade before changes. A compatible
downgrade restores the exact 0006 movement constraints. Earlier migrations
and ledger history are preserved. [Sales and FEFO](022-sales-fefo.md)
