# Store sales forecast API

`GET /api/v1/organizations/{org_id}/stores/{store_id}/products/{store_product_id}/forecast?horizon=14`
computes one listing forecast on demand. The query accepts an integer horizon from
1 to 14 and defaults to 14. All path identifiers are UUIDs. The listing ID in the
path identifies a store product. The response also identifies its catalogue product.

Send a bearer access token. Access requires a visible, active organization and
store and the `store.forecasts.read` permission. The listing, product, and category
must also be active. Store managers, store analysts, and owning organization
administrators have the permission in the applicable scope. Responses use
`Cache-Control: no-store`. Authentication, permission checks, and reads share one
PostgreSQL read-only, repeatable-read snapshot and database reference instant.

## Dates and coverage

The input window is the last seven completed store-local calendar days. Its first
date is inclusive and its end date is exclusive. The forecast origin is yesterday
in that timezone. The first prediction covers the **entire current local calendar
day**, including the hours before generation. Today's sales and future events are
outside the input window.

The [waste projection endpoint](waste-projection-api.md) uses this whole-day
forecast and current-day recorded sales to estimate the forecast quantity
remaining today.
The [replenishment endpoint](replenishment-api.md) uses the same adjustment
with a fixed 14-day forecast and supplier-specific arrival and coverage dates.

The first eligible history day follows the latest local date of store creation,
product creation, listing creation, or listing update. The catalogue has no
activation history. A price or threshold edit therefore restarts the same
conservative eligibility window as a listing reactivation. Ordinary sales,
receiving, stock adjustments, and waste recording preserve the listing timestamp.

Each eligible day must have a recorded sales total for that exact listing.
An empty day has unknown coverage. The service neither imputes a zero nor falls
back to an older week. The response target is `recorded_sales`, with coverage basis
`recorded_transactions` and completeness `unverified`. Stockouts and incomplete
transaction capture can censor recorded sales.

Historical sums stay decimal until inference. The float conversion must recover the
original value at the published scale, both from the binary float and its shortest
decimal representation. Predictions use the shortest decimal representation of a
validated model quantity and are serialized as three-decimal strings using
round-half-up. This display rule also supports fractional predictions from future
models. No quantity unit conversion is performed.

## Responses

An authorized request for an active listing returns HTTP 200 with `status` set to
`available` or `unavailable`. An available result includes the model and all
ordered daily predictions. This example uses `horizon=1`.

```json
{
  "store_id": "00000000-0000-4000-8000-000000000001",
  "store_product_id": "00000000-0000-4000-8000-000000000002",
  "product_id": "00000000-0000-4000-8000-000000000003",
  "status": "available",
  "unavailable_reason": null,
  "forecast_target": "recorded_sales",
  "model_name": "seasonal_naive_7",
  "reference_at": "2026-12-25T03:00:00Z",
  "forecast_origin": "2026-12-24",
  "horizon": 1,
  "quantity_unit": "kg",
  "history": {
    "timezone": "Asia/Colombo",
    "start_date": "2026-12-18",
    "end_date_exclusive": "2026-12-25",
    "coverage_basis": "recorded_transactions",
    "completeness": "unverified",
    "days_with_observations": 7,
    "missing_dates": []
  },
  "predictions": [{"forecast_date": "2026-12-25", "predicted_quantity": "12.375"}]
}
```

An unavailable result has the same metadata, the configured model name, a null
origin, and an empty predictions array. In this example December 22 had no
recorded sales and its quantity is unknown.

```json
{
  "store_id": "00000000-0000-4000-8000-000000000001",
  "store_product_id": "00000000-0000-4000-8000-000000000002",
  "product_id": "00000000-0000-4000-8000-000000000003",
  "status": "unavailable",
  "unavailable_reason": "incomplete_history",
  "forecast_target": "recorded_sales",
  "model_name": "seasonal_naive_7",
  "reference_at": "2026-12-25T03:00:00Z",
  "forecast_origin": null,
  "horizon": 1,
  "quantity_unit": "kg",
  "history": {
    "timezone": "Asia/Colombo",
    "start_date": "2026-12-18",
    "end_date_exclusive": "2026-12-25",
    "coverage_basis": "recorded_transactions",
    "completeness": "unverified",
    "days_with_observations": 6,
    "missing_dates": ["2026-12-22"]
  },
  "predictions": []
}
```

Unavailable reasons are evaluated in this order.

1. `insufficient_history` when lifecycle eligibility leaves fewer than seven
   completed days or there are no observations.
2. `incomplete_history` when an otherwise eligible window has observations and
   one or more dates are missing.
3. `unsupported_quantity_precision` when the seven inputs exist and at least one
   cannot be represented by the inference contract at the published scale.

| Status | Error code and meaning |
| --- | --- |
| 401 | `unauthenticated` for missing or invalid credentials |
| 403 | `forbidden` for a visible store without the forecast permission |
| 404 | `not_found` for a hidden, inactive, or missing resource |
| 422 | `invalid_request` for malformed UUIDs or invalid, unknown, or repeated parameters |
| 503 | `unavailable` for transient database errors |
| 500 | `internal_error` for unexpected failures, including invalid model output |

Errors use the existing `detail.code` and `detail.message` envelope. See the
[forecasting ADR](../decisions/026-operational-forecasting.md) and
[synthetic model evaluation](../../ml/reports/mvp_forecast_evaluation.md).

The discount service uses this forecast as its recorded-sales baseline. [Discount recommendation](discount-recommendation-api.md)
