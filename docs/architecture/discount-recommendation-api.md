# Store listing discount recommendation API

`GET /api/v1/organizations/{org_id}/stores/{store_id}/products/{store_product_id}/discount-recommendation`

Submit UUID path identifiers with no query parameters. The active listing
requires `store.recommendations.read`, `store.forecasts.read`,
`store.inventory.read`, `store.sales.read`, and `store.catalog.read`.
The owning organization administrator, assigned store manager, and assigned
store analyst qualify. The existing execution permissions for a below-list
sale are `store.sales.record` and `store.catalog.write`.

The API uses one database reference instant and a read-only repeatable-read
snapshot. HTTP 200 covers available and unavailable business outcomes.
Responses send `Cache-Control: no-store`. Errors use the sanitized
`detail.code` and `detail.message` envelope. Missing authentication returns
401, a missing grant in a visible scope returns 403, a hidden or inactive
resource returns 404, invalid path or query input returns 422, transient
database failure returns 503, and inconsistent stored or simulated data
returns 500.

The endpoint considers 5,000 positive physical batches and seven forecast
dates. The cap is evaluated before inference and batch detail. A capped
response keeps exact current-day sales and inventory aggregates. Forecast
unavailability retains forecast metadata when available. The response
reports all risk totals, up to 20 risk batches in FEFO order, and up to ten
exposure currency groups. The selling currency is displayed first if present,
followed by other currencies in code order. Counts cover the full result.
Only `recommended` carries a recommendation and the two scenario summaries.

An unresolved `ending_dated` balance can expire beyond the assessed dates.
When sellable stock is empty, the risk share and cost floor are null. If the
forecast is unavailable, the pricing floor status is null because the policy
was skipped. The recommendation's `target.replay_quantity_basis` is
`analytical_target`. The break-even `inventory_feasible` flag refers to current
sellable stock. All monetary fields use the selling currency unless an
exposure group supplies its original receipt currency.

| Decision or status | Reason codes |
| --- | --- |
| `recommended` | `urgent_projected_expiry` |
| `no_discount_required` | `no_sellable_stock`, `no_projected_expiry_waste` |
| `monitor` | `expiry_outside_intervention_trigger` |
| `financially_constrained` | `zero_list_price`, `incompatible_acquisition_currency`, `list_price_below_cost`, `markdown_below_minimum`, in that order |
| `unavailable` | `inventory_scope_too_large`, `insufficient_history`, `incomplete_history`, `unsupported_quantity_precision` |

The warning `estimated_acquisition_cost` indicates estimated costs in
current sellable inventory. The warning `price_floor_applied` indicates
the cost floor raised the recommended price above its nominal tier price.

[Policy and financial definitions](discount-policy.md)

## Complete responses

### Discount recommended

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": "8.000", "remaining_forecast": "6.000"},
  "inventory": {"positive_batches": 2, "physical": "18.000", "sellable": "18.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": "comparable", "cost_floor": "6.0000", "cost_origins": ["documented", "purchase_order"], "tier_percent": "30.00"},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "available",
  "decision": "recommended",
  "reason": "urgent_projected_expiry",
  "forecast": {"model": "seasonal_naive_7", "target": "recorded_sales", "origin": "2026-12-28", "history_start": "2026-12-22", "history_end_exclusive": "2026-12-29", "observed_days": 7, "missing_dates": []},
  "baseline": {"effective_demand": "15.000", "sold_today": "6.000", "sold": "14.000", "unfulfilled": "1.000", "ending_sellable": "0.000", "ending_dated": "0.000", "revenue": "140.0000", "cogs": "72.0000", "gross_profit": "68.0000"},
  "risk": {"first_expiry_date": "2026-12-29", "quantity": "4.000", "share_percent": "22.22", "batch_count": 1, "batches": [{"batch_id": "00000000-0000-0000-0000-000000000005", "expiry_date": "2026-12-29", "starting_quantity": "10.000", "projected_waste": "4.000"}], "expiry_cost_group_count": 1, "expiry_cost_groups": [{"currency": "LKR", "amount": "16.0000", "by_origin": {"documented": "16.0000"}}]},
  "recommendation": {"scope": "listing_wide", "intervention": {"start_at": "2026-12-29T03:00:00Z", "end_date_exclusive": "2026-12-30"}, "unit_price": "7.0000", "effective_discount_percent": "30.00", "target": {"sell_by_date_inclusive": "2026-12-29", "additional_sales_today": "4.000", "operational_additional_sales_today": "4.000", "percent_of_remaining_forecast": "66.67", "replay_quantity_basis": "analytical_target"}, "baseline_revenue_sacrifice": "18.0000", "revenue_break_even_today": {"total": "8.572", "additional": "2.572", "operational_total": "9.000", "operational_additional": "3.000", "inventory_feasible": true}, "scenarios": [{"effective_demand": "15.000", "sold_today": "6.000", "sold": "14.000", "unfulfilled": "1.000", "ending_sellable": "0.000", "ending_dated": "0.000", "revenue": "122.0000", "cogs": "72.0000", "gross_profit": "50.0000", "kind": "zero_uplift", "additional_demand_today": "0.000", "additional_fulfilled_sales_today": "0.000", "net_additional_fulfilled_sales": "0.000", "avoided_projected_expiry_waste": "0.000", "expiry_waste": "4.000", "expiry_cost_exposure": "16.0000"}, {"effective_demand": "19.000", "sold_today": "10.000", "sold": "18.000", "unfulfilled": "1.000", "ending_sellable": "0.000", "ending_dated": "0.000", "revenue": "150.0000", "cogs": "88.0000", "gross_profit": "62.0000", "kind": "required_sales_target", "additional_demand_today": "4.000", "additional_fulfilled_sales_today": "4.000", "net_additional_fulfilled_sales": "4.000", "avoided_projected_expiry_waste": "4.000", "expiry_waste": "0.000", "expiry_cost_exposure": "0.0000"}]}
}
```

### No discount required

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": "8.000", "remaining_forecast": "6.000"},
  "inventory": {"positive_batches": 2, "physical": "14.000", "sellable": "14.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": "comparable", "cost_floor": "6.0000", "cost_origins": ["documented", "purchase_order"], "tier_percent": null},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "available",
  "decision": "no_discount_required",
  "reason": "no_projected_expiry_waste",
  "forecast": {"model": "seasonal_naive_7", "target": "recorded_sales", "origin": "2026-12-28", "history_start": "2026-12-22", "history_end_exclusive": "2026-12-29", "observed_days": 7, "missing_dates": []},
  "baseline": {"effective_demand": "15.000", "sold_today": "6.000", "sold": "14.000", "unfulfilled": "1.000", "ending_sellable": "0.000", "ending_dated": "0.000", "revenue": "140.0000", "cogs": "72.0000", "gross_profit": "68.0000"},
  "risk": {"first_expiry_date": null, "quantity": "0.000", "share_percent": "0.00", "batch_count": 0, "batches": [], "expiry_cost_group_count": 0, "expiry_cost_groups": []},
  "recommendation": null
}
```

### Financially constrained

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": "8.000", "remaining_forecast": "6.000"},
  "inventory": {"positive_batches": 2, "physical": "18.000", "sellable": "18.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": "comparable", "cost_floor": "9.8000", "cost_origins": ["documented", "purchase_order"], "tier_percent": "30.00"},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "available",
  "decision": "financially_constrained",
  "reason": "markdown_below_minimum",
  "forecast": {"model": "seasonal_naive_7", "target": "recorded_sales", "origin": "2026-12-28", "history_start": "2026-12-22", "history_end_exclusive": "2026-12-29", "observed_days": 7, "missing_dates": []},
  "baseline": {"effective_demand": "15.000", "sold_today": "6.000", "sold": "14.000", "unfulfilled": "1.000", "ending_sellable": "0.000", "ending_dated": "0.000", "revenue": "140.0000", "cogs": "102.4000", "gross_profit": "37.6000"},
  "risk": {"first_expiry_date": "2026-12-29", "quantity": "4.000", "share_percent": "22.22", "batch_count": 1, "batches": [{"batch_id": "00000000-0000-0000-0000-000000000005", "expiry_date": "2026-12-29", "starting_quantity": "10.000", "projected_waste": "4.000"}], "expiry_cost_group_count": 1, "expiry_cost_groups": [{"currency": "LKR", "amount": "16.0000", "by_origin": {"documented": "16.0000"}}]},
  "recommendation": null
}
```

### Monitor

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": "8.000", "remaining_forecast": "6.000"},
  "inventory": {"positive_batches": 2, "physical": "22.000", "sellable": "22.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": "comparable", "cost_floor": "6.0000", "cost_origins": ["documented", "purchase_order"], "tier_percent": null},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "available",
  "decision": "monitor",
  "reason": "expiry_outside_intervention_trigger",
  "forecast": {"model": "seasonal_naive_7", "target": "recorded_sales", "origin": "2026-12-28", "history_start": "2026-12-22", "history_end_exclusive": "2026-12-29", "observed_days": 7, "missing_dates": []},
  "baseline": {"effective_demand": "12.000", "sold_today": "6.000", "sold": "12.000", "unfulfilled": "0.000", "ending_sellable": "6.000", "ending_dated": "0.000", "revenue": "120.0000", "cogs": "52.0000", "gross_profit": "68.0000"},
  "risk": {"first_expiry_date": "2027-01-02", "quantity": "4.000", "share_percent": "18.18", "batch_count": 1, "batches": [{"batch_id": "00000000-0000-0000-0000-000000000005", "expiry_date": "2027-01-02", "starting_quantity": "14.000", "projected_waste": "4.000"}], "expiry_cost_group_count": 1, "expiry_cost_groups": [{"currency": "LKR", "amount": "16.0000", "by_origin": {"documented": "16.0000"}}]},
  "recommendation": null
}
```

### Forecast unavailable

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": null, "remaining_forecast": null},
  "inventory": {"positive_batches": 2, "physical": "18.000", "sellable": "18.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": null, "cost_floor": null, "cost_origins": [], "tier_percent": null},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "unavailable",
  "decision": null,
  "reason": "incomplete_history",
  "forecast": {"model": "seasonal_naive_7", "target": "recorded_sales", "origin": null, "history_start": "2026-12-22", "history_end_exclusive": "2026-12-29", "observed_days": 6, "missing_dates": ["2026-12-25"]},
  "baseline": null,
  "risk": null,
  "recommendation": null
}
```

### Inventory cap exceeded

```json
{
  "organization_id": "00000000-0000-0000-0000-000000000001",
  "store_id": "00000000-0000-0000-0000-000000000002",
  "store_product_id": "00000000-0000-0000-0000-000000000003",
  "product_id": "00000000-0000-0000-0000-000000000004",
  "reference_at": "2026-12-29T03:00:00Z",
  "timezone": "Asia/Colombo",
  "unit": "each",
  "assessment": {"start_date": "2026-12-29", "end_date_exclusive": "2027-01-05"},
  "current_day": {"recorded_sales": "2.000", "has_recorded_sales": true, "whole_day_forecast": null, "remaining_forecast": null},
  "inventory": {"positive_batches": 5001, "physical": "5001.000", "sellable": "5001.000", "already_expired": "0.000", "quarantined": "0.000"},
  "pricing": {"currency": "LKR", "list_price": "10.0000", "floor_status": null, "cost_floor": null, "cost_origins": [], "tier_percent": null},
  "assumptions": ["no_future_stock_changes", "unverified_sales_capture", "possible_stockout_censoring", "no_discount_response_estimate"],
  "warnings": [],
  "status": "unavailable",
  "decision": null,
  "reason": "inventory_scope_too_large",
  "forecast": null,
  "baseline": null,
  "risk": null,
  "recommendation": null
}
```
