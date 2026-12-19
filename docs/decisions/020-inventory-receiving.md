# ADR-020 — Receive submitted orders into batches and an append-only ledger

## Status

Accepted for Milestone 5.1.

## Decision

Use a permanent receipt per delivery and a new batch identity for every submitted batch entry. Purchase order and item references are mandatory. Composite keys connect the same tenant, store, submitted order and listing. Every batch starts with equal original quantity, cached physical quantity and opening RECEIVE delta, and the movement uses the receipt actor and instant. A partial unique index permits at most one RECEIVE movement per batch. The service ensures an opening movement exists and maintains current_quantity as the sum of movement deltas. The ledger is append-only through application services. Privileged direct SQL access is outside that immutability guarantee.

Persist idempotency on the receipt, scoped to organization, store, actor and receiving. The versioned canonical SHA-256 fingerprint, historical outcome and batch IDs survive retries. A same-key replay checks current permissions and resource scope. Different actors are independent. Validation, creation, order status and idempotency commit atomically in one service-owned transaction.

Derive ordered progress from immutable initial batch quantities. Store a historical outcome on each receipt while the purchase order reflects its latest status. Copy submitted unit cost and use the frozen order currency. Current supplier terms do not determine receipt eligibility. Use the store-local receipt and expiry date policy documented in the inventory contract.

## Lock order

| Order | PostgreSQL mode |
| --- | --- |
| Current user, then current session | FOR UPDATE |
| Active organization | FOR SHARE |
| Applicable organization and store memberships | FOR SHARE |
| Scoped purchase order | FOR UPDATE |
| Receipt key | Scoped lookup and unique insert while the previous locks are held |

Recheck the authenticated session after the order wait and before commit. A new statement reads accumulated quantities after obtaining the order lock. The receiving service does not lock supplier rows or supplier-product terms. Usual foreign-key inserts acquire key-share protection on their referenced keys. Receipt references target the order and user already locked by this transaction. Batch references target the new receipt and frozen order items. Ledger references target the new batches and actor. No acquisition takes a supplier lock after the order lock. Catalogue retirement acquires its existing exclusive organization lock at the start of its transaction.

All catalogue retirement paths check positive physical stock independently of expiry, status or intermediate active flags. Receiving and retirement resolve in lock order, including when a final delivery ends the outstanding-order blocker. Cancellation and receiving mutually exclude each other through the order header lock and the check for actual receipts.

## Consequences

Independent orders can progress with different users. The existing exclusive user and session locks can serialize operations from the same user. Same-order writes wait while the receipt is assembling and validating. Bound each request to keep the transaction short. Future adjustment, inventory depletion or receiving from a different source needs its own design. Keep receipt references and foreign keys required until an approved source model exists. [Inventory API](../architecture/inventory-api.md) · [Catalogue locking](018-catalogue-write-serialization.md) · [Procurement locking](019-procurement-locking.md)

Milestone 5.2 implements the receipt-source extension approved in
[ADR-021](021-inventory-operations.md). Opening stock has no procurement
references and shares the opening RECEIVE movement type. Procurement references
remain mandatory for purchase-order receipts and their batches.

Receiving orders its scoped listing locks by UUID after locking the purchase order. This coordinates new batches with sales candidate selection. See [ADR-022](022-sales-fefo.md).
