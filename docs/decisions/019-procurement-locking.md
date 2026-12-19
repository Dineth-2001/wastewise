# ADR-019 — Coordinate procurement writes with catalogue lifecycle

## Status

Accepted for Milestone 4.2.

## Decision

Procurement services own transactions. The table shows the lock sequence. Acquire the required organization mode at the outset and hold locks through commit or rollback.

| Order | Rows | PostgreSQL lock mode |
| --- | --- | --- |
| 1 | Current user | FOR UPDATE |
| 2 | Current authentication session | FOR UPDATE |
| 3 | Active organization | FOR SHARE for procurement; the existing catalogue management path uses FOR UPDATE |
| 4 | Applicable organization and store membership | FOR SHARE to block role changes and deletion |
| 5 | Supplier | FOR UPDATE for supplier changes, FOR SHARE for supplier-product and order transactions |
| 6 | Existing purchase order header | FOR UPDATE for draft edits and all lifecycle actions |
| 7 | Supplier-product rows | FOR UPDATE for configuration mutations and FOR SHARE for purchase validation |
| 8 | Existing order item rows being changed or snapshotted | FOR UPDATE |

When an operation locks several rows of a resource type, use ascending UUID order. Use a scoped order read to identify the immutable supplier before taking supplier and header locks. Refresh locked entities after waits. Recheck current authorization, time validity and relevant parent state. Administrative cleanup can lock inactive references without considering them eligible to purchase.

The shared organization lock conflicts with the exclusive lock used by catalogue retirement. This stabilizes catalogue parent state while procurement validates a write, and lets catalogue checks see outstanding orders before deactivating relevant master data. Supplier retirement and ordering coordinate on the supplier lock. Quote updates and order validation coordinate on the term rows. The order header serializes draft line changes, submit and cancel. A database clock read after relevant locks keeps ordering timestamps and local business dates aligned.

## Consequences

Different authorized users can mutate independent orders in the same organization concurrently, including orders for the same supplier when neither changes shared configuration. Exclusive user and session locks still serialize writes from the same user. Catalogue operations can wait behind procurement, so keep transactions short.

Receiving and cancellation coordinate on the same order header. Receiving uses frozen costs and skips supplier and supplier-product locks. Submitted costs and terms remain valid after supplier-product retirement. Database maintenance must coordinate with these application lifecycle rules. [Receiving locking](020-inventory-receiving.md) · [Catalogue locking](018-catalogue-write-serialization.md) · [Procurement API](../architecture/procurement-api.md)

Milestone 5.2 opening stock uses no purchase-order or supplier locks and never
contributes to order progress. [Inventory operations](021-inventory-operations.md)

Receiving keeps its order-header lock and next acquires the relevant listing locks. No order or supplier locks may follow the listing stage. See [ADR-022](022-sales-fefo.md).
