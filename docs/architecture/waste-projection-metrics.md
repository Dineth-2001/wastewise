# Expiry simulation and metrics

The projection is a deterministic scenario using the current batch balance
and an on-demand sales forecast. Confirmed waste is a separate operator
record with an actual inventory deduction and a ledger movement.
[Confirmed waste API](waste-api.md)

## Snapshot and input

Classify positive physical balances by priority. A batch expiring before
today is already expired, including when quarantined. Other quarantined
batches are excluded separately. Positive available batches with expiry
today or later, or with no expiry, enter the simulated pool. Closed and
depleted stock is outside the positive snapshot. The three quantities
reconcile to physical inventory.

The existing forecast requires recorded sales on seven consecutive eligible
completed store-local dates. Stockouts and incomplete transaction capture can
censor the forecast. The first effective daily quantity is the whole-day
estimate less today's recorded sales, floored at zero. The query aggregates
sale items through the reference instant. An empty query means zero recorded
sales with unverified completeness. The adjustment is an intraday heuristic.
Starting inventory already reflects committed sales, so recorded sales only
adjust the forecast input.

## Simulation

Normalize each whole-day forecast to three decimal places using round-half-up.
Keep aggregate quantities and simulated allocations in Decimal. A future
model's fractional forecasts for count units remain fractional expected
quantities. Operational inventory and sales still enforce whole counts.

Sort the sellable balances by expiry, receipt timestamp, and UUID. Null expiry
sorts last. Allocate each day's effective forecast from the front of the queue,
then remove residual balances expiring that day as projected expiry waste.
This permits sales on the expiry date, including the last date of the window.
Record unmatched forecast sales as unfulfilled. The algorithm sorts in
`O(B log B)` and sweeps the queue in `O(B + H)` time for `B` batches and
`H` days. It holds `O(B + H)` simulation data.

Batch outcomes are `consumed`, `expiry_evaluated` for positive expiry
waste, `unresolved_expiry` for positive dated stock remaining after the
window, and `remaining_non_expiring`. Excluded batches have a null projection.
The model assumes no future receipts, transfers, adjustments, quarantine
releases, markdown effects, or other demand and stock interventions.

For each simulated batch and the sellable product pool, starting quantity
equals projected sold plus projected expiry waste plus remaining quantity.
For each forecast date and the full window, effective forecast equals
projected sold plus unfulfilled forecast. Each daily ending balance carries
forward to the next day. Unavailable outcomes have no simulated totals.

## Financial and quantity metrics

| Metric | Definition |
| --- | --- |
| Projected expiry waste | Sum of residual units removed at end of their expiry date in the window |
| Unfulfilled forecast | Sum of effective daily forecast quantities with no eligible stock to fulfill them |
| Remaining sellable quantity | End-of-window sellable units, split into unresolved dated and non-expiring stock |
| Projected waste share | 100 × projected expiry waste ÷ starting sellable stock, null when the starting pool is empty or the projection unavailable |
| Projected expiry acquisition-cost exposure | Sum of projected expiry quantity × historical batch unit acquisition cost |
| Already expired acquisition-cost exposure | Sum of current already expired quantity × historical batch unit acquisition cost |

Quantities are fixed three-decimal strings and the percentage is rounded
half-up to two decimals. Value groups preserve the acquisition currency on
the original receipt and the historical batch provenance `purchase_order`,
`documented`, or `estimated`. Compute quantity-cost products exactly before
grouping and round the displayed currency totals and origin subtotals
independently half-up to four decimals. The estimated-cost indicator includes
zero-cost contributions from estimated batches. Amounts in different
currencies stay separate.

The percentage is a scenario share. Neither that share nor acquisition-cost
exposure measures actual losses, savings, waste reduction, or a calibrated
probability. The sales baseline was selected with simulated data and real-world
projection accuracy has yet to be established.
[Synthetic forecast evaluation](../../ml/reports/mvp_forecast_evaluation.md)
