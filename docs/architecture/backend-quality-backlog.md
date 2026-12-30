# Backend quality backlog

BQ-01 reviewed the four intelligent backend milestones at
`d63e41622495b05a6fada5c57b0420b8756b51b3`. No critical finding was confirmed.
Keep implementation approval and release gates separate. See the
[current project status](../PROJECT_STATUS.md) for verified results.

## High priority

| ID | Classification | Work and release gate |
| --- | --- | --- |
| BQ-H01 | Missing production capability | Bound authentication request sizes and work, and verify rate and concurrency limits with a trusted HTTPS proxy. Required before public exposure. |
| BQ-H02 | Backend implemented, frontend and browser verification pending | Same-origin browser routes, cookie and CSRF controls are implemented. React coordination and real-browser verification remain required before persistent browser sign-in is complete. [Browser handover](authentication.md#browser-frontend-handover) |
| BQ-H03 | Missing production capability | Separate runtime and migration privileges, check schema compatibility before traffic, and exercise backup restore. Required before public deployment. |

See the [authentication deployment boundary](authentication.md#bootstrap-and-deployment-boundary),
[health design](backend-architecture.md#request-lifecycle-and-transaction-ownership),
and [database role guidance](../../README.md#roles-and-database-safety).

## Medium priority

| ID | Classification | Work and release gate |
| --- | --- | --- |
| BQ-M01 | Confirmed performance defect, resolved in BQ-02 | The receipt lookup correlates batches to the full scoped order-item key. The joint-cap fixture met both performance targets with the same quantities and fail-closed validation. See [measurement and integrity verification](replenishment-policy.md#outstanding-order-query-performance). |
| BQ-M02 | Confirmed API contract defect, resolved in BQ-03.1 | Auth routes declare the sanitized error object, handled status codes and response headers. Contract tests compare runtime responses and OpenAPI. [Auth API](authentication-api.md) |
| BQ-M03 | Potential scaling risk | Measure deep sales and ledger history, mixed advice traffic, and pool wait at the proposed worker count before public capacity sign-off. |
| BQ-M04 | Missing production capability | Add sanitized diagnostics and define session-family retention, account recovery, and incident revocation and signing-key rotation before public deployment. |
| BQ-M05 | Confirmed performance defect, resolved in BQ-02.1 | Scan eligible order headers once and probe each for the scoped listing item. The deep-history fixture met both performance targets with the same quantities and validation. Measure representative stores before public capacity sign-off. [Guarded plans](replenishment-policy.md#bq-021-open-order-selection) |
| BQ-M06 | Account lifecycle limitation | Re-enabling a user can make an unexpired, unrevoked session eligible again. A future disable workflow must lock the user and revoke sessions transactionally. [Session lifecycle](authentication.md#credentials-and-session-lifecycle) |

See the [auth routes](../../backend/app/api/v1/auth.py),
[session lifecycle](authentication.md#credentials-and-session-lifecycle), and
[replenishment plans](../../backend/tests/integration/test_replenishment_limits.py).

## Low priority

| ID | Classification | Work |
| --- | --- | --- |
| BQ-L01 | Confirmed documentation drift and optional cleanup | Update stale auth error and inventory wording then review unused auth factories and repository dependency direction when those files are in scope. |
| BQ-L02 | Confirmed exploration advisory and missing image scan evidence | Track the optional Pillow advisory and verify the final deployment image for Python and OS advisories. The exploration dependency is outside the operational backend. |

See [the Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).

## Deferred post-MVP improvements

**BQ-D01** is optional work driven by demonstrated demand. Defer background
workers, distributed caching, M5 ingestion, model retraining and advanced
inventory or pricing optimization. See the
[post-MVP plan](WasteWise_AI_Project_Plan_Updated.md#post-mvp-extensions).
