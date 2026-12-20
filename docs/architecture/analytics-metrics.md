# Operational analytics metric definitions

Sales use sales.sold_at, waste uses waste_records.wasted_at, and inventory uses
the response's current reference_at. See the [analytics API](analytics-api.md)
for store-local and organization UTC reporting periods.

Money and percentages are four-place decimal strings rounded half up.
Quantities are three-place strings and counts are integers. PostgreSQL
aggregates unrounded NUMERIC values. Decimal calculations use a context sized
for source values, PostgreSQL counts and intermediate ratios. Independently
rounded display subtotals can differ from displayed totals. Currency codes
stay separate throughout, with no conversion. Quantities stay in their canonical
unit (each, pack, box, g, kg, ml, or l). Aggregation by unit describes recorded
quantities and does not make products interchangeable. Empty groups appear
as empty arrays and all undefined ratios are null.

## Sales

These fields apply to the overview for the full reporting period and daily
sales for each day. Sale headers provide transaction counts and selling
currency. Sale items provide quantities, historical list prices and historical
actual prices. Allocations provide quantities and historical acquisition cost,
currency, and cost provenance. Product unit comes from the scoped listing
and product. Current catalogue and supplier prices do not enter these formulas.

| Field | Definition |
| --- | --- |
| transaction_count | Number of sale headers, overall and per selling currency. |
| discounted_transaction_count | Count of sales with unrounded list-price value greater than actual revenue, overall and per selling currency. |
| quantity_sold_by_unit | Sum item quantity per canonical unit. |
| by_selling_currency | Selling-currency groups for the remaining fields. |
| revenue | Sum item quantity × historical actual unit selling price. |
| list_price_value | Sum item quantity × historical unit list price. |
| discount_amount | Aggregate list-price value − aggregate revenue. |
| discount_rate_percent | 100 × discount amount ÷ list-price value, null for zero list value. |
| average_transaction_value | Revenue ÷ sale header count in the group. |
| cogs_by_currency | Sum allocation quantity × historical unit acquisition cost, per acquisition currency. |
| gross_profit | Revenue − COGS when the group is compatible. Compatible zero-revenue groups can have negative gross profit. |
| gross_profit_margin_percent | 100 × gross profit ÷ revenue, null when profit is undefined or revenue is zero. |
| cost_currency_status | incomplete for a missing item set, missing allocations or an allocation quantity mismatch on any item. Otherwise incompatible if any acquisition currency differs from selling currency, including zero-cost allocations. Otherwise compatible. |
| has_estimated_acquisition_cost | True when a relevant allocation has estimated provenance, even at zero cost. Profit based on those costs is estimated. |

Groups with incomplete coverage expose observed item and allocation values
only. Header counts still count all selected transactions. Revenue, quantities,
discounts, and average transaction value in an incomplete group can reflect
incomplete item evidence. Missing allocation costs are unknown. Incomplete
takes precedence over incompatible, and both return null gross profit and
margin. Empty reports have zero header and discount counts and no implicit
currency or unit group.

Sale headers carry no independent expected line count. A header with no
items is detectable, as is an existing item with missing or mismatched
allocations. The report cannot detect privileged deletion of one entire
item and all of its dependent history from a sale with other surviving
items. Normal sales writes commit the header, items and allocations together.

Every cost currency group reports amount, by_provenance subtotals for observed
purchase_order, documented and estimated cost origins, and
has_estimated_acquisition_cost determined by the presence of estimated records.

## Waste

| Field | Definition |
| --- | --- |
| waste_record_count | Count of recorded disposal events in the reporting group. |
| waste_quantity_by_unit | Sum recorded waste quantity per canonical product unit. |
| waste_acquisition_cost_by_currency | Sum waste quantity × historical acquisition unit cost, by acquisition currency and provenance with the estimated-cost indicator. |
| reason | Operator-reported classification. Each reason appears, even with zero records and empty unit and currency groups. |

The groups are period, day, week, or reason depending on the route.
Waste records supply quantity, cost, currency, provenance, reason and reporting
instant. wasted_at is the operational report time and can differ from actual
physical disposal time. Inventory expiry, quarantine, and adjustments do not
create observed disposal. Reasons do not establish underlying causes. The
measure is direct acquisition cost, with no estimate of lost revenue or total
business loss.

Product results additionally report product_id, sku, product_name and unit.
Product UUID is the grouping key. The name, SKU and unit are current
catalogue metadata. Category changes and catalogue retirement do not change
the historical product identity.

| Product field | Definition |
| --- | --- |
| waste_record_count_all_currencies | Count of the product's waste records in the store and period across all acquisition currencies. |
| waste_quantity_all_currencies | Product waste quantity over the same scope, including other acquisition currencies. |
| sold_quantity_all_currencies | Product sale item quantity over the same scope, across currencies. |
| acquisition_currency_code | Requested ranking currency. |
| ranked_currency_waste_cost | Unrounded-basis acquisition cost summed in the ranking currency and rounded for display. Product UUID breaks ties on the raw cost. |
| by_provenance | Cost subtotals exclusively in the ranking currency. |
| has_estimated_acquisition_cost | Presence of an estimated waste record in the ranking currency, including zero-cost records. |
| recorded_waste_outflow_share_percent | 100 × waste quantity ÷ (sold quantity + waste quantity), for the same product, canonical unit, store and period. Null when denominator is zero. |

The outflow share excludes receipts, opening stock, adjustments, remaining
inventory and other movements. It measures recorded sales and waste outflow.
A receipt-cohort waste percentage would need defined cohort membership,
observation windows and treatment of remaining stock and adjustments. Cost
outflow ratios and gross profit less waste acquisition cost are deferred.
The reports supply no causal estimate of discount effects on waste.

## Current inventory

The store-wide snapshot uses inventory_batches.current_quantity and unit_cost,
the acquisition currency from inventory_receipts, and batch cost provenance.
Listing eligibility includes the current organization, store, listing,
product and category. The local date comes from the same database instant
as the event report reference.

| Field | Definition |
| --- | --- |
| positive_stock_batch_count | Count of all batches with positive physical stock. |
| expired_batch_count | Count of positive batches with expiry earlier than the reference local date. |
| near_expiry_batch_count | Count of sellable batches expiring from the reference date through that date plus window_days, inclusive. |
| out_of_stock_listing_count | Count of operational listings with zero sellable stock, including listings with no batches. |
| low_stock_listing_count | Count of operational listings with positive sellable stock at or below the listing's current reorder point. |
| physical_acquisition_value | Sum positive balance × historical unit cost. |
| sellable_acquisition_value | Value of positive available stock under active catalogue parents, with an expiry on or after the local date or no expiry. |
| expired_acquisition_value | Value of positive stock whose expiry precedes the local date. |
| quarantined_acquisition_value | Value of positive quarantined stock, regardless of expiry. |
| near_expiry_acquisition_value | Value of sellable batches in the inclusive near-expiry window. |
| acquisition_value_by_currency | The five value metrics by acquisition currency and provenance. Each populated currency group indicates whether any of its positive stock has estimated cost, including zero-cost stock. |

Value groups can have zero values and stock counts can be zero. No valuation
groups appear when there is no positive stock. Expired and quarantined stock
can overlap. Physical value already includes the overlapping classifications.
Out-of-stock and low-stock listing counts are mutually exclusive. Snapshot
values cannot describe a balance at the period end of a past report.

## Future analytical datasets

Recorded sales are observed sales and stockouts can censor demand. Expiry
alone does not label waste. Missing waste records do not establish zero future
waste, and remaining batches can have incomplete outcomes. Reasons are
operator observations. Keep estimated costs identifiable and distinguish
current catalogue attributes from attributes known at the event.

Training features need to be available at the prediction instant. Later
outcomes belong in labels and must stay out of earlier features. Operational
report aggregates require separate validation before use as training data.
Source-labelled historical imports and synthetic simulations must stay
distinguishable from live operations and their inventory deductions.
