# Expiry-aware markdown policy

The seven-date assessment starts on the store-local date of the database
reference instant. The end date is exclusive. A markdown starts at that
instant and ends at the next store-local date boundary, including on DST
transition dates. A later request reassesses current conditions.

The baseline reuses the recorded-sales forecast. Capture is unverified and
stockouts can censor recorded sales. Today's effective forecast is the
whole-day forecast less sales recorded through the reference instant, floored
at zero. Current stock already reflects those sales. The simulation uses
current sellable batches with no future receipts, transfers, adjustments,
releases, or other stock changes. Already expired, quarantined, closed, and
depleted stock is ineligible. Actual batch expiry applies regardless of the
product's perishable flag. A batch can sell on its expiry date. Positive dated
stock remaining after the seventh date is unresolved beyond this assessment.

## Decision

The first day with positive projected expiry waste determines the tier.
Waste today uses 30%, tomorrow 20%, and days two and three 10%. Risk on
days four through six returns `monitor`. With an available forecast, zero
sellable stock or zero projected expiry waste returns `no_discount_required`.
Waste share and acquisition-cost exposure describe risk. The fixed tiers
are heuristic business rules and carry no estimate of causal price response.
The physical batch cap takes precedence over forecast availability. An
unavailable forecast yields an unavailable business outcome even with no stock.

The proposed price applies to the listing, including fresher stock sold at the
markdown price. Batch detail explains the expiry risk. The manual applied
sale-line price workflow retains its authorization and stale-price checks.
An advisory response neither establishes a promotion nor determines the price
on later sales.

For urgent risk, check zero list price, then incompatible acquisition
currency, then list price below the cost floor, then the minimum markdown.
The floor is the maximum historical unit cost of every current sellable batch.
All those batches must have receipt currency matching the organization's
selling currency. The empty pool has a null floor and `no_sellable_stock`
floor status. Incompatible currency gives a null floor, COGS, and gross
profit. Exposure amounts remain grouped by original receipt currency and
cost origin. Valid estimated costs, including zero, participate and produce
an uncertainty warning. Provenance inconsistencies fail with a sanitized
internal error. Current quotes and currency conversion are outside this policy.

Round the nominal unit price upward to the four-decimal price tick and choose
the greater of that price and the floor. The price must be positive and its
exact markdown must be at least 5%. Rounding cannot exceed the tier or the
30% maximum. A valid floor-limited recommendation includes `price_floor_applied`.

## Sales targets and scenario metrics

The analytical extra demand today equals baseline waste on the earliest
positive expiry date. A second FEFO run preserves subsequent demand and
verifies zero expiry waste through that inclusive deadline. Risk on later
dates can remain. The operational additional-sales target is rounded upward
to a whole count for each, pack and box, or to 0.001 for weight and volume.
The replay uses the analytical target. The target percentage divides by
today's effective baseline forecast and is null for a zero denominator.

Both financial comparisons discount all simulated listing sales during the
intervention. `zero_uplift` reuses baseline allocations and measures the
loss from repricing those sales. `required_sales_target` adds the assumed
analytical demand today. Its additional demand, additional fulfilled sales
today, net additional fulfilled sales across seven days, avoided projected
expiry waste, and remaining projected expiry waste are separate metrics.
Advancing sales can change the dates on which sales are fulfilled. The
response compares actual scenario results for both periods.

Each run reconciles stock and demand. Starting sellable equals sold plus
expiry waste plus ending sellable. Effective demand equals sold plus
unfulfilled demand. Hypothetical demand is an input to the replay.

## Financial metrics

Baseline and comparison revenue cover the seven-date assessment. Today uses
the scenario unit price and later dates use the list price. Revenue sacrifice
equals baseline fulfilled sales today times the price reduction. COGS sums
historical acquisition costs for simulated sold units. Gross profit is
revenue less COGS. Expiry exposure is acquisition cost attached to projected
unsold expiry, reported separately. Acquisitions may already be sunk costs.
Avoided exposure is a modeled quantity-cost measure.

Intervention revenue break-even divides baseline revenue for the remainder
of today by the discounted price. The additional threshold subtracts
analytical baseline fulfilled sales today from that exact quotient. Analytical
and operational thresholds are each rounded upward independently from the
unrounded calculation. A fractional baseline is an expectation. A zero
baseline yields zero thresholds. Inventory feasibility compares the
operational total with current sellable quantity rounded down to its
operational quantum. An infeasible threshold means current stock alone
cannot preserve the intervention's baseline revenue and does not block an
otherwise eligible markdown. The indicator describes capacity.

Money uses exact Decimal products, aggregation before rounding, and
four-decimal half-up display. Displayed quantities have three decimals and
percentages have two. [API contract](discount-recommendation-api.md)
