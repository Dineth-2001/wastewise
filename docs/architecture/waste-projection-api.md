# Store listing waste projection API

`GET /api/v1/organizations/{org_id}/stores/{store_id}/products/{store_product_id}/waste-projection`
projects expiry outcomes for one active store listing. Authenticate with a
bearer access token. The endpoint requires `store.forecasts.read`,
`store.inventory.read`, and `store.sales.read` in that store. The response,
including its current inventory and acquisition-cost data, is scoped to the
exact organization, store and listing. The organization, store, category,
product and listing must all be active.

| Query parameter | Default | Accepted values |
| --- | ---: | --- |
| `horizon` | 14 | Integer 1–14 |
| `batch_limit` | 50 | Integer 1–200 |
| `batch_offset` | 0 | Integer 0–10,000 |

Each response uses one database reference instant and a read-only repeatable-read
snapshot. Dates use the store's IANA timezone. The projection window starts today
and has an exclusive end date. Today’s whole-day forecast is reduced by sales
already recorded through the reference instant, with a minimum of zero.
The shared simulation also supports scheduled receipts for
[replenishment recommendations](replenishment-api.md). This waste projection
uses the current stock balance and a scenario without future receipts.

Totals use the full positive inventory through 5,000 batches. The detail page
orders by expiry with nulls last, receipt timestamp, then UUID. It contains
current or projected information depending on the outcome. Page requests
recompute against their own live snapshots. A high offset can give an empty page
while the totals still describe the full scope.

For more than 5,000 positive batches, the service returns
`inventory_scope_too_large` before loading details or invoking the forecast.
The response still supplies exact current inventory totals and current-day
recorded sales. `details_available` is false, `batches.total` is the exact
positive count, and `batches.items` is empty. This takes precedence over any
forecast unavailability. Within the cap, forecast reasons are propagated as
`insufficient_history`, `incomplete_history`, or `unsupported_quantity_precision`.
Available results contain exactly one daily row per horizon date. Unavailable
results have a null projection and an empty daily array, with inventory retained.

See [algorithm and metrics](waste-projection-metrics.md) for classification,
conservation, valuation, and assumptions.

## Available response

This example uses `horizon=3&batch_limit=1`. The page shows an expired
quarantined batch, which appears only under already expired inventory.

```json
{
  "store_id": "00000000-0000-4000-8000-000000000001",
  "store_product_id": "00000000-0000-4000-8000-000000000002",
  "product_id": "00000000-0000-4000-8000-000000000003",
  "reference_at": "2026-12-25T03:00:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "kg",
  "horizon": 3,
  "window": {"start_date": "2026-12-25", "end_date_exclusive": "2026-12-28"},
  "current_day": {
    "recorded_sales": "3.000",
    "has_recorded_sales": true,
    "sales_capture": "unverified",
    "whole_day_forecast": "6.000",
    "remaining_forecast": "3.000"
  },
  "inventory": {
    "positive_batch_count": 6,
    "physical_quantity": "20.000",
    "sellable_quantity": "17.000",
    "already_expired_quantity": "2.000",
    "quarantined_quantity": "1.000",
    "already_expired_cost_by_currency": [
      {"currency": "LKR", "amount": "5.0000", "by_origin": {"documented": "5.0000"}, "has_estimated_acquisition_cost": false}
    ]
  },
  "assumptions": ["no_future_stock_changes", "no_demand_interventions"],
  "status": "available",
  "unavailable_reason": null,
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": "2026-12-24",
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-18",
      "end_date_exclusive": "2026-12-25",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 7,
      "missing_dates": []
    }
  },
  "projection": {
    "effective_forecast_quantity": "10.000",
    "projected_sold_quantity": "10.000",
    "projected_expiry_waste_quantity": "4.000",
    "unfulfilled_forecast_quantity": "0.000",
    "remaining_sellable_quantity": "3.000",
    "remaining_future_expiry_quantity": "1.000",
    "remaining_non_expiring_quantity": "2.000",
    "projected_waste_share_percent": "23.53",
    "projected_expiry_cost_by_currency": [
      {"currency": "LKR", "amount": "4.0000", "by_origin": {"purchase_order": "4.0000"}, "has_estimated_acquisition_cost": false},
      {"currency": "USD", "amount": "6.0000", "by_origin": {"estimated": "6.0000"}, "has_estimated_acquisition_cost": true}
    ]
  },
  "daily": [
    {"local_date": "2026-12-25", "whole_day_forecast_quantity": "6.000", "effective_forecast_quantity": "3.000", "projected_sold_quantity": "3.000", "projected_expiry_waste_quantity": "2.000", "unfulfilled_forecast_quantity": "0.000", "remaining_sellable_quantity": "12.000"},
    {"local_date": "2026-12-26", "whole_day_forecast_quantity": "4.000", "effective_forecast_quantity": "4.000", "projected_sold_quantity": "4.000", "projected_expiry_waste_quantity": "2.000", "unfulfilled_forecast_quantity": "0.000", "remaining_sellable_quantity": "6.000"},
    {"local_date": "2026-12-27", "whole_day_forecast_quantity": "3.000", "effective_forecast_quantity": "3.000", "projected_sold_quantity": "3.000", "projected_expiry_waste_quantity": "0.000", "unfulfilled_forecast_quantity": "0.000", "remaining_sellable_quantity": "3.000"}
  ],
  "batches": {
    "limit": 1, "offset": 0, "total": 6, "details_available": true,
    "items": [{
      "batch_id": "00000000-0000-4000-8000-000000000004",
      "status": "quarantined",
      "classification": "already_expired",
      "expiry_date": "2026-12-24",
      "received_at": "2026-12-20T08:00:00Z",
      "starting_quantity": "2.000",
      "acquisition_cost": {"currency": "LKR", "unit_cost": "2.5000", "origin": "documented"},
      "projection": null
    }]
  }
}
```

## Unavailable response

The example uses `horizon=1` and a listing with no positive stock. A history
gap prevents a projection regardless of current stock.

```json
{
  "store_id": "00000000-0000-4000-8000-000000000001",
  "store_product_id": "00000000-0000-4000-8000-000000000002",
  "product_id": "00000000-0000-4000-8000-000000000003",
  "reference_at": "2026-12-25T03:00:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "kg",
  "horizon": 1,
  "window": {"start_date": "2026-12-25", "end_date_exclusive": "2026-12-26"},
  "current_day": {
    "recorded_sales": "0.000",
    "has_recorded_sales": false,
    "sales_capture": "unverified",
    "whole_day_forecast": null,
    "remaining_forecast": null
  },
  "inventory": {
    "positive_batch_count": 0,
    "physical_quantity": "0.000",
    "sellable_quantity": "0.000",
    "already_expired_quantity": "0.000",
    "quarantined_quantity": "0.000",
    "already_expired_cost_by_currency": []
  },
  "assumptions": ["no_future_stock_changes", "no_demand_interventions"],
  "status": "unavailable",
  "unavailable_reason": "incomplete_history",
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": null,
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-18",
      "end_date_exclusive": "2026-12-25",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 6,
      "missing_dates": ["2026-12-22"]
    }
  },
  "projection": null,
  "daily": [],
  "batches": {"limit": 50, "offset": 0, "total": 0, "items": [], "details_available": true}
}
```

## Status and caching

| HTTP status | Result |
| --- | --- |
| 200 | Projection available or unavailable with a business reason |
| 401 | `unauthenticated` with a Bearer challenge |
| 403 | `forbidden` for missing permission to read a visible store's projection inputs |
| 404 | `not_found` for a missing, inactive, or hidden scope or listing |
| 422 | `invalid_request` for invalid identifiers or invalid, unknown, or repeated parameters |
| 503 | `unavailable` for transient database errors |
| 500 | `internal_error` for unexpected failures, invalid output, or broken invariants |

Responses carry `Cache-Control: no-store`. Error responses use the existing
`detail.code` and `detail.message` envelope.

The discount service reuses the current-stock FEFO baseline to assess markdown risk. [Discount recommendation](discount-recommendation-api.md)
