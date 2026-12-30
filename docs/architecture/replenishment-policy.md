# Replenishment policy and metrics

The store listing recommendation evaluates one hypothetical order placed
now. The source forecast estimates recorded sales. Stockouts, incomplete
transaction capture, sparse history, and recent listing edits can limit
its availability and interpretation. Today’s effective sales equal the
whole-day forecast minus today’s recorded sales through the shared
reference, floored at zero. Starting inventory already reflects committed
sales. Subsequent dates use their full forecast quantity.

## Inventory, supply, and FEFO

The current snapshot separates already expired, quarantined, and sellable
positive stock. Sales and recommended orders use the canonical unit.
The baseline includes the current sellable batches and eligible submitted
stock scheduled during the 14 local forecast dates.

Open `ordered` or `partially_received` listing lines contribute the
ordered quantity less committed batch initial quantities. Receipt balances
can fall after receipt without changing order progress. A line remains
eligible after retirement of its frozen terms. Draft, cancelled, received,
and zero-outstanding lines contribute no supply. Exclusion reasons are
mutually exclusive in this order: undated, overdue, beyond the forecast
horizon, then missing perishable shelf life. Output groups scheduled
quantities by assumed date and historical order currency. Excluded
quantities are grouped by reason and currency.

At the start of a forecast day, assume eligible existing supply is received,
then the new order if due. Today’s receipts are assumed to be available
before remaining sales. Expected dates are unconfirmed. FEFO sorts by
expiry with nulls last. At the same expiry, current batches retain their
operational receipt-time and UUID order. Hypothetical stock follows in
arrival-date order. On the same arrival date, scheduled lines sort by
stable line ID before the proposed receipt.
A dated batch can sell on its expiry date, after which the simulator
expires its remaining balance.

The pure simulation validates batch, day, and horizon quantities. For each
scenario, starting sellable plus simulated receipts equals projected sold
plus projected expiry waste plus ending sellable. Effective forecast equals
sold plus unfulfilled. Unfulfilled forecast sales remain lost sales, without
creating backorders. Future stock interventions and changes in demand policy
are outside these scenarios. [Waste projection metrics](waste-projection-metrics.md)

### Outstanding-order query performance

The query materializes up to 257 eligible lines in UUID order. It correlates
all five batch scope columns to each bounded line so PostgreSQL can probe the
existing scoped order-item index. The previous query repeated the request-level
organization, store and listing constants inside the lateral aggregate. On the
joint-cap fixture the planner chose the broader listing index and filtered
thousands of batch rows per line.

The aggregate sums immutable batch `initial_quantity`, including for closed or
depleted batches. Each batch has one receipt lookup by identity. The lookup
checks organization, store, source, order, supplier and currency. Missing or
mismatched receipts still count as invalid and fail the request. Splitting
stock across receipts and batches cannot multiply a quantity. Lines without
receipts remain in the result. The service rejects negative outstanding
quantities and retains the same read-only snapshot and authorization.

The following guarded PostgreSQL 17.12 plans used the default planner and
five warm executions per shape inside rolled-back transactions. The comparable
joint-cap fixture contains 256 open lines, 128 receipts split into two closed
batches each, and 5,000 positive batches. All shapes returned 256 exact
outstanding quantities of 0.001 with zero invalid receipts.

| Shape | Median execution | Range | Shared buffer hits |
| --- | ---: | ---: | ---: |
| Original validation | 425.0 ms | 416.3–498.6 ms | 1,370,763 |
| A, scoped per-line validation | 15.3 ms | 15.0–17.9 ms | 16,404 |
| B, scoped joins and one grouped aggregate | 13.6 ms | 13.1–26.6 ms | 15,972 |

Candidate A was selected because it changes the batch correlation alone.
Candidate B also stayed within target, with a final grouped aggregate and
outer joins to retain missing matches. No shape incurred shared buffer reads
or temporary I/O on this fixture. A separate first run reproduced the
improvement at 450.8 ms versus 15.5 ms and roughly 1.37 million versus 16,400
shared hits. Buffer hits count accesses to cached blocks.

Adding 20,000 closed historical batches still gave a 15.2 ms median for
candidate A. Adding 3,000 historical orders as well caused open-line selection
alone to take 5.52 seconds in that fixture. The receipt side still used the
scoped order-item index. The order-side bottleneck is tracked separately as
[BQ-M05](backend-quality-backlog.md#medium-priority).

In a paired joint-cap HTTP run with a fixture forecast, original and selected
queries produced identical recommendations and 6,545-byte responses after
excluding the changing reference instant from the comparison. Untraced
requests took 1.44 s and 1.27 s, respectively, including 0.95 s and 0.93 s in
policy and simulation across 49 runs. The outstanding-order calls took about
24 ms for both. The rolled-back EXPLAIN fixture also contains a 6,000-header
sales workload and has different transaction visibility. These local results
do not establish service capacity or production throughput.

## Supplier-aware order-now assessment

The first three dates report urgency signals when current or projected
sellable stock reaches the reorder point or forecast sales go unfulfilled.
The order decision evaluates supplier-specific arrival and coverage even
when all three review dates are clear. Arrival is today plus nonnegative
calendar-day lead time. Day 0 assumes delivery before remaining sales
today. Day 11 is the last arrival supporting three full dates. Day 12
or 13 has insufficient coverage and later arrivals are outside the forecast.

The baseline establishes no purchase need when it has no unfulfilled
forecast sales and maintains safety stock on every possible coverage
closing date. This outcome can occur with an active reorder signal.
Otherwise, for each supplier with full coverage, the raw requirement is
its coverage-window unfulfilled sales plus the positive gap between safety
stock and the baseline closing sellable balance. Pre-delivery shortages
are reported separately and do not enter the raw requirement. A zero raw
requirement generates no positive candidate. When baseline gaps exist
and supplier windows fail to establish a positive requirement, return an
unavailable planning assessment. If no eligible suppliers exist when
the baseline needs supply, return `no_feasible_supplier`.

## Candidate constraints and ranking

Generate at most three distinct choices from the full target, service-only
requirement when positive, and minimum order. Round each up to a supplier
increment from zero and respect the supplier minimum. If it exceeds the
arrival headroom or line ceiling, floor to the largest valid increment
within the bound and retain it only if it meets the minimum. Deduplicate
quantities before replay. Whole-count units enforce whole ordering terms
and quantities. For a safety-only gap, cap the quantity at the gap rounded
up to a canonical quantum of one count or 0.001 weight or volume unit.
This caps disproportionate minimums and increments.

Arrival headroom is the optional upper sellable stocking target less
baseline sellable stock immediately after same-day committed arrivals and
before projected sales. Floor headroom at zero. A null maximum leaves the
existing operational line ceiling in force. Report baseline and later
scenario peaks above the target as warnings. Expired and quarantined stock
are excluded from this measure, which does not estimate storage capacity.

Perishable receipt expiry is assumed to be arrival plus default shelf life
minus one day. Non-perishable hypothetical receipts use no expiry.
Missing perishable defaults exclude scheduled stock and block positive
candidates. An assumed expiry beyond the date range is represented
internally by a dated balance past the horizon and is omitted as an
exact expiry date with a warning. Positive dated balances past the
horizon remain unresolved.

Keep only candidates that reduce coverage shortage or improve the reserve
without worsening coverage shortage. Reject positive waste in the new
batch or an increase in total expiry waste over the full 14 days. This
strict rule can reject a trade-off that would improve service at the cost
of additional waste. Select one candidate per supplier, then compare
full before partial target fulfillment, lower coverage shortage, lower
horizon shortage, lower pre-delivery shortage, smaller reserve deficit,
less incremental expiry, fewer unresolved new dated units, earlier
arrival, lower exact cost, and stable supplier and terms IDs followed by
quantity. Supplier coverage windows can start on different dates.
Blocked alternatives with positive raw needs sort first, then by arrival
and IDs. This is a bounded business policy.

Normalize forecast quantities once to three decimal places using half-up.
Simulate exact Decimal allocations, including fractional expected demand
for count products. Positive operational recommendations use existing
procurement terms and the line ceiling. Estimated order cost uses the
current supplier price in the organization’s currency. Rank by unrounded
cost and serialize to four decimals, half-up. Historical order currencies
stay separate. Cost estimates do not establish final invoices or savings.

The simulator merges pre-sorted actual batches with a priority queue of
assumed arrivals and consumes each batch at most once
apart from daily partial allocations. Up to 5,000 positive physical
batches, 256 open order lines, and 16 suppliers are supported, with one
baseline and at most 48 candidate runs. The response retains candidate
summaries. [Recommendation API](replenishment-api.md)
