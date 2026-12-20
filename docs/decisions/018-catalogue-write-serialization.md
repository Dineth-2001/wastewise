# ADR-018 — Serialize management writes within each organization

## Status

Accepted for Milestone 4.1.

## Context

Active category, product, store and listing states span several rows. Restrictive foreign keys preserve tenant relationships and history. Application writes also need to enforce active-parent rules. Authorization grants and sessions can change while a mutation waits to acquire locks.

## Decision

Services own each write transaction. Repositories query and lock rows. Acquire locks in this order using PostgreSQL row lock modes.

| Order | Rows | Lock mode and purpose |
| --- | --- | --- |
| 1 | Current user | FOR UPDATE. Follow the authentication lock order and prevent user deactivation while writing. |
| 2 | Current authentication session | FOR UPDATE. Coordinate with revocation and observe the current session row. |
| 3 | Active organization | FOR UPDATE. Serialize management changes that participate in catalogue lifecycle rules within this tenant. |
| 4 | Applicable organization and store memberships | FOR SHARE. Block role updates and deletions until commit. FOR KEY SHARE would allow non-key role changes. |
| 5 | Existing resource being updated, retired, or reactivated | FOR UPDATE. Refresh and protect the exact scoped row before changing it. |

The preliminary credential and membership checks avoid locking organizations outside the caller's memberships. Reload locked ORM rows with populate_existing and read role values from PostgreSQL after lock waits. Check token and absolute session expiry after scope locks and again after target waits and flush, before commit. The locks allow a mutation that acquires the relevant grants first to finish before the grant change. When a grant change wins, the mutation sees the new permissions.

The organization lock covers product and category mutations, store deactivation, and listing assignment, update, deactivation and reactivation. Lifecycle dependency checks run under that lock. Active listings in active stores block product deactivation. Listings retained under inactive stores retain their identities and flags. Future store reactivation must validate the retained listings and keep listings for inactive products or categories unavailable.

Milestone 4.2 adds outstanding-order checks under the same exclusive catalogue
lock. Procurement takes a shared lock on the organization, which conflicts with
catalogue retirement. [Procurement locking](019-procurement-locking.md)

Receiving also takes a shared organization lock. Catalogue retirement checks
positive physical stock under its exclusive lock, including after an order
becomes fully received. [Receiving locking](020-inventory-receiving.md)

## Consequences

Writes against distinct organizations can proceed independently for distinct users. Management writes within one tenant wait behind each other even when they edit unrelated catalogue rows. Keep these transactions short. This decision covers the Milestone 4.1 management paths. Future inventory, sales and waste workflows need their own lock granularity and ordering review, where finer-grained locks may be necessary for throughput. Direct database maintenance must coordinate with the same invariant checks. [Catalogue API](../architecture/catalogue-api.md)

Milestone 5.2 keeps the exclusive catalogue lock and adds shared-organization
inventory writes. Closing a batch can remove a physical-stock blocker while
procurement guards remain independent. [Inventory operations](021-inventory-operations.md)

Sales share the organization and take listing locks. Catalogue retirement retains its exclusive organization lock and observes inventory after earlier sales commit. See [ADR-022](022-sales-fefo.md).

Waste holds the shared organization lock and the scoped listing and batch locks. A confirmed disposal to zero can remove the physical-stock retirement blocker. [Waste recording](023-waste-recording.md)
