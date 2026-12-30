# Store listing replenishment recommendation API

`GET /api/v1/organizations/{org_id}/stores/{store_id}/products/{store_product_id}/replenishment-recommendation`
evaluates an advisory order for one active listing. It uses a fixed 14-day
forecast and three-day review and post-delivery coverage windows. The route
accepts UUID path identifiers and no query parameters.

Send a bearer token with `store.recommendations.read`, `store.forecasts.read`,
`store.inventory.read`, `store.sales.read`, `store.procurement.read`, and
`store.procurement.write`. The last grant preserves the store procurement
lookup boundary for live quotes and terms. The owning organization
administrator and the assigned store manager have all six grants.

All reads share one read-only repeatable-read snapshot and database reference
instant. The response identifies the exact listing, its store-local timezone,
inventory thresholds, forecast coverage, current recorded sales, physical
stock, scheduled outstanding quantities and excluded supply. The baseline
summarizes the full horizon. Each supplier evaluation includes its own
coverage dates, baseline deficits and arrival headroom. Positive candidates
also include quantity, assumed expiry, current quote and post-order outcomes.
The API returns at most one selected order and three different alternative
suppliers. Blocked or unneeded quantities are null. Forecast and detailed
simulation traces remain internal.

| HTTP status | Result |
| --- | --- |
| 200 | Available decision or unavailable business outcome |
| 401 | `unauthenticated`, with a Bearer challenge |
| 403 | `forbidden` for missing grants in a visible scope |
| 404 | `not_found` for a missing, hidden, or inactive scope or listing |
| 422 | `invalid_request` for invalid identifiers or query parameters |
| 503 | `unavailable` for transient database failures |
| 500 | `internal_error` for unexpected errors or inconsistent data |

The response uses `Cache-Control: no-store`. Errors use the existing
`detail.code` and `detail.message` envelope.

Available decisions are `recommended`, `required_constrained`,
`no_order_required`, and `no_feasible_supplier`. An unavailable outcome
has a null decision and no selected order. Forecast reasons include
`insufficient_history`, `incomplete_history`, and
`unsupported_quantity_precision`. Planning can also be unavailable when
the forecast shows a gap outside all evaluable supplier windows. The
model never extends demand beyond the planning horizon.

The caps apply in this order: 5,000 positive physical batches, 256 open
listing lines, a valid forecast, and 16 eligible suppliers when the horizon
needs supply. Overflow returns `inventory_scope_too_large`,
`incoming_scope_too_large`, or `supplier_scope_too_large` respectively,
with the exact current stock summary. The service evaluates at most three
positive quantities per eligible supplier.

[Policy and metrics](replenishment-policy.md) ·
[Outstanding-order reconciliation and performance](replenishment-policy.md#outstanding-order-query-performance)

## Complete response examples

### Replenishment recommended

```json
{
  "scope": {
    "store_id": "00000000-0000-0000-0000-000000000001",
    "store_product_id": "00000000-0000-0000-0000-000000000002",
    "product_id": "00000000-0000-0000-0000-000000000003"
  },
  "reference_at": "2026-12-28T06:30:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "each",
  "planning": {
    "start_date": "2026-12-28",
    "end_date_exclusive": "2027-01-11",
    "horizon": 14,
    "review_days": 3,
    "coverage_days": 3
  },
  "policy": {
    "reorder_point": "2.000",
    "safety_stock": "2.000",
    "max_stock": "20.000",
    "perishable": true,
    "default_shelf_life_days": 30
  },
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": "2026-12-27",
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-21",
      "end_date_exclusive": "2026-12-28",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 7,
      "missing_dates": []
    }
  },
  "today": {
    "recorded_sales": "2.000",
    "has_recorded_sales": true,
    "sales_capture": "unverified",
    "whole_day_forecast": "4.000",
    "remaining_forecast": "2.000"
  },
  "inventory": {
    "positive_batch_count": 0,
    "physical_quantity": "0.000",
    "sellable_quantity": "0.000",
    "already_expired_quantity": "0.000",
    "quarantined_quantity": "0.000",
    "already_expired_cost_by_currency": []
  },
  "incoming": {
    "scheduled": [
      {
        "date": "2026-12-29",
        "currency": "LKR",
        "quantity": "2.000"
      }
    ],
    "excluded": []
  },
  "baseline": {
    "starting_sellable_quantity": "0.000",
    "received_quantity": "2.000",
    "effective_forecast_quantity": "54.000",
    "projected_sold_quantity": "2.000",
    "projected_expiry_waste_quantity": "0.000",
    "unfulfilled_forecast_quantity": "52.000",
    "remaining_sellable_quantity": "0.000",
    "first_shortage": "2026-12-28",
    "review_signals": [
      "current_at_or_below_reorder_point",
      "review_balance_at_or_below_reorder_point",
      "review_shortage"
    ]
  },
  "alternatives": [],
  "reasons": [
    "coverage_and_reserve_restored"
  ],
  "warnings": [
    "expected_arrival_unconfirmed",
    "hypothetical_expiry_assumed"
  ],
  "assumptions": [
    "recorded_sales_are_forecast_target",
    "current_day_capture_unverified",
    "no_unscheduled_stock_changes",
    "calendar_day_lead_time"
  ],
  "status": "available",
  "decision": "recommended",
  "recommendation": {
    "terms": {
      "supplier_id": "00000000-0000-0000-0000-000000000004",
      "supplier_name": "Example supplier",
      "supplier_term_id": "00000000-0000-0000-0000-000000000005",
      "lead_time_days": 1,
      "minimum": "2.000",
      "increment": "2.000",
      "unit_cost": "1.2500",
      "currency": "LKR"
    },
    "delivery_date": "2026-12-29",
    "coverage_end_exclusive": "2027-01-01",
    "baseline": {
      "pre_delivery_unfulfilled": "2.000",
      "coverage_unfulfilled": "10.000",
      "coverage_ending_sellable": "0.000",
      "safety_stock_deficit": "2.000",
      "horizon_unfulfilled": "52.000",
      "expiry_waste": "0.000",
      "additional_expiry_waste": "0.000",
      "unresolved_new_dated_stock": "0.000"
    },
    "raw_requirement": "12.000",
    "arrival_sellable": "2.000",
    "arrival_headroom": "18.000",
    "quantity": "12.000",
    "assumed_expiry_date": "2027-01-27",
    "estimated_total": "15.0000",
    "outcomes": {
      "pre_delivery_unfulfilled": "2.000",
      "coverage_unfulfilled": "0.000",
      "coverage_ending_sellable": "2.000",
      "safety_stock_deficit": "0.000",
      "horizon_unfulfilled": "40.000",
      "expiry_waste": "0.000",
      "additional_expiry_waste": "0.000",
      "unresolved_new_dated_stock": "0.000"
    },
    "reasons": [],
    "warnings": [
      "supplier_delivery_unconfirmed",
      "hypothetical_expiry_assumed"
    ]
  }
}
```

### Partial recommendation within the stocking target

```json
{
  "scope": {
    "store_id": "00000000-0000-0000-0000-000000000001",
    "store_product_id": "00000000-0000-0000-0000-000000000002",
    "product_id": "00000000-0000-0000-0000-000000000003"
  },
  "reference_at": "2026-12-28T06:30:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "each",
  "planning": {
    "start_date": "2026-12-28",
    "end_date_exclusive": "2027-01-11",
    "horizon": 14,
    "review_days": 3,
    "coverage_days": 3
  },
  "policy": {
    "reorder_point": "2.000",
    "safety_stock": "2.000",
    "max_stock": "8.000",
    "perishable": true,
    "default_shelf_life_days": 30
  },
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": "2026-12-27",
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-21",
      "end_date_exclusive": "2026-12-28",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 7,
      "missing_dates": []
    }
  },
  "today": {
    "recorded_sales": "2.000",
    "has_recorded_sales": true,
    "sales_capture": "unverified",
    "whole_day_forecast": "4.000",
    "remaining_forecast": "2.000"
  },
  "inventory": {
    "positive_batch_count": 0,
    "physical_quantity": "0.000",
    "sellable_quantity": "0.000",
    "already_expired_quantity": "0.000",
    "quarantined_quantity": "0.000",
    "already_expired_cost_by_currency": []
  },
  "incoming": {
    "scheduled": [
      {
        "date": "2026-12-29",
        "currency": "LKR",
        "quantity": "2.000"
      }
    ],
    "excluded": []
  },
  "baseline": {
    "starting_sellable_quantity": "0.000",
    "received_quantity": "2.000",
    "effective_forecast_quantity": "54.000",
    "projected_sold_quantity": "2.000",
    "projected_expiry_waste_quantity": "0.000",
    "unfulfilled_forecast_quantity": "52.000",
    "remaining_sellable_quantity": "0.000",
    "first_shortage": "2026-12-28",
    "review_signals": [
      "current_at_or_below_reorder_point",
      "review_balance_at_or_below_reorder_point",
      "review_shortage"
    ]
  },
  "alternatives": [],
  "reasons": [
    "partial_coverage_or_reserve_improvement"
  ],
  "warnings": [
    "expected_arrival_unconfirmed",
    "hypothetical_expiry_assumed"
  ],
  "assumptions": [
    "recorded_sales_are_forecast_target",
    "current_day_capture_unverified",
    "no_unscheduled_stock_changes",
    "calendar_day_lead_time"
  ],
  "status": "available",
  "decision": "required_constrained",
  "recommendation": {
    "terms": {
      "supplier_id": "00000000-0000-0000-0000-000000000004",
      "supplier_name": "Example supplier",
      "supplier_term_id": "00000000-0000-0000-0000-000000000005",
      "lead_time_days": 1,
      "minimum": "2.000",
      "increment": "2.000",
      "unit_cost": "1.2500",
      "currency": "LKR"
    },
    "delivery_date": "2026-12-29",
    "coverage_end_exclusive": "2027-01-01",
    "baseline": {
      "pre_delivery_unfulfilled": "2.000",
      "coverage_unfulfilled": "10.000",
      "coverage_ending_sellable": "0.000",
      "safety_stock_deficit": "2.000",
      "horizon_unfulfilled": "52.000",
      "expiry_waste": "0.000",
      "additional_expiry_waste": "0.000",
      "unresolved_new_dated_stock": "0.000"
    },
    "raw_requirement": "12.000",
    "arrival_sellable": "2.000",
    "arrival_headroom": "6.000",
    "quantity": "6.000",
    "assumed_expiry_date": "2027-01-27",
    "estimated_total": "7.5000",
    "outcomes": {
      "pre_delivery_unfulfilled": "2.000",
      "coverage_unfulfilled": "4.000",
      "coverage_ending_sellable": "0.000",
      "safety_stock_deficit": "2.000",
      "horizon_unfulfilled": "46.000",
      "expiry_waste": "0.000",
      "additional_expiry_waste": "0.000",
      "unresolved_new_dated_stock": "0.000"
    },
    "reasons": [],
    "warnings": [
      "supplier_delivery_unconfirmed",
      "hypothetical_expiry_assumed"
    ]
  }
}
```

### No order required despite a reorder signal

```json
{
  "scope": {
    "store_id": "00000000-0000-0000-0000-000000000001",
    "store_product_id": "00000000-0000-0000-0000-000000000002",
    "product_id": "00000000-0000-0000-0000-000000000003"
  },
  "reference_at": "2026-12-28T06:30:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "each",
  "planning": {
    "start_date": "2026-12-28",
    "end_date_exclusive": "2027-01-11",
    "horizon": 14,
    "review_days": 3,
    "coverage_days": 3
  },
  "policy": {
    "reorder_point": "80.000",
    "safety_stock": "2.000",
    "max_stock": "100.000",
    "perishable": true,
    "default_shelf_life_days": 30
  },
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": "2026-12-27",
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-21",
      "end_date_exclusive": "2026-12-28",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 7,
      "missing_dates": []
    }
  },
  "today": {
    "recorded_sales": "2.000",
    "has_recorded_sales": true,
    "sales_capture": "unverified",
    "whole_day_forecast": "4.000",
    "remaining_forecast": "2.000"
  },
  "inventory": {
    "positive_batch_count": 1,
    "physical_quantity": "80.000",
    "sellable_quantity": "80.000",
    "already_expired_quantity": "0.000",
    "quarantined_quantity": "0.000",
    "already_expired_cost_by_currency": []
  },
  "incoming": {
    "scheduled": [
      {
        "date": "2026-12-29",
        "currency": "LKR",
        "quantity": "2.000"
      }
    ],
    "excluded": []
  },
  "baseline": {
    "starting_sellable_quantity": "80.000",
    "received_quantity": "2.000",
    "effective_forecast_quantity": "54.000",
    "projected_sold_quantity": "54.000",
    "projected_expiry_waste_quantity": "0.000",
    "unfulfilled_forecast_quantity": "0.000",
    "remaining_sellable_quantity": "28.000",
    "first_shortage": null,
    "review_signals": [
      "current_at_or_below_reorder_point",
      "review_balance_at_or_below_reorder_point"
    ]
  },
  "alternatives": [],
  "reasons": [
    "horizon_service_and_reserve_satisfied"
  ],
  "warnings": [
    "expected_arrival_unconfirmed",
    "hypothetical_expiry_assumed"
  ],
  "assumptions": [
    "recorded_sales_are_forecast_target",
    "current_day_capture_unverified",
    "no_unscheduled_stock_changes",
    "calendar_day_lead_time"
  ],
  "status": "available",
  "decision": "no_order_required",
  "recommendation": null
}
```

### Replenishment required with no feasible positive quantity

```json
{
  "scope": {
    "store_id": "00000000-0000-0000-0000-000000000001",
    "store_product_id": "00000000-0000-0000-0000-000000000002",
    "product_id": "00000000-0000-0000-0000-000000000003"
  },
  "reference_at": "2026-12-28T06:30:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "each",
  "planning": {
    "start_date": "2026-12-28",
    "end_date_exclusive": "2027-01-11",
    "horizon": 14,
    "review_days": 3,
    "coverage_days": 3
  },
  "policy": {
    "reorder_point": "2.000",
    "safety_stock": "2.000",
    "max_stock": "8.000",
    "perishable": true,
    "default_shelf_life_days": 30
  },
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": "2026-12-27",
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-21",
      "end_date_exclusive": "2026-12-28",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 7,
      "missing_dates": []
    }
  },
  "today": {
    "recorded_sales": "2.000",
    "has_recorded_sales": true,
    "sales_capture": "unverified",
    "whole_day_forecast": "4.000",
    "remaining_forecast": "2.000"
  },
  "inventory": {
    "positive_batch_count": 0,
    "physical_quantity": "0.000",
    "sellable_quantity": "0.000",
    "already_expired_quantity": "0.000",
    "quarantined_quantity": "0.000",
    "already_expired_cost_by_currency": []
  },
  "incoming": {
    "scheduled": [
      {
        "date": "2026-12-29",
        "currency": "LKR",
        "quantity": "2.000"
      }
    ],
    "excluded": []
  },
  "baseline": {
    "starting_sellable_quantity": "0.000",
    "received_quantity": "2.000",
    "effective_forecast_quantity": "54.000",
    "projected_sold_quantity": "2.000",
    "projected_expiry_waste_quantity": "0.000",
    "unfulfilled_forecast_quantity": "52.000",
    "remaining_sellable_quantity": "0.000",
    "first_shortage": "2026-12-28",
    "review_signals": [
      "current_at_or_below_reorder_point",
      "review_balance_at_or_below_reorder_point",
      "review_shortage"
    ]
  },
  "alternatives": [
    {
      "terms": {
        "supplier_id": "00000000-0000-0000-0000-000000000004",
        "supplier_name": "Example supplier",
        "supplier_term_id": "00000000-0000-0000-0000-000000000005",
        "lead_time_days": 1,
        "minimum": "10.000",
        "increment": "2.000",
        "unit_cost": "1.2500",
        "currency": "LKR"
      },
      "delivery_date": "2026-12-29",
      "coverage_end_exclusive": "2027-01-01",
      "baseline": {
        "pre_delivery_unfulfilled": "2.000",
        "coverage_unfulfilled": "10.000",
        "coverage_ending_sellable": "0.000",
        "safety_stock_deficit": "2.000",
        "horizon_unfulfilled": "52.000",
        "expiry_waste": "0.000",
        "additional_expiry_waste": "0.000",
        "unresolved_new_dated_stock": "0.000"
      },
      "raw_requirement": "12.000",
      "arrival_sellable": "2.000",
      "arrival_headroom": "6.000",
      "quantity": null,
      "assumed_expiry_date": null,
      "estimated_total": null,
      "outcomes": null,
      "reasons": [
        "no_valid_increment_within_arrival_headroom"
      ],
      "warnings": []
    }
  ],
  "reasons": [
    "no_valid_increment_within_arrival_headroom"
  ],
  "warnings": [
    "expected_arrival_unconfirmed",
    "hypothetical_expiry_assumed"
  ],
  "assumptions": [
    "recorded_sales_are_forecast_target",
    "current_day_capture_unverified",
    "no_unscheduled_stock_changes",
    "calendar_day_lead_time"
  ],
  "status": "available",
  "decision": "no_feasible_supplier",
  "recommendation": null
}
```

### Forecast unavailable

```json
{
  "scope": {
    "store_id": "00000000-0000-0000-0000-000000000001",
    "store_product_id": "00000000-0000-0000-0000-000000000002",
    "product_id": "00000000-0000-0000-0000-000000000003"
  },
  "reference_at": "2026-12-28T06:30:00Z",
  "timezone": "Asia/Colombo",
  "quantity_unit": "each",
  "planning": {
    "start_date": "2026-12-28",
    "end_date_exclusive": "2027-01-11",
    "horizon": 14,
    "review_days": 3,
    "coverage_days": 3
  },
  "policy": {
    "reorder_point": "2.000",
    "safety_stock": "2.000",
    "max_stock": "20.000",
    "perishable": true,
    "default_shelf_life_days": 30
  },
  "forecast": {
    "model_name": "seasonal_naive_7",
    "target": "recorded_sales",
    "origin": null,
    "history": {
      "timezone": "Asia/Colombo",
      "start_date": "2026-12-21",
      "end_date_exclusive": "2026-12-28",
      "coverage_basis": "recorded_transactions",
      "completeness": "unverified",
      "days_with_observations": 6,
      "missing_dates": [
        "2026-12-26"
      ]
    }
  },
  "today": {
    "recorded_sales": "2.000",
    "has_recorded_sales": true,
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
  "incoming": {
    "scheduled": [
      {
        "date": "2026-12-29",
        "currency": "LKR",
        "quantity": "2.000"
      }
    ],
    "excluded": []
  },
  "baseline": null,
  "alternatives": [],
  "reasons": [
    "incomplete_history"
  ],
  "warnings": [
    "expected_arrival_unconfirmed",
    "hypothetical_expiry_assumed"
  ],
  "assumptions": [
    "recorded_sales_are_forecast_target",
    "current_day_capture_unverified",
    "no_unscheduled_stock_changes",
    "calendar_day_lead_time"
  ],
  "status": "unavailable",
  "decision": null,
  "recommendation": null
}
```
